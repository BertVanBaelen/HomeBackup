"""The plan and the run of a restore from a cloud target, with fake programs (add-cloud-targets 9.1)."""

import asyncio
import json
import os
import shutil
import stat
from datetime import timedelta
from pathlib import Path

import pytest
from helpers import backed_up
from test_cloud_secret import OBSCURED, SECRET, save
from test_cloud_target import BOX, R2, target
from test_restore_run import (
    TG,
    add,
    calls,
    change,
    codes,
    copied,
    dry_run,
    hold,
    is_copy,
    kinds,
    real,
    record,
    source,
    statuses,
    tree,
    undo_root,
    until,
    with_worker,
)

from homebackup import cloud, restore, restore_run
from homebackup.models import Message, TargetIn
from homebackup.overlap import overlaps
from homebackup.policy import SOURCE_ROOTS, under
from homebackup.restore import Compare, clash, flags, paths, read_fetch, restorable, restore_plan

posix = pytest.mark.skipif(os.name == "nt", reason="POSIX file semantics")
LOG = ["--config={rclone_config}", "--use-json-log", "--stats=1s", "--stats-log-level=NOTICE", "--contimeout=10s",
       "--timeout=60s", "--low-level-retries=3"]
PLACE = {"r2": f"{R2['account_id']}.r2.cloudflarestorage.com/my-bucket-1", "box": "u123456.your-storagebox.de/homebackup"}


@pytest.fixture(params=["r2", "box"])
def base(request):
    return request.param


@pytest.fixture
def s(store, monkeypatch, base):
    """Items a, b and c on a cloud target, each with a good backup and a source folder; a's backup is the oldest."""
    monkeypatch.setattr(restore, "_measure", lambda path: (1, 10**15))
    store.cfg.config.items = []
    t = save(store, {"r2": R2, "box": BOX}[base], password=SECRET)
    monkeypatch.setattr("test_restore_run.TG", t.id)
    store.tg = t.id
    for n, item_id in enumerate("abc"):
        add(store, item_id, days=9 - n)
    store.exec.calls.clear()
    return store


def edit_target(s, **fields):
    data = s.targets[s.tg].model_dump(exclude={"id"}) | fields
    asyncio.run(s.save_target(TargetIn(**data), s.tg))


def is_fetch(argv):
    return argv[:2] == ["rclone", "copy"]


def fetches(s):
    return [a for a in calls(s) if is_fetch(a)]


def stats(**fields) -> dict:
    return {"level": "notice", "msg": "\nTransferred: ...", "stats": {
        "bytes": 0, "totalBytes": 0, "transfers": 0, "listed": 1, "speed": 0, "eta": None} | fields}


def skipped(name: str, size: int = 8, what: str = "copy") -> dict:
    return {"level": "notice", "msg": "Skipped ...", "skipped": what, "size": size, "object": name}


def prints(s, item_id: str, code: int, *entries: dict, look: bool | None = None):
    """The fetch of this item prints these lines and ends with `code`; the rest stays as it was. `look`: only the one
    that lists what differs, or only the one that fetches it."""
    fake = s.exec

    class Prints:
        calls = fake.calls

        async def __call__(self, argv, on_line, stdout_to=None):
            if (not is_fetch(argv) or not argv[2].endswith(f"/{item_id}")
                    or look is not None and look != ("--dry-run" in argv)):
                return await fake(argv, on_line, stdout_to)
            fake.calls.append(argv)
            for e in entries:
                on_line(json.dumps(e))
            return code

    s.exec = Prints()


