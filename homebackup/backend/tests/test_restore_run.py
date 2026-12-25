"""The runner executes a restore: one read-only mount, item by item, the undo folder, and always an unmount."""

import asyncio
import json
import os
import shutil
import stat
import uuid
from datetime import timedelta
from pathlib import Path

import pytest
from helpers import backed_up

from homebackup import restore, restore_run, runner
from homebackup.models import Item, Message, RestoreItem, RunDetail
from homebackup.scheduler import Scheduler
from homebackup.store import Store

pytestmark = pytest.mark.skipif(os.name == "nt", reason="POSIX file semantics")

TG = "tg3"  # an SMB share: no find step


@pytest.fixture
def s(store, monkeypatch):
    """Items a, b and c on the share, each with a good backup, a folder on the target and a source folder."""
    monkeypatch.setattr(runner, "UMOUNT_RETRY_S", 0)
    monkeypatch.setattr(restore, "_measure", lambda path: (1, 10**15))
    store.cfg.config.items = []
    for n, item_id in enumerate("abc"):
        add(store, item_id, days=9 - n)
    return store


def add(s, item_id, days=1, **kw) -> Item:
    item = Item(**{"id": item_id, "name": f"n-{item_id}", "source": f"/share/{item_id}", "target_id": TG,
                   "target_path": f"docs/{item_id}", "schedule": "0 1 * * *"} | kw)
    s.cfg.config.items.append(item)
    backed_up(s, item_id, started=s.clock() - timedelta(days=days))
    on_target(s, item_id).mkdir(parents=True)
    if item.compress:
        (on_target(s, item_id) / f"{item_id}.tar.zst").write_bytes(b"ZST")
    source(s, item_id).mkdir(parents=True, exist_ok=True)
    (source(s, item_id) / "mine.txt").write_text("mine")
    return item


def change(s, item_id, **kw):
    s.cfg.config.items = [i.model_copy(update=kw) if i.id == item_id else i for i in s.cfg.config.items]


def on_target(s, item_id) -> Path:
    return s.mount_root / TG / "docs" / item_id


def source(s, item_id) -> Path:
    return s.sources["/share"] / item_id


def undo_root(s) -> Path:
    return s.cfg.path.parent / "restore-undo"


def record(s, *ids, trigger="manual", dry=None) -> RunDetail:
    rows = [RestoreItem(item_id=i, name=i, source=f"/share/{i}", archive=False, ticked=True) for i in ids]
    return RunDetail(id=f"restore-{uuid.uuid4().hex[:8]}", item_id=TG, kind="restore", trigger=trigger, status="running",
                     started=s.clock(), restore=rows, dry_run_id=dry and dry.id)


def dry_run(s, *ids) -> RunDetail:
    r = asyncio.run(restore_run.execute(s.runner, record(s, *ids, trigger="dry_run")))
    s.exec_dry = list(calls(s))
    s.exec.calls.clear()
    return r


def real(s, *ids, dry=None) -> RunDetail:
    dry = dry or dry_run(s, *ids)
    return asyncio.run(restore_run.execute(s.runner, record(s, *ids, dry=dry)))


def calls(s):
    return s.exec.calls


def is_copy(argv):
    return argv[0] == "rsync" and "--backup" in argv


def kind(argv):
    return ("copy" if is_copy(argv) else "compare" if argv[0] == "rsync"
            else {"-x": "extract", "-t": "list"}[next(a for a in argv if a in ("-x", "-t"))] if argv[0] == "tar"
            else argv[0])


def kinds(s):
    return [kind(a) for a in calls(s)]


def copied(s):
    """The items whose copy step ran."""
    return [a[-1].rstrip("/").rpartition("/")[2] for a in calls(s) if is_copy(a)]


def codes(r):
    return {x.item_id: x.message and x.message.code for x in r.restore}


def statuses(r):
    return [x.status for x in r.restore]


def tree(*roots):
    return {str(p): (st.st_mode, st.st_size, st.st_mtime_ns)
            for root in roots for p in [root, *root.rglob("*")] if (st := os.lstat(p) if os.path.lexists(p) else None)}


def on(s, what, item_id, do):
    """`do(argv)` when the program of this kind runs for the item; what it returns is the exit code."""
    s.exec.on_call = lambda argv: do(argv) if kind(argv) == what and any(
        part == item_id or part.startswith(f"{item_id}.") for a in argv for part in a.split("/")) else None


def says(s, what, item_id, out=None, err=()):
    """The program writes `out` to its output file, and `err` on stderr."""
    fake = s.exec

    class Says:
        calls = fake.calls

        async def __call__(self, argv, on_line, stdout_to=None):
            if kind(argv) != what or not any(p == item_id or p.startswith(f"{item_id}.")
                                             for a in argv for p in a.split("/")):
                return await fake(argv, on_line, stdout_to)
            for line in err:
                on_line(line)
            code = await fake(argv, on_line, stdout_to)
            if out is not None:
                Path(stdout_to).write_bytes(out)
            return code

    s.exec = Says()


# --- order, mount, unmount -------------------------------------------------------------------------------------------
async def with_worker(s, body):
    task = asyncio.create_task(s.runner.worker())
    try:
        await asyncio.sleep(0)
        return await asyncio.wait_for(body(), 20)
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)


async def until(cond):
    while not cond():
        await asyncio.sleep(0.01)


def hold(s, when):
    """The first program for which `when(argv)` holds waits until `release` is set (or it is cancelled)."""
    fake, inside, release = s.exec, asyncio.Event(), asyncio.Event()

    class Slow:
        calls = fake.calls

        async def __call__(self, argv, on_line, stdout_to=None):
            if when(argv) and not inside.is_set():
                fake.calls.append(argv)
                inside.set()
                await release.wait()
                fake.calls.pop()
            return await fake(argv, on_line, stdout_to)

    s.exec = Slow()
    return inside, release


def test_a_restore_waits_for_its_turn_between_backups(s):
    dry = dry_run(s, "a")

    async def body():
        inside, release = hold(s, lambda a: a[0] == "rsync")
        s.runner.request("b")
        await inside.wait()
        r = record(s, "a", dry=dry)
        s.runner.request_restore(r)
        s.runner.request("c")
        assert s.history.get(r.id).message.code == "restore_waiting" and s.history.get(r.id).status == "running"
        assert s.status().queue == ["c"] and s.runner.busy() == {"a", "b", "c"}
        with pytest.raises(runner.Conflict):
            s.runner.request("a")
        release.set()
        await until(lambda: not s.runner.busy())
        return s.history.get(r.id)

    assert asyncio.run(with_worker(s, body)).status == "success"
    mounts = [i for i, a in enumerate(calls(s)) if a[0] == "mount"]
    umounts = [i for i, a in enumerate(calls(s)) if a[0] == "umount"]
    assert len(mounts) == 3 and mounts[0] < umounts[0] < mounts[1] < umounts[1] < mounts[2]
    assert [",ro," in f",{calls(s)[i][4]}," for i in mounts] == [False, True, False]


def test_a_running_restore_is_busy_and_current(s):
    dry = dry_run(s, "a", "b")

    async def body():
        inside, release = hold(s, is_copy)
        r = record(s, "a", "b", dry=dry)
        s.runner.request_restore(r)
        await inside.wait()
        assert s.runner.current is r and s.runner.busy() == {"a", "b"}
        assert [p.run_id for p in s.status().running] == [r.id] and s.status().queue == []
        release.set()
        await until(lambda: not s.runner.busy())
        assert s.runner.current is None and s.runner.progress is None

    asyncio.run(with_worker(s, body))


def test_the_steps_of_a_restore_and_the_only_mount_is_read_only(s):
    add(s, "z", compress=True)
    r = real(s, "a", "z")
    assert r.status == "success" and r.message is None and statuses(r) == ["success"] * 2 and r.ended
    assert [kind(a) for a in s.exec_dry] == ["mount", "compare", "list", "umount"]
    assert kinds(s) == ["mount", "compare", "copy", "extract", "compare", "copy", "umount"]
    for argv in (a for a in [*s.exec_dry, *calls(s)] if a[0] == "mount"):
        assert "ro" in argv[argv.index("-o") + 1].split(",")
    assert all(st.exit_code == 0 for st in r.steps) and (r.files, r.exit_code) == (2, 0)
    assert [st.output for st in r.steps if "--dry-run" in st.argv] == [["1 new, 0 replaced"]] * 2


def test_a_drive_is_found_first(s, monkeypatch):
    monkeypatch.setattr("test_restore_run.TG", "tg1")
    add(s, "d", target_id="tg1")
    r = real(s, "d")
    assert r.status == "success" and kinds(s) == ["blkid", "mount", "compare", "copy", "umount"]
    assert "/dev/sda2" in calls(s)[1] and "{device}" not in calls(s)[1]
    s.exec.exit_codes["blkid"] = 2
    r = real(s, "d", dry=r)
    assert r.message == Message(code="target_not_found", params={"target": "usb-stick", "label": "3E4F-91AB"})
    assert statuses(r) == [None]


def test_a_leftover_mount_is_unmounted_first(s, monkeypatch):
    monkeypatch.setattr("homebackup.runner.os.path.ismount", lambda p: True)
    assert real(s, "a").status == "success"
    assert kinds(s) == ["umount", "mount", "compare", "copy", "umount"]


def test_a_failed_mount(s):
    dry = dry_run(s, "a")
    s.exec.exit_codes["mount"] = 32
    r = real(s, "a", dry=dry)
    assert (r.status, r.message.code) == ("failure", "mount_failed") and kinds(s) == ["mount"]


@pytest.mark.parametrize("what", ["compare", "extract", "copy"])
@pytest.mark.parametrize("how", ["exit", "raise"])
def test_the_unmount_is_last_after_a_failure_and_after_an_exception(s, what, how):
    add(s, "z", compress=True)
    dry = dry_run(s, "z", "a")

    def do(argv):
        if how == "raise":
            raise RuntimeError("boom")
        return 12

    on(s, what, "z", do)
    r = real(s, "z", "a", dry=dry)
    assert kinds(s)[-1] == "umount" and r.steps[-1].exit_code == 0
    failed = "step_failed" if how == "raise" else "restore_extract_failed" if what == "extract" else "rsync_failed"
    assert codes(r) == {"z": failed, "a": None} and r.ended and copied(s)[0] == "a"
    assert r.status == "failure" and s.runner.current is None and s.history.get(r.id).status == "failure"