# --- the plan --------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("dry", [True, False])
def test_the_argv_of_every_step(s, base, dry):
    items = [s.items[i] for i in "bca"]
    plan = restore_plan(s, s.targets[s.tg], items, "run1", dry)
    assert plan.error is None and [st.n for st in plan.steps] == list(range(1, len(plan.steps) + 1))
    want, root = [], cloud.remote_path(s.targets[s.tg])
    for i in "abc":  # the oldest backup first
        undo, staging = (p.as_posix() for p in paths(s, "run1", s.items[i]))
        src, own = source(s, i).resolve().as_posix(), [
            "rsync", "-r", "-t", "-l", "--safe-links", "--modify-window=-1"]
        fetch = ["rclone", "copy", f"{root}/docs/{i}", staging, *LOG, f"--compare-dest={src}/", "--no-update-dir-modtime",
                 "--exclude=*.hb-partial"]
        want.append(("fetch", [*fetch, "--dry-run"]))
        if not dry:
            want += [("fetch", fetch),
                     ("compare", [*own, "--dry-run", "--out-format=%i %l %n", "--stats", f"{staging}/", f"{src}/"]),
                     ("copy", [*own, "--info=progress2", "--outbuf=L", "--stats", "--backup", f"--backup-dir={undo}",
                               f"{staging}/", f"{src}/"])]
    assert [(st.role, st.argv) for st in plan.steps] == want
    for step, name in zip(plan.steps, ["fetch_check"] if dry else ["fetch_check", "fetch"], strict=False):
        assert (step.origin, step.item_id) == ("core", "a")
        assert step.title == Message(code=f"step_{name}", params={"item": "n-a"})
        assert step.why == Message(code=f"why_{name}", params={"item": "n-a", "place": PLACE[base]})


@pytest.mark.parametrize("path", ["/share", "/share/deep/docs ", "/homeassistant", "/backup"])
def test_rclone_never_writes_into_a_source(s, path):
    change(s, "a", source=path)
    for dry in (True, False):
        plan = restore_plan(s, s.targets[s.tg], [s.items["a"]], "run1", dry)
        assert plan.error is None
        for argv in (st.argv for st in plan.steps if st.argv[0] == "rclone"):
            assert under(argv[3], s.data_dir.as_posix())
            assert not any(under(argv[3], r) for r in (*SOURCE_ROOTS, *(p.as_posix() for p in s.sources.values())))


def test_a_staging_folder_in_a_source_is_refused(s, monkeypatch):
    monkeypatch.setattr(restore, "paths", lambda *a: (Path("/undo"), source(s, "a") / "x"))
    plan = restore_plan(s, s.targets[s.tg], [s.items["a"]], "run1", False)
    assert plan.steps == [] and plan.error == Message(code="rclone_shape", params={"reason": "path"})


def test_flags_written_by_hand_on_a_cloud_target_do_not_count():
    assert flags(target(R2, rsync_flags="-a --delete"), False) == [
        "-r", "-t", "-l", "--safe-links", "--modify-window=-1"]


# --- which items -----------------------------------------------------------------------------------------------------
def test_every_item_is_offered_with_the_note_on_owners(s):
    rows = restorable(s, s.targets[s.tg])
    assert [(r.item_id, r.message) for r in rows] == [("a", None), ("b", None), ("c", None)]
    assert "restore_note_owners" in [n.code for n in rows[0].notes] and calls(s) == []


def test_edited_since_the_last_good_backup(s, base):
    edits = ([{"account_id": "f" * 32}, {"jurisdiction": "eu"}, {"bucket": "other"}] if base == "r2"
             else [{"host": "u9.your-storagebox.de"}, {"folder": "other"}])
    before = s.targets[s.tg].model_dump()
    for edit in edits:
        edit_target(s, **edit)
        assert {r.message.code for r in restorable(s, s.targets[s.tg])} == {"restore_item_changed"}, edit
        edit_target(s, **{k: before[k] for k in edit})
    assert {r.message for r in restorable(s, s.targets[s.tg])} == {None}
    change(s, "a", target_path="moved")
    change(s, "b", source="/share/other")
    assert [r.message and r.message.code for r in restorable(s, s.targets[s.tg])] == [
        "restore_item_changed", "restore_item_changed", None]