def test_an_exception_outside_the_items_ends_as_step_failed(s, monkeypatch):
    monkeypatch.setattr(restore_run, "restorable", lambda *a: 1 / 0)
    r = asyncio.run(restore_run.execute(s.runner, record(s, "a", trigger="dry_run")))
    assert (r.status, r.message.code) == ("failure", "step_failed") and r.ended and calls(s) == []
    assert s.history.get(r.id).status == "failure" and s.runner.current is None


def test_a_failed_unmount(s):
    dry = dry_run(s, "a")
    s.exec.exit_codes["umount"] = 32
    r = real(s, "a", dry=dry)
    assert r.status == "failure" and r.message == Message(code="umount_failed", params={"exit_code": 32})
    assert statuses(r) == ["success"] and kinds(s).count("umount") == runner.UMOUNT_TRIES


# --- the dry run -----------------------------------------------------------------------------------------------------
def test_a_dry_run_writes_nothing_and_fills_in_the_numbers(s):
    add(s, "z", compress=True)
    roots = [s.sources["/share"], s.mount_root / TG, undo_root(s), s.data_dir / "tmp"]
    shutil.rmtree(source(s, "b"))
    before = tree(*roots[:3])
    r = asyncio.run(restore_run.execute(s.runner, record(s, "a", "b", "z", trigger="dry_run")))
    assert tree(*roots[:3]) == before and not undo_root(s).exists() and not list(roots[3].iterdir())
    assert r.status == "success" and r.undo is None and r.files is None
    assert not any("--backup" in a or "-x" in a for a in calls(s))
    a, _, z = r.restore
    assert (a.create, a.replace, a.bytes, a.files) == (1, 0, 8, None)
    assert (z.create, z.replace, z.bytes, z.files) == (None, None, 8, 1)
    assert [x.folder for x in a.space] == ["destination", "undo"]
    assert [x.folder for x in z.space] == ["destination", "undo", "staging"]
    assert z.space[2].need == 8 + 4096


# --- what stops one item and not the others --------------------------------------------------------------------------
def others_go_on(s, r, code, item_id="b"):
    """Item `item_id` failed with `code` before its copy; a and c were restored."""
    assert codes(r) == {"a": None, item_id: code, "c": None}
    assert (r.status, r.message) == ("failure", Message(code="restore_items_failed", params={"failed": 1, "total": 3}))
    assert sorted(copied(s)) == ["a", "c"] and kinds(s)[-1] == "umount"


def test_a_missing_folder_on_the_target(s):
    dry = dry_run(s, "a", "b", "c")
    on_target(s, "b").rmdir()
    before = tree(source(s, "b"))
    r = real(s, "a", "b", "c", dry=dry)
    others_go_on(s, r, "restore_folder_missing")
    assert r.restore[1].message.params == {"path": "docs/b"}
    assert not on_target(s, "b").exists() and tree(source(s, "b")) == before


@pytest.mark.parametrize("parent", [False, True])
def test_a_folder_on_the_target_that_is_a_link(s, tmp_path, parent):
    if parent:
        change(s, "b", target_path="deep/b")
        backed_up(s, "b")
        (s.mount_root / TG / "deep" / "b").mkdir(parents=True)
    dry = dry_run(s, "a", "b", "c")
    if parent:
        shutil.rmtree(s.mount_root / TG / "deep")
        (tmp_path / "out" / "b").mkdir(parents=True)
        (s.mount_root / TG / "deep").symlink_to(tmp_path / "out")
    else:
        on_target(s, "b").rmdir()
        on_target(s, "b").symlink_to(tmp_path)
    others_go_on(s, real(s, "a", "b", "c", dry=dry), "archive_folder_unsafe")


def test_the_folder_is_looked_at_again_right_before_the_copy(s, tmp_path):
    dry = dry_run(s, "a", "b", "c")

    def swap(argv):
        on_target(s, "b").rmdir()
        on_target(s, "b").symlink_to(tmp_path)

    on(s, "compare", "b", swap)
    others_go_on(s, real(s, "a", "b", "c", dry=dry), "archive_folder_unsafe")


@pytest.fixture
def z(s):
    add(s, "z", compress=True)
    return on_target(s, "z") / "z.tar.zst"


@pytest.mark.parametrize("what, code", [("missing", "restore_archive_missing"), ("link", "restore_archive_unsafe"),
                                        ("folder", "restore_archive_unsafe"), ("fifo", "restore_archive_unsafe")])
@pytest.mark.parametrize("dry", [True, False])
def test_an_archive_that_is_not_a_file(s, z, tmp_path, what, code, dry):
    before = dry_run(s, "a", "z", "c")
    z.unlink()
    if what == "link":
        z.symlink_to(tmp_path / "homebackup.yaml")
    elif what == "folder":
        z.mkdir()
    elif what == "fifo":
        os.mkfifo(z)
    if dry:
        r = asyncio.run(asyncio.wait_for(restore_run.execute(s.runner, record(s, "z", trigger="dry_run")), 10))
        assert codes(r) == {"z": code} and "list" not in kinds(s)
        return
    r = real(s, "a", "z", "c", dry=before)
    others_go_on(s, r, code, "z")
    assert "extract" not in kinds(s)
    if what == "missing":
        assert r.restore[1].message.params == {"name": "z.tar.zst"}


@pytest.mark.parametrize("item_id, what, out", [("b", "compare", b"what\n"), ("z", "compare", b""), ("z", "list", b"what\n")])
def test_output_that_cannot_be_read(s, z, item_id, what, out):
    if what == "list":
        says(s, what, item_id, out)
        r = dry_run(s, item_id)
        assert codes(r) == {"z": "restore_unreadable"} and r.restore[0].bytes is None
        return
    dry = dry_run(s, "a", item_id, "c")
    says(s, what, item_id, out)
    others_go_on(s, real(s, "a", item_id, "c", dry=dry), "restore_unreadable", item_id)


def test_a_link_in_the_source_that_would_be_lost(s):
    dry = dry_run(s, "a", "b", "c")
    (source(s, "b") / "restored.txt").symlink_to("/etc/passwd")
    r = real(s, "a", "b", "c", dry=dry)
    others_go_on(s, r, "restore_link_in_way")
    assert r.restore[1].message.params["path"].endswith("/b/restored.txt")
    assert (source(s, "b") / "restored.txt").is_symlink()


@pytest.mark.parametrize("item_id", ["b", "z"])
def test_no_space(s, z, monkeypatch, item_id):
    dry = dry_run(s, "a", item_id, "c")
    monkeypatch.setattr(restore, "_measure", lambda path: (1, 9 if f"/{item_id}" in path else 10**15))
    r = real(s, "a", item_id, "c", dry=dry)
    others_go_on(s, r, "restore_no_space", item_id)
    assert "extract" not in kinds(s)  # staging is measured before the archive is unpacked into it


@pytest.mark.parametrize("what", ["list", "extract"])
@pytest.mark.parametrize("line, exit_code, code", [
    ("tar: Removing leading `/' from member names", 0, "restore_archive_unsafe"),
    ("tar: x: Cannot open: Not a directory", 2, "restore_extract_failed")])
def test_a_hostile_or_damaged_archive(s, z, what, line, exit_code, code):
    before = tree(source(s, "z"))
    dry = dry_run(s, "a", "z", "c")
    on(s, what, "z", lambda argv: exit_code)
    says(s, what, "z", err=[line])
    if what == "list":
        r = dry_run(s, "z")
        assert codes(r) == {"z": code}
    else:
        others_go_on(s, real(s, "a", "z", "c", dry=dry), code, "z")
    assert tree(source(s, "z")) == before and not list((s.data_dir / "tmp").iterdir())


@pytest.mark.parametrize("what", ["compare", "copy"])
@pytest.mark.parametrize("exit_code, status, code", [(23, "warning", "rsync_partial"), (24, "warning", "rsync_partial"),
                                                     (11, "failure", "rsync_failed"), (1, "failure", "rsync_failed")])
def test_exit_codes(s, what, exit_code, status, code):
    dry = dry_run(s, "a", "b", "c")
    on(s, what, "b", lambda argv: exit_code)
    r = real(s, "a", "b", "c", dry=dry)
    assert statuses(r) == ["success", status, "success"] and r.status == status
    assert r.restore[1].message == Message(code=code, params={"exit_code": exit_code})
    total = {"warned" if status == "warning" else "failed": 1, "total": 3}
    assert r.message.code == f"restore_items_{'warning' if status == 'warning' else 'failed'}" and r.message.params == total
    assert len(copied(s)) == (2 if what == "compare" and status == "failure" else 3)


# --- stale -----------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("status", ["success", "failure", "running"])
def test_a_backup_after_the_dry_run(s, status):
    dry = dry_run(s, "a", "b", "c")
    backed_up(s, "b", status=status, started=dry.started + timedelta(seconds=1))
    others_go_on(s, real(s, "a", "b", "c", dry=dry), "restore_stale")


def test_a_backup_that_ran_while_the_dry_run_waited_is_not_later(s):
    run = record(s, "a", trigger="dry_run")
    run.started -= timedelta(hours=2)  # requested
    backed_up(s, "a", started=s.clock() - timedelta(hours=1))
    dry = asyncio.run(restore_run.execute(s.runner, run))
    assert real(s, "a", dry=dry).status == "success"


@pytest.mark.parametrize("new", [{"mount_options": "vers=3.0"}, {"host": "other"}])
def test_an_edited_target_makes_every_item_stale(s, new):
    dry = dry_run(s, "a", "b")
    s.cfg.config.targets = [t.model_copy(update=new) if t.id == TG else t for t in s.cfg.config.targets]
    r = real(s, "a", "b", dry=dry)
    assert set(codes(r).values()) == {"restore_stale"} and calls(s) == [] and r.steps == []
    assert r.message == Message(code="restore_items_failed", params={"failed": 2, "total": 2})


def test_no_dry_run_or_no_target_any_more(s):
    dry = dry_run(s, "a")
    assert codes(asyncio.run(restore_run.execute(s.runner, record(s, "a")))) == {"a": "restore_stale"}
    s.cfg.config.targets = []
    s.cfg.config.items = []
    assert codes(real(s, "a", dry=dry)) == {"a": "restore_stale"} and calls(s) == []


@pytest.mark.parametrize("seen", ["missing", "failure", None])
def test_an_item_that_the_dry_run_did_not_approve(s, z, seen):
    dry = dry_run(s, "a", "z", "c")
    if seen == "missing":
        del dry.restore[1]
    else:
        dry.restore[1].status = seen
    s.history.save(dry)
    others_go_on(s, real(s, "a", "z", "c", dry=dry), "restore_stale", "z")
    assert "extract" not in kinds(s)