def test_an_item_of_another_target_that_points_at_the_same_place(s, base):
    other = save(s, {"r2": R2, "box": BOX}[base], name="same", password=SECRET)
    add(s, "x", target_id=other.id, target_path="docs/a/deep")
    path = f"{PLACE[base]}/docs/a/deep"  # a host name comes first: no slash before it
    assert restorable(s, s.targets[s.tg])[0].message == Message(
        code="restore_overlap", params={"item": "n-x", "path": path})
    assert [c.message.params for c in overlaps(s, s.items["a"])] == [{"item": "n-x", "dest": path}]
    elsewhere = save(s, {"r2": R2, "box": BOX}[base], name="else", password=SECRET,
                     **({"bucket": "other"} if base == "r2" else {"folder": "other"}))
    change(s, "x", target_id=elsewhere.id)
    assert restorable(s, s.targets[s.tg])[0].message is None


# --- what the dry run found ------------------------------------------------------------------------------------------
def test_read_fetch_counts(tmp_path):
    (tmp_path / "sub").mkdir()
    (tmp_path / "sub" / "old").write_text("12345")
    found = read_fetch([("new", 3), ("sub/old", 4), ("sub/new", 1), ("d/e/f", 2)], tmp_path.as_posix())
    assert found == Compare(create=3, replace=1, bytes=10, old_bytes=5, blocked=None)
    assert read_fetch([], tmp_path.as_posix()) == Compare(0, 0, 0, 0, None)
    assert read_fetch([("x\0y", 1)], tmp_path.as_posix()) is None


@posix
@pytest.mark.parametrize("name, shown", [("a\nb", "a\nb"), ("a\nb", "a␊b"), ("a␊b", "a‛␊b"), ("a\x7f", "a␡"),
                                         (r"a\#012b", r"a\#012b")])
def test_read_fetch_names(tmp_path, name, shown):
    """rclone shows a control character as its symbol, and that symbol itself with a mark before it."""
    (tmp_path / name).write_text("123")
    assert read_fetch([(shown, 9)], tmp_path.as_posix()) == Compare(0, 1, 9, 3, None)


@posix
@pytest.mark.parametrize("to", ["/etc", "../x", "real"])
def test_read_fetch_links(tmp_path, to):
    (tmp_path / "file").symlink_to(to)
    found = read_fetch([("file", 1)], tmp_path.as_posix())
    assert (found.create, found.replace) == (0, 1)
    assert found.blocked == (None if to == "real" else f"{tmp_path.as_posix()}/file")
    # rclone saw the files below a folder link and did not fetch the ones that are the same: replacing the link by a
    # folder with only the others would lose them
    (tmp_path / "folder").symlink_to(to)
    assert read_fetch([("folder/x", 1)], tmp_path.as_posix()).blocked == f"{tmp_path.as_posix()}/folder"


# --- the run ---------------------------------------------------------------------------------------------------------
@posix
def test_a_dry_run_writes_nothing_and_fills_in_the_numbers(s):
    before = tree(s.sources["/share"])
    seen = []
    s.exec.on_call = lambda argv: seen.append([p.name for p in (s.data_dir / "tmp").glob("*/*")])
    r = dry_run(s, "a", "b")
    assert (r.status, r.message, r.undo, r.files) == ("success", None, None, None)
    assert [a[0] for a in s.exec_dry] == ["rclone"] * 2 and all("--dry-run" in a for a in s.exec_dry)
    assert all(names and set(names) <= {"rclone.conf", "known_hosts"} for names in seen)  # no staging folder
    assert not undo_root(s).exists() and tree(s.sources["/share"]) == before
    assert list((s.data_dir / "tmp").iterdir()) == []
    a = r.restore[0]
    assert (a.create, a.replace, a.bytes, a.files) == (1, 0, 8, None)
    assert [(x.folder, x.need) for x in a.space] == [("destination", 8 + 4096), ("undo", 0), ("staging", 8 + 4096)]
    assert r.steps[0].output == ["1 new, 0 replaced"]