def test_an_edited_item(s):
    dry = dry_run(s, "a", "b", "c")
    change(s, "b", target_path="docs/other")
    others_go_on(s, real(s, "a", "b", "c", dry=dry), "restore_item_changed")


def test_a_deleted_item(s):
    dry = dry_run(s, "a", "b", "c")
    s.cfg.config.items = [i for i in s.cfg.config.items if i.id != "b"]
    others_go_on(s, real(s, "a", "b", "c", dry=dry), "restore_stale")


def test_a_source_that_became_an_escaping_link_after_the_check(s, tmp_path, monkeypatch):
    dry = dry_run(s, "a", "b", "c")
    look = restore_run.restorable

    def then_swap(*args):
        rows = look(*args)
        shutil.rmtree(source(s, "b"))
        source(s, "b").symlink_to(tmp_path)
        return rows

    monkeypatch.setattr(restore_run, "restorable", then_swap)
    others_go_on(s, real(s, "a", "b", "c", dry=dry), "source_resolves_outside_roots")


# --- the source folder and the undo folder ---------------------------------------------------------------------------
def test_a_missing_source_folder_is_made_only_for_an_item_that_is_copied(s):
    for item_id in "bc":
        change(s, item_id, source=f"/share/x/{item_id}/deep")
        backed_up(s, item_id)
    dry = dry_run(s, "b")
    assert not (s.sources["/share"] / "x").exists()
    seen = []
    on(s, "copy", "b", lambda argv: seen.append(Path(argv[-1]).is_dir()))
    assert real(s, "b", dry=dry).status == "success" and seen == [True]
    dry = dry_run(s, "c")
    on(s, "compare", "c", lambda argv: 12)
    assert real(s, "c", dry=dry).status == "failure" and not (s.sources["/share"] / "x" / "c").exists()


def test_a_missing_source_root(s):
    dry = dry_run(s, "a")
    shutil.rmtree(s.sources["/share"])
    r = real(s, "a", dry=dry)
    assert codes(r) == {"a": "restore_write_failed"} and copied(s) == [] and not s.sources["/share"].exists()
    assert r.restore[0].message.params["reason"] == "No such file or directory"
    assert r.undo is None and not undo_root(s).exists()


def test_a_source_folder_that_becomes_a_link_before_the_copy(s, tmp_path):
    dry = dry_run(s, "a", "b", "c")

    def swap(argv):
        shutil.rmtree(source(s, "b"))
        source(s, "b").symlink_to(tmp_path)

    on(s, "compare", "b", swap)
    others_go_on(s, real(s, "a", "b", "c", dry=dry), "restore_write_failed")


def test_the_undo_folder_is_in_the_record_before_the_copy(s):
    seen = []

    def copy(argv):
        undo = Path(next(a for a in argv if a.startswith("--backup-dir=")).split("=", 1)[1])
        seen.append((undo.is_dir(), undo.parent.as_posix() == s.history.get(undo.parent.name).undo))
        (undo / "sub").mkdir()
        (undo / "empty" / "er").mkdir(parents=True)
        (undo / "sub" / "old.txt").write_text("12345")

    dry = dry_run(s, "a", "b")
    on(s, "copy", "a", copy)
    r = real(s, "a", "b", dry=dry)
    root = undo_root(s) / r.id
    assert seen == [(True, True)] and r.undo == root.as_posix() and r.undo_bytes == 5
    assert sorted(str(p.relative_to(root)) for p in root.rglob("*")) == ["a", "a/sub", "a/sub/old.txt"]


def test_undo_bytes_never_follow_a_link(s, tmp_path):
    (tmp_path / "big").mkdir()
    (tmp_path / "big" / "f").write_text("x" * 5000)

    def copy(argv):
        undo = Path(next(a for a in argv if a.startswith("--backup-dir=")).split("=", 1)[1])
        (undo / "l").symlink_to(tmp_path / "big")

    dry = dry_run(s, "a")
    on(s, "copy", "a", copy)
    r = real(s, "a", dry=dry)
    assert r.undo_bytes < 5000 and (tmp_path / "big" / "f").exists() and (Path(r.undo) / "a" / "l").is_symlink()


def test_an_empty_undo_folder_goes(s):
    r = real(s, "a", "b")
    assert r.undo is None and r.undo_bytes is None and not undo_root(s).exists()
    assert s.history.get(r.id).undo is None


def test_a_planted_undo_link(s, tmp_path):
    (tmp_path / "out").mkdir()
    undo_root(s).symlink_to(tmp_path / "out")
    r = real(s, "a", "b")
    assert set(codes(r).values()) == {"restore_write_failed"} and copied(s) == []
    assert list((tmp_path / "out").iterdir()) == [] and undo_root(s).is_symlink() and r.undo is None


# --- staging ---------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("exit_code", [None, 12])
def test_staging_is_private_and_gone_after_each_item(s, z, exit_code):
    add(s, "y", compress=True)
    dry = dry_run(s, "z", "y")
    seen = []

    def look(argv):
        if kind(argv) == "extract":
            staging = Path(argv[-1])
            seen.append(([p.name for p in staging.parent.iterdir() if p.is_dir()],
                         stat.S_IMODE(staging.stat().st_mode), stat.S_IMODE(staging.parent.stat().st_mode)))
        return exit_code if is_copy(argv) else None

    s.exec.on_call = look
    r = real(s, "z", "y", dry=dry)
    assert sorted(seen) == [(["y"], 0o700, 0o700), (["z"], 0o700, 0o700)]
    assert not list((s.data_dir / "tmp").iterdir()) and r.status == ("failure" if exit_code else "success")


# --- cancel and restart ----------------------------------------------------------------------------------------------
def test_cancel_during_the_second_copy(s):
    dry = dry_run(s, "a", "b", "c")

    async def body():
        inside, _ = hold(s, lambda a: is_copy(a) and a[-1].endswith("/b/"))
        r = record(s, "a", "b", "c", dry=dry)
        s.runner.request_restore(r)
        await inside.wait()
        (Path(r.undo) / "b" / "old.txt").write_text("old")
        s.runner.cancel(r.id)
        await until(lambda: not s.runner.busy())
        return s.history.get(r.id)

    r = asyncio.run(with_worker(s, body))
    assert (r.status, r.message.code) == ("failure", "cancelled") and statuses(r) == ["success", "failure", None]
    assert codes(r) == {"a": None, "b": "cancelled", "c": None}
    assert r.undo and r.undo_bytes == 3 and kinds(s)[-1] == "umount" and r.ended


def test_cancel_during_the_extract_removes_the_staging_folder(s, z):
    dry = dry_run(s, "z")

    async def body():
        inside, _ = hold(s, lambda a: kind(a) == "extract")
        r = record(s, "z", dry=dry)
        s.runner.request_restore(r)
        await inside.wait()
        assert (s.data_dir / "tmp" / r.id / "z").is_dir()
        s.runner.cancel(r.id)
        await until(lambda: not s.runner.busy())

    asyncio.run(with_worker(s, body))
    assert not list((s.data_dir / "tmp").iterdir()) and kinds(s) == ["mount", "extract", "umount"]


def test_cancel_while_waiting(s):
    dry = dry_run(s, "a")

    async def body():
        inside, release = hold(s, lambda a: a[0] == "rsync")
        s.runner.request("b")
        await inside.wait()
        r = record(s, "a", dry=dry)
        s.runner.request_restore(r)
        s.runner.cancel(r.id)
        assert s.runner.busy() == {"b"}
        with pytest.raises(runner.Conflict):
            s.runner.cancel(r.id)
        release.set()
        await until(lambda: not s.runner.busy())
        return s.history.get(r.id)

    r = asyncio.run(with_worker(s, body))
    assert (r.status, r.message.code) == ("failure", "cancelled") and r.ended and statuses(r) == [None]
    assert kinds(s).count("mount") == 1


def test_a_restart_ends_a_running_and_a_waiting_restore(s, tmp_path):
    running, waiting = record(s, "a", dry=dry_run(s, "a")), record(s, "b")
    running.undo = (undo_root(s) / running.id).as_posix()
    s.history.save(running)
    s.runner.request_restore(waiting)
    (undo_root(s) / running.id).mkdir(parents=True)
    (undo_root(s) / running.id / "old").write_text("old")
    (s.data_dir / "tmp" / running.id / "a").mkdir(parents=True)
    again = Store.demo(tmp_path, rsync_seconds=0, start_running=False)
    for r in (running, waiting):
        assert (again.history.get(r.id).status, again.history.get(r.id).message.code) == ("failure", "interrupted")
    assert not again.runner.queue and not again.runner.busy() and not (again.data_dir / "tmp").exists()
    assert (Path(again.history.get(running.id).undo) / "old").read_text() == "old"


# --- the hold on scheduled backups after an unfinished restore -------------------------------------------------------
def backup(s, item_id, trigger="scheduled") -> RunDetail:
    s.exec.on_call = None
    s.exec.calls.clear()
    return asyncio.run(s.runner.execute(item_id, trigger))


def failed_copy(s, *ids, item_id="a", **kw):
    dry = dry_run(s, *ids)
    on(s, "copy", item_id, lambda argv: 11)
    return real(s, *ids, dry=dry)


def is_held(s, item_id, folder=None):
    r = backup(s, item_id)
    if r.message is None:
        assert r.status == "success"
        return False
    assert r.status == "failure" and r.message == Message(code="restore_unfinished", params={"source": f"/share/{folder or item_id}"})
    assert calls(s) == [] and s.history.get(r.id).status == "failure"  # not even mounted, and in History
    return True


def test_a_scheduled_backup_is_held_after_a_failed_copy(s):
    failed_copy(s, "a", "b")
    assert is_held(s, "a") and is_held(s, "a")  # a held run does not lift it
    assert not is_held(s, "b") and not is_held(s, "c")  # restored, and not in the restore


def test_a_held_backup_calls_the_failure_hook(s, monkeypatch):
    called = []
    monkeypatch.setattr(s, "call_script", lambda script, variables: called.append((script, variables["message"])))
    s.cfg.config.settings.hook_failure = "script.x"
    failed_copy(s, "a")
    assert is_held(s, "a") and called == [("script.x", "restore_unfinished")]


def test_held_after_a_cancel_during_the_copy(s):
    dry = dry_run(s, "a", "b", "c")

    async def body():
        inside, _ = hold(s, lambda a: is_copy(a) and a[-1].endswith("/b/"))
        r = record(s, "a", "b", "c", dry=dry)
        s.runner.request_restore(r)
        await inside.wait()
        s.runner.cancel(r.id)
        await until(lambda: not s.runner.busy())

    fake = s.exec
    asyncio.run(with_worker(s, body))
    s.exec = fake
    assert [is_held(s, i) for i in "abc"] == [False, True, True]  # c was never reached: its source is as incomplete