@posix
def test_a_restore_fetches_compares_and_copies(s):
    dry = dry_run(s, "a", "b")
    modes = []

    def look(argv):
        if is_fetch(argv) and "--dry-run" not in argv:
            modes.append((stat.S_IMODE(os.stat(argv[3]).st_mode), os.listdir(argv[3]),
                          [a for a in argv if a.startswith("--config=")]))

    s.exec.on_call = look
    r = real(s, "a", "b", dry=dry)
    assert r.status == "success" and statuses(r) == ["success"] * 2 and (r.files, r.bytes, r.exit_code) == (2, 16, 0)
    assert kinds(s) == ["rclone", "rclone", "compare", "copy"] * 2 and copied(s) == ["a", "b"]
    tmp = s.data_dir / "tmp" / r.id
    assert modes == [(0o700, [], [f"--config={tmp.as_posix()}/rclone.conf"])] * 2 and not tmp.exists()
    saved = s.history.get(r.id)
    assert [st.role for st in saved.steps] == [None] * 8 and [st.exit_code for st in saved.steps] == [0] * 8
    text = saved.model_dump_json() + "".join(line.msg for line in s.history.read_log(r.id))
    assert SECRET not in text and OBSCURED not in text and "--config={rclone_config}" in text


@posix
def test_a_count_that_does_not_match_is_unreadable(s):
    plain = s.exec
    prints(s, "a", 0, skipped("x"), skipped("d", what="set directory modification time"), stats(transfers=2))
    r = dry_run(s, "a", "b")
    assert codes(r) == {"a": "restore_unreadable", "b": None}
    s.exec = plain
    prints(s, "a", 0)  # no statistics at all
    assert codes(dry_run(s, "a")) == {"a": "restore_unreadable"}


@posix
@pytest.mark.parametrize("dry, look", [(True, True), (False, True), (False, False)])
@pytest.mark.parametrize("code, transfers", [(0, 0), (0, 1), (3, 0)])  # 1: a file with the name of the folder
def test_nothing_there_is_not_nothing_to_do(s, dry, look, code, transfers):
    before = None if dry else dry_run(s, "a", "b")
    entries = [skipped("a")] * transfers if look else []
    prints(s, "a", code, *entries, stats(listed=0, transfers=transfers), look=look)
    r = dry_run(s, "a", "b") if dry else real(s, "a", "b", dry=before)
    assert codes(r) == {"a": "restore_folder_missing", "b": None} and r.status == "failure"
    assert r.restore[0].message.params == {"path": "docs/a"} and copied(s) == ([] if dry else ["b"])


@posix
@pytest.mark.parametrize("dry, look", [(True, True), (False, True), (False, False)])
@pytest.mark.parametrize("code", [1, 5, 6, 8, 10, 143])
def test_a_fetch_that_fails_halfway_applies_nothing(s, dry, look, code):
    before = None if dry else dry_run(s, "a", "b")
    prints(s, "a", code, *[skipped("x")] * look, stats(transfers=1), look=look)
    r = dry_run(s, "a", "b") if dry else real(s, "a", "b", dry=before)
    assert codes(r) == {"a": "restore_fetch_failed", "b": None}
    assert r.restore[0].message.params == {"exit_code": code} and r.restore[0].copy_started is False
    if not dry:
        assert kinds(s) == ["rclone"] * (1 if look else 2) + ["rclone", "rclone", "compare", "copy"]
        assert copied(s) == ["b"]
    assert not list((s.data_dir / "tmp").glob("restore-*"))


@posix
@pytest.mark.parametrize("line, code", [
    ({"level": "error", "msg": "dial tcp: connection refused"}, "host_unreachable"),
    ({"level": "error", "msg": "ssh: unable to authenticate"}, "cloud_credentials"),
    # the local side of a fetch is the staging folder, not the source
    ({"level": "error", "msg": "no space left on device", "object": "Local file system at /x"}, "restore_fetch_failed")])
def test_why_a_fetch_failed(s, line, code):
    prints(s, "a", 1, line, stats())
    assert codes(dry_run(s, "a")) == {"a": code}