def test_held_after_a_restart_during_the_copy(s, tmp_path):
    dry, left = dry_run(s, "a", "b"), []
    # what is in the database while the copy runs is all that a crash leaves
    on(s, "copy", "a", lambda argv: left.extend(s.history.con.execute("select * from runs where status = 'running'")))
    real(s, "a", "b", dry=dry)
    s.history.con.execute("insert or replace into runs values (?, ?, ?, ?, ?, ?)", left[0])
    s.history.con.commit()
    s.cfg.save()
    again = Store.demo(tmp_path, rsync_seconds=0, start_running=False)
    assert is_held(again, "a") and is_held(again, "b")


@pytest.mark.parametrize("what", ["extract", "compare", "undo"])
def test_held_after_a_failure_before_the_copy(s, z, what):
    dry = dry_run(s, "z")
    if what == "undo":
        undo_root(s).write_text("in the way")
    on(s, what, "z", lambda argv: 12)
    assert statuses(real(s, "z", dry=dry)) == ["failure"] and copied(s) == []
    assert is_held(s, "z")


def test_a_failed_dry_run_does_not_hold(s, z):
    on(s, "list", "z", lambda argv: 12)
    assert statuses(dry_run(s, "z")) == ["failure"] and not is_held(s, "z")


def test_held_after_a_failed_mount(s):
    dry = dry_run(s, "a")
    s.exec.exit_codes["mount"] = 32
    assert statuses(real(s, "a", dry=dry)) == [None]
    s.exec.exit_codes.clear()
    assert is_held(s, "a")


def test_a_restore_cancelled_while_it_waits_holds_its_items_and_those_around_them(s):
    family(s)
    r = record(s, "a", "b", dry=dry_run(s, "a", "b"))
    r.restore[0].source = "/share/top/a"
    s.runner.request_restore(r)
    s.runner.cancel(r.id)
    assert [is_held(s, i, "top/a") for i in ("a", "parent", "child", "same")] == [True] * 4
    assert is_held(s, "b") and not is_held(s, "c") and not is_held(s, "sibling")


def test_a_slot_that_comes_due_during_a_cancelled_restore_does_not_run(s):
    dry, scheduler = dry_run(s, "a", "b", "c"), Scheduler(s)

    async def body():
        inside, _ = hold(s, is_copy)
        run_id = s.start_restore(TG, dry.id, list("abc"))
        await inside.wait()
        await scheduler.tick()
        assert not s.runner.queue  # due, but busy in the restore
        s.runner.cancel(run_id)
        await until(lambda: not s.runner.busy())
        calls(s).clear()
        await scheduler.tick()
        assert [trigger for _, trigger in s.runner.queue] == ["scheduled"] * 3
        await until(lambda: not s.runner.busy())

    asyncio.run(with_worker(s, body))
    assert [s.history.newest(i).message.code for i in "abc"] == ["restore_unfinished"] * 3
    assert not {"mount", "rsync"} & {a[0] for a in calls(s)}


def test_a_failure_before_the_copy_does_not_lift_an_older_hold(s):
    failed_copy(s, "a")
    dry = dry_run(s, "a")
    on(s, "compare", "a", lambda argv: 12)
    real(s, "a", dry=dry)
    assert is_held(s, "a")


@pytest.mark.parametrize("exit_code", [23, 24])
def test_a_restore_that_ended_in_warning_holds(s, exit_code):
    dry = dry_run(s, "a")
    on(s, "copy", "a", lambda argv: exit_code)
    assert statuses(real(s, "a", dry=dry)) == ["warning"] and is_held(s, "a")


def test_a_restore_that_ended_in_warning_does_not_lift_an_older_hold(s):
    failed_copy(s, "a")
    dry = dry_run(s, "a")
    on(s, "copy", "a", lambda argv: 23)
    assert statuses(real(s, "a", dry=dry)) == ["warning"] and is_held(s, "a")


def test_a_later_successful_restore_lifts_the_hold(s):
    failed_copy(s, "a")
    s.exec.on_call = None
    assert real(s, "a").status == "success" and not is_held(s, "a")


@pytest.mark.parametrize("exit_code, lifted", [(0, True), (24, True), (11, False)])
def test_a_manual_backup_runs_and_lifts_the_hold_when_it_is_good(s, exit_code, lifted):
    failed_copy(s, "a")
    s.exec.exit_codes["rsync"] = exit_code
    assert backup(s, "a", "dry_run").message is None or exit_code
    assert "rsync" in [a[0] for a in calls(s)]
    s.exec.exit_codes.clear()
    assert is_held(s, "a")  # a dry run says nothing
    s.exec.exit_codes["rsync"] = exit_code
    backup(s, "a", "manual")
    assert "rsync" in [a[0] for a in calls(s)]
    s.exec.exit_codes.clear()
    assert is_held(s, "a") is not lifted


def test_the_restore_that_holds_an_item_is_never_pruned(s):
    held = failed_copy(s, "a")
    s.cfg.config.settings.keep_runs = 1
    for _ in range(2):
        s.exec.on_call = None
        real(s, "b")
        assert is_held(s, "a")
    later = s.clock() + timedelta(days=400)
    s.history.prune(1, 90, later, s.items)
    assert s.history.get(held.id) and is_held(s, "a")
    backup(s, "a", "manual")  # lifts it
    assert not is_held(s, "a")
    s.cfg.config.items = [i for i in s.cfg.config.items if i.id != "a"]
    s.history.prune(1, 90, later, s.items)
    assert s.history.get(held.id) is None  # a deleted item protects nothing