@posix
def test_no_space_in_staging_is_known_before_the_fetch(s, monkeypatch):
    prints(s, "a", 0, skipped("mine.txt", 5000), skipped("new", 1), stats(transfers=2), look=True)
    dry = dry_run(s, "a", "b")
    need = 5001 + 2 * 4096
    assert dry.restore[0].space[2].need == need
    room = need + restore.GIB
    for free, fetched in ((room - 1, 0), (room, 1)):
        monkeypatch.setattr(restore, "_measure", lambda path, free=free: (
            (2, free) if path.startswith(f"{s.data_dir.as_posix()}/tmp/") and path.endswith("/a") else (1, 10**15)))
        calls(s).clear()
        r = real(s, "a", "b", dry=dry)
        assert len([a for a in fetches(s) if a[2].endswith("/a") and "--dry-run" not in a]) == fetched
        assert (codes(r)["a"] == "restore_no_space") is (not fetched) and codes(r)["b"] is None


@posix
def test_the_source_was_lost_after_the_dry_run(s, monkeypatch):
    """What must be fetched is looked up again: the numbers of the dry run are the difference with the source then."""
    plain = s.exec
    prints(s, "a", 0, stats(listed=9))
    dry = dry_run(s, "a")
    assert (dry.restore[0].create, dry.restore[0].bytes) == (0, 0)
    s.exec = plain
    prints(s, "a", 0, skipped("big", 10**9), stats(transfers=1), look=True)
    monkeypatch.setattr(restore, "_measure", lambda path: (
        (2, restore.GIB) if path.startswith(f"{s.data_dir.as_posix()}/tmp/") else (1, 10**15)))
    r = real(s, "a", dry=dry)
    assert codes(r) == {"a": "restore_no_space"} and ["--dry-run" in a for a in fetches(s)] == [True]


@posix
def test_objects_that_a_retry_lists_again_count_once(s):
    prints(s, "a", 0, *[skipped("x", 4), skipped("y", 4)] * 2, skipped("z", 4), stats(transfers=5))
    r = dry_run(s, "a")
    assert (r.status, r.restore[0].create, r.restore[0].bytes) == ("success", 3, 12)
    assert r.restore[0].space[2].need == 12 + 3 * 4096


def test_a_name_that_is_a_file_and_a_folder(tmp_path):
    dest = tmp_path.as_posix()
    assert clash([("sub/x", 1), ("subs", 1), ("sub/y", 1), ("z", 1)], dest) is None
    assert clash([("a/sub/deep/x", 1), ("z", 1), ("a/sub", 1)], dest) == "a/sub"
    (tmp_path / "folder").mkdir()
    (tmp_path / "file").write_text("x")
    assert clash([("file", 1), ("folder/x", 1)], dest) is None
    assert clash([("z", 1), ("folder", 1)], dest) == "folder"
    assert clash([("z", 1), ("file/deep/x", 1)], dest) == "file"


@posix
def test_a_link_to_a_folder_is_no_folder_in_the_way_of_a_file(tmp_path):
    (tmp_path / "folder").mkdir()
    (tmp_path / "link").symlink_to("folder")
    assert clash([("link", 1)], tmp_path.as_posix()) is None
    assert clash([("folder", 1)], tmp_path.as_posix()) == "folder"


@posix
@pytest.mark.parametrize("dry", [True, False])
def test_a_clash_on_the_target_is_refused_before_the_fetch(s, dry):
    before = None if dry else dry_run(s, "a", "b")
    prints(s, "a", 0, skipped("sub"), skipped("sub/x"), stats(transfers=2, listed=3), look=True)
    r = dry_run(s, "a", "b") if dry else real(s, "a", "b", dry=before)
    assert codes(r) == {"a": "restore_file_and_folder", "b": None}
    assert r.restore[0].message.params == {"path": "sub"} and copied(s) == ([] if dry else ["b"])


@posix
def test_cancel_during_a_fetch(s):
    dry = dry_run(s, "a", "b")

    async def body():
        inside, _ = hold(s, lambda a: is_fetch(a) and "--dry-run" not in a)
        r = record(s, "a", "b", dry=dry)
        s.runner.request_restore(r)
        await inside.wait()
        assert (s.data_dir / "tmp" / r.id / "a").is_dir() and (s.data_dir / "tmp" / r.id / "rclone.conf").is_file()
        s.runner.cancel(r.id)
        await until(lambda: not s.runner.busy())
        return s.history.get(r.id)

    r = asyncio.run(with_worker(s, body))
    assert (r.status, r.message.code, statuses(r)) == ("failure", "cancelled", ["failure", None])
    assert not (s.data_dir / "tmp" / r.id).exists() and copied(s) == [] and not undo_root(s).exists()


@posix
@pytest.mark.parametrize("dry", [True, False])
def test_without_its_secret_nothing_runs(s, dry):
    before = dry_run(s, "a", "b")
    s.cfg.delete_password(s.tg)
    r = dry_run(s, "a", "b") if dry else real(s, "a", "b", dry=before)
    assert (r.status, r.message, statuses(r)) == ("failure", Message(code="cloud_secret_missing"), [None, None])
    assert not (dry and s.exec_dry) and calls(s) == [] and not (s.data_dir / "tmp" / r.id).exists()


@posix
def test_a_secret_with_a_line_break_is_a_readable_failure(s, monkeypatch):
    monkeypatch.setattr(s, "_stored_secret", lambda t: "x\nsftp_ssh = evil")
    r = dry_run(s, "a")
    assert (r.status, r.message) == ("failure", Message(code="cloud_secret")) and s.exec_dry == []
    assert not (s.data_dir / "tmp" / r.id).exists()


# --- something changed -----------------------------------------------------------------------------------------------
@posix
@pytest.mark.parametrize("backup_after", [False, True])
def test_the_target_was_edited_since_the_dry_run(s, base, backup_after):
    dry = dry_run(s, "a")
    edit_target(s, **({"account_id": "f" * 32} if base == "r2" else {"folder": "other"}))
    if backup_after:  # recorded as older than the dry run: only the place tells
        backed_up(s, "a", started=dry.started - timedelta(minutes=1))
    r = real(s, "a", dry=dry)
    assert codes(r) == {"a": "restore_stale"} and calls(s) == []


@posix
def test_the_target_was_edited_while_the_plan_was_made(s, monkeypatch):
    ready = restore_run._ready

    def edited_meanwhile(*args):
        out = ready(*args)
        s.cfg.config.targets = [t.model_copy(update={"username": "u1"}) if t.id == s.tg else t for t in s.targets.values()]
        return out

    monkeypatch.setattr(restore_run, "_ready", edited_meanwhile)
    r = dry_run(s, "a")  # its plan is for one place and the configuration would be for another
    assert (r.status, r.message) == ("failure", restore_run.STALE) and s.exec_dry == []


@posix
def test_a_backup_since_the_dry_run(s):
    dry = dry_run(s, "a")
    backed_up(s, "a")
    assert codes(real(s, "a", dry=dry)) == {"a": "restore_stale"} and calls(s) == []


# --- through the worker ----------------------------------------------------------------------------------------------
@posix
def test_the_dry_run_and_the_restore_as_the_ui_starts_them(s):
    async def body():
        dry_id = s.start_restore(s.tg)
        await until(lambda: not s.runner.busy())
        run_id = s.start_restore(s.tg, dry_id, ["b"])
        await until(lambda: not s.runner.busy())
        return s.history.get(dry_id), s.history.get(run_id)

    dry, r = asyncio.run(with_worker(s, body))
    assert statuses(dry) == ["success"] * 3 and (r.status, statuses(r)) == ("success", ["success"])
    assert [a for a in calls(s) if is_copy(a)] and copied(s) == ["b"] and TG not in {r.item_id, dry.item_id}


@posix
def test_a_missing_source_folder_comes_back(s):
    shutil.rmtree(source(s, "a"))
    assert real(s, "a").status == "success" and source(s, "a").is_dir()