@pytest.mark.parametrize("limit", ["age", "keep_runs"])
def test_a_lifted_hold_does_not_come_back_when_the_restore_that_lifted_it_is_old(s, limit):
    dry = dry_run(s, "a", "b")
    s.exec.on_call = lambda argv: 11 if is_copy(argv) else None
    real(s, "a", "b", dry=dry)
    s.exec.on_call = None
    assert real(s, "a").status == "success" and not is_held(s, "a")
    if limit == "age":
        s.history.prune(30, 90, s.clock() + timedelta(days=400), ["a", "b", "c"])
    else:
        real(s, "c")
        s.history.prune(1, 90, s.clock(), ["a", "b", "c"])
    # neither a newer good backup of a, which would hide the defect, nor a hold
    s.history.con.execute("delete from runs where trigger = 'scheduled' and item_id = 'a'")
    assert not is_held(s, "a") and is_held(s, "b")


def family(s):
    """Sources around item a's: a parent, a child, the same folder, and two siblings (one that only looks like it)."""
    change(s, "a", source="/share/top/a")
    backed_up(s, "a")
    for item_id, folder in (("parent", "top"), ("child", "top/a/sub"), ("same", "top/a/"), ("sibling", "top/b"),
                            ("alike", "top/a2")):
        (s.sources["/share"] / folder).mkdir(parents=True, exist_ok=True)
        add(s, item_id, source=f"/share/{folder}")


def failed_family(s):
    family(s)
    dry = dry_run(s, "a")
    on(s, "copy", "a", lambda argv: 11)
    run = record(s, "a", dry=dry)
    run.restore[0].source = "/share/top/a"
    assert asyncio.run(restore_run.execute(s.runner, run)).status == "failure"


def test_items_around_a_half_restored_folder_are_held_and_lifted_together(s):
    failed_family(s)
    around = ("a", "parent", "child", "same")
    assert [is_held(s, i, "top/a") for i in around] == [True] * 4
    assert not is_held(s, "sibling") and not is_held(s, "alike")
    assert backup(s, "parent", "manual").status == "success"  # runs, but says nothing about item a itself
    assert is_held(s, "parent", "top/a") and is_held(s, "a", "top/a")
    assert backup(s, "a", "manual").status == "success"
    assert [is_held(s, i) for i in around] == [False] * 4


def test_the_real_folders_are_compared(s):
    failed_family(s)
    (s.sources["/share"] / "short").symlink_to(s.sources["/share"] / "top" / "a")
    change(s, "sibling", source="/share/short")
    assert is_held(s, "sibling", "top/a")


def test_a_half_restored_folder_that_no_longer_resolves_is_compared_by_name(s, tmp_path):
    failed_family(s)
    shutil.rmtree(s.sources["/share"] / "top" / "a")
    (s.sources["/share"] / "top" / "a").symlink_to(tmp_path)
    assert is_held(s, "parent", "top/a") and not is_held(s, "sibling")


def test_the_folder_that_was_restored_counts_not_where_the_item_points_now(s):
    failed_family(s)
    change(s, "a", source="/share/top/b")
    assert is_held(s, "parent", "top/a") and is_held(s, "a", "top/a") and not is_held(s, "sibling")


def test_an_item_moved_to_another_target_stays_held(s):
    failed_copy(s, "a")
    change(s, "a", target_id="tg1")
    assert is_held(s, "a")


# --- bookkeeping -----------------------------------------------------------------------------------------------------
def test_a_restore_is_not_a_backup(s, monkeypatch):
    called = []
    for owner, name in ((s, "call_script"), (s, "preflight"), (s, "hook_for"), (s.history, "prune"),
                        (s.publisher, "refresh")):
        monkeypatch.setattr(owner, name, lambda *a, name=name: called.append(name))
    s.cfg.config.settings.hook_success = "script.x"
    s.cfg.config.targets = [t.model_copy(update={"min_free_bytes": 10**17}) for t in s.cfg.config.targets]
    s.last_free[TG] = 7
    before = [v.model_dump(exclude={"next_run"}) for v in s.item_views()]
    r = real(s, "a", "b")
    assert r.status == "success" and called == [] and s.last_free == {TG: 7}
    assert [v.model_dump(exclude={"next_run"}) for v in s.item_views()] == before


def test_no_stored_step_has_a_role_that_0_7_does_not_know(s, z):
    dry = dry_run(s, "a", "z")
    r = real(s, "a", "z", dry=dry)
    for run_id in (dry.id, r.id):
        data = json.loads(s.history.con.execute("select data from runs where id = ?", (run_id,)).fetchone()[0])
        assert {st["role"] for st in data["steps"]} == {None, "mount", "umount"}


def test_numbers_left_from_the_dry_run_do_not_stay(s):
    dry = dry_run(s, "a", "b")
    run = record(s, "a", "b", dry=dry)
    run.restore = [r.model_copy() for r in dry.restore]
    s.exec.exit_codes["mount"] = 32
    r = asyncio.run(restore_run.execute(s.runner, run))
    assert statuses(r) == [None, None] and r.restore[0].create is None and r.restore[0].space == []
