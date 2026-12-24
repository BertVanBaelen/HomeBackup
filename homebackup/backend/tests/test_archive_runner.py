"""The runner executes a compressed plan: sweep, tar write, read-back, replace; every failure removes the partial."""

import asyncio
import errno
import os
import pathlib
import shutil
import stat
import threading
import time

import pytest

from homebackup import archive
from homebackup.models import Device, Hooks, Message
from homebackup.store import Store

pytestmark = pytest.mark.skipif(os.name == "nt", reason="POSIX file semantics")

ID = "it5"  # ha-config, SMB target tg3, target_path "homeassistant"


@pytest.fixture
def store(tmp_path):
    s = Store.demo(tmp_path, rsync_seconds=0, start_running=False)
    shutil.rmtree(s.mount_root)  # these tests start from an empty target, not from the demo's folders
    s.cfg.config.items[4] = s.items[ID].model_copy(update={"compress": True})
    return s


def folder(store, rel="homeassistant"):
    return store.mount_root / "tg3" / rel


def previous(store, data=b"OLD-ARCHIVE"):
    f = folder(store)
    f.mkdir(parents=True)
    (f / f"{ID}.tar.zst").write_bytes(data)
    return f / f"{ID}.tar.zst"


def partials(store, rel="homeassistant"):
    f = folder(store, rel)
    return sorted(p.name for p in f.iterdir() if ".partial-" in p.name) if f.exists() else []


def run(store, trigger="manual"):
    return asyncio.run(store.runner.execute(ID, trigger))


def tar_says(store, lines, code=None):
    """The write step prints `lines` (after the fake's own output) and ends with `code`."""
    real = store.exec

    async def fake(argv, on_line, stdout_to=None):
        result = await real(argv, on_line, stdout_to)
        if argv[0] == "tar" and "-c" in argv:
            for line in lines:
                on_line(line)
            return result if code is None else code
        return result

    store.exec = fake
    return real


def test_success_writes_the_archive_and_reports_sizes(store):
    r = run(store)
    final = folder(store) / f"{ID}.tar.zst"
    assert r.status == "success" and r.message is None
    assert final.read_bytes() == b"FAKE-TAR-ZST" and partials(store) == []
    assert r.bytes == len(b"FAKE-TAR-ZST") and r.source_bytes == 10240 and r.files is None and r.exit_code == 0
    assert [(s.role, s.exit_code) for s in r.steps] == [
        ("mount", 0), (None, 0), ("sweep", 0), ("archive", 0), ("verify", 0), ("replace", 0), ("umount", 0)]
    assert [c[0] for c in store.exec.calls] == ["mount", "df", "tar", "tar", "umount"]
    assert store.history.get(r.id).source_bytes == 10240


def test_success_replaces_a_previous_archive(store):
    old = previous(store)
    assert run(store).status == "success"
    assert old.read_bytes() == b"FAKE-TAR-ZST" and partials(store) == []


def test_tar_exit_1_is_a_warning_and_still_replaces(store):
    old = previous(store)
    store.exec.on_call = lambda argv: 1 if argv[0] == "tar" and "-c" in argv else None
    r = run(store)
    assert r.status == "warning" and r.message == Message(code="archive_inexact", params={"exit_code": 1})
    assert old.read_bytes() == b"FAKE-TAR-ZST" and partials(store) == [] and r.exit_code == 1


def test_tar_exit_2_fails_and_keeps_the_previous_archive(store):
    old = previous(store)
    store.exec.on_call = lambda argv: 2 if argv[0] == "tar" and "-c" in argv else None
    r = run(store)
    assert r.status == "failure" and r.message == Message(code="archive_failed", params={"exit_code": 2})
    assert old.read_bytes() == b"OLD-ARCHIVE" and partials(store) == []
    assert r.bytes is None and r.source_bytes is None and store.history.get(r.id).bytes is None  # the partial is gone
    assert ["tar", "--force-local", "--zstd", "-t"] not in [c[:4] for c in store.exec.calls]  # never verified
    assert store.exec.calls[-1][0] == "umount"


@pytest.mark.parametrize("line, code", [
    ("zstd: error 70 : Write error : cannot write block : No space left on device", "archive_no_space"),
    ("tar: -: Cannot write: File too large", "archive_too_large"),
])
def test_tar_write_errors_get_their_own_message(store, line, code):
    old = previous(store)
    tar_says(store, [line, "tar: Child returned status 70"], 2)
    r = run(store)
    assert r.status == "failure" and r.message == Message(code=code)
    assert old.read_bytes() == b"OLD-ARCHIVE" and partials(store) == []


def test_a_full_disk_found_when_flushing_is_no_space(store, monkeypatch):
    old = previous(store)

    def full(fd):
        raise OSError(errno.ENOSPC, "No space left on device")

    monkeypatch.setattr(os, "fsync", full)
    r = run(store)
    assert r.status == "failure" and r.message == Message(code="archive_no_space")
    assert old.read_bytes() == b"OLD-ARCHIVE" and partials(store) == []


def test_a_file_too_large_found_when_flushing_is_too_large(store, monkeypatch):
    old = previous(store)

    def too_large(fd):
        raise OSError(errno.EFBIG, "File too large")

    monkeypatch.setattr(os, "fsync", too_large)
    r = run(store)
    assert r.status == "failure" and r.message == Message(code="archive_too_large")
    assert old.read_bytes() == b"OLD-ARCHIVE" and partials(store) == []


def test_a_failed_read_back_never_replaces(store):
    old = previous(store)
    store.exec.on_call = lambda argv: 2 if argv[0] == "tar" and "-t" in argv else None  # mount has -t too
    r = run(store)
    assert r.status == "failure" and r.message == Message(code="archive_verify_failed", params={"exit_code": 2})
    assert old.read_bytes() == b"OLD-ARCHIVE" and partials(store) == []
    assert next(s for s in r.steps if s.role == "replace").exit_code is None
    assert r.exit_code == 2 and r.bytes is None and r.source_bytes is None  # the read-back's code, no size


def test_a_linked_item_folder_is_refused(store, tmp_path):
    outside = tmp_path / "outside"
    outside.mkdir()
    folder(store).parent.mkdir(parents=True)
    folder(store).symlink_to(outside)
    r = run(store)
    assert r.status == "failure" and r.message == Message(code="archive_folder_unsafe", params={"path": "homeassistant"})
    assert list(outside.iterdir()) == [] and "tar" not in [c[0] for c in store.exec.calls]
    assert store.exec.calls[-1][0] == "umount"
    sweep = next(s for s in r.steps if s.role == "sweep")
    assert sweep.exit_code == 1 and sweep.duration_s is not None and r.bytes is None  # failed, not "not run"


def test_a_missing_nested_folder_is_created(store):
    store.cfg.config.items[4] = store.items[ID].model_copy(update={"target_path": "/a/b/"})
    r = run(store)
    assert r.status == "success"
    assert (folder(store, "a/b") / f"{ID}.tar.zst").read_bytes() == b"FAKE-TAR-ZST" and partials(store, "a/b") == []


def test_sweep_removes_only_this_items_leftovers(store):
    f = folder(store)
    f.mkdir(parents=True)
    (f / f"{ID}.tar.zst.partial-dead").write_bytes(b"stale")
    (f / "other.tar.zst.partial-1").write_bytes(b"not ours")
    r = run(store)
    assert r.status == "success" and partials(store) == ["other.tar.zst.partial-1"]
    assert any(f"{ID}.tar.zst.partial-dead" in line.msg for line in store.history.read_log(r.id))


def drive(store, filesystem):
    store.exec.devices = [Device(device="/dev/sda2", uuid="3E4F-91AB", filesystem=filesystem)]
    store.cfg.config.targets[0] = store.targets["tg1"].model_copy(update={"filesystem": "auto", "min_free_bytes": 0})
    store.cfg.config.items[4] = store.items[ID].model_copy(update={"target_id": "tg1"})


def test_a_vfat_drive_is_refused_after_mounting(store):
    drive(store, "vfat")
    r = run(store)
    assert r.status == "failure"
    assert r.message == Message(code="compress_vfat", params={"filesystem": "vfat", "target": "usb-stick"})
    assert "tar" not in [c[0] for c in store.exec.calls] and store.exec.calls[-1][0] == "umount"
    assert not (store.mount_root / "tg1" / "homeassistant").exists()


def test_an_exfat_drive_runs_and_the_fstype_answer_is_not_a_device(store):
    drive(store, "exfat")
    r = run(store)
    assert r.status == "success"
    assert ["mount", "-o", "rw,noatime", "/dev/sda2"] == store.exec.calls[1][:4]
    assert ["blkid", "-s", "TYPE", "-o", "value", "/dev/sda2"] in store.exec.calls


def test_a_failing_fstype_step_fails_the_run(store):
    drive(store, "exfat")
    store.exec.on_call = lambda argv: 7 if argv[1:3] == ["-s", "TYPE"] else None
    r = run(store)
    assert r.status == "failure" and r.message == Message(code="step_failed", params={"step": 3, "exit_code": 7})


def test_dry_run_changes_nothing_on_the_target(store):
    previous(store)
    (folder(store) / "other.tar.zst.partial-1").write_bytes(b"x")
    (folder(store) / f"{ID}.tar.zst.partial-dead").write_bytes(b"x")

    def tree():
        return sorted((str(p), p.read_bytes() if p.is_file() else None) for p in store.mount_root.rglob("*"))

    before = tree()
    r = run(store, "dry_run")
    assert r.status == "success" and tree() == before
    assert "tar" not in [c[0] for c in store.exec.calls]
    msgs = [line.msg for line in store.history.read_log(r.id)]
    assert f"Dry run: would write {folder(store)}/{ID}.tar.zst (replaces 11 bytes)" in msgs


def test_dry_run_without_a_previous_archive(store):
    r = run(store, "dry_run")
    msgs = [line.msg for line in store.history.read_log(r.id)]
    assert f"Dry run: would write {folder(store)}/{ID}.tar.zst (no previous archive)" in msgs
    assert not folder(store).exists()


def close_fails(monkeypatch, err):
    """Closing the partial's fd raises `err` once (after releasing it, as Linux does): deferred CIFS/NFS errors."""
    fds: list[int] = []
    real_create, real_close = archive.create_partial, os.close

    def create(dfd, name):
        fds.append(real_create(dfd, name))
        return fds[-1]

    def close(fd):
        real_close(fd)
        if fds and fd == fds[0]:
            fds.clear()  # the number is free again: the next fd to get it is not ours
            raise OSError(err, os.strerror(err))

    monkeypatch.setattr(archive, "create_partial", create)
    monkeypatch.setattr(os, "close", close)


@pytest.mark.parametrize("err, code", [(errno.ENOSPC, "archive_no_space"), (errno.EIO, "archive_write_failed")])
def test_a_close_error_on_the_partial_still_cleans_up(store, monkeypatch, err, code):
    old = previous(store)
    close_fails(monkeypatch, err)
    r = run(store)
    assert r.status == "failure" and r.message.code == code and r.ended is not None
    assert old.read_bytes() == b"OLD-ARCHIVE" and partials(store) == [] and store.exec.calls[-1][0] == "umount"
    assert store.history.get(r.id).status == "failure"


def test_the_partial_is_flushed_off_the_event_loop(store, monkeypatch):
    real, seen, ticks = os.fsync, [], [0]

    def fsync(fd):
        before = ticks[0]
        time.sleep(0.2)
        seen.append((threading.get_ident(), before, ticks[0]))
        real(fd)

    monkeypatch.setattr(os, "fsync", fsync)

    async def go():
        task = asyncio.create_task(store.runner.execute(ID, "manual"))
        while not task.done():
            ticks[0] += 1
            await asyncio.sleep(0.01)
        return await task

    assert asyncio.run(go()).status == "success"
    thread, before, after = seen[0]  # the partial's flush (the folder's own fsync in replace stays on the loop)
    assert thread != threading.get_ident() and after > before


def test_a_cancel_during_the_flush_waits_for_it_then_cleans_up(store, monkeypatch):
    old = previous(store)
    inside, release, real = threading.Event(), threading.Event(), os.fsync

    def fsync(fd):
        if not inside.is_set():
            inside.set()
            release.wait(10)
        real(fd)

    monkeypatch.setattr(os, "fsync", fsync)

    async def go():
        task = asyncio.create_task(store.runner.execute(ID, "manual"))
        store.runner._task = task
        assert await asyncio.wait_for(asyncio.to_thread(inside.wait, 10), 11)
        store.runner.cancel(store.runner.current.id)
        await asyncio.sleep(0.1)
        assert not task.done() and len(partials(store)) == 1  # the fd stays open until the flush returns
        release.set()
        return await task

    try:
        r = asyncio.run(go())
    finally:
        release.set()
    assert r.status == "failure" and r.message.code == "cancelled"
    assert old.read_bytes() == b"OLD-ARCHIVE" and partials(store) == [] and store.exec.calls[-1][0] == "umount"


@pytest.mark.parametrize("close_error", [False, True])
def test_cancel_while_tar_writes_removes_the_partial(store, monkeypatch, close_error):
    old = previous(store)
    if close_error:  # the close in `finally` fails: the partial is still removed and the target unmounted
        close_fails(monkeypatch, errno.EIO)
    real = store.exec
    writing = asyncio.Event()

    async def slow(argv, on_line, stdout_to=None):
        if argv[0] == "tar" and "-c" in argv:
            os.write(stdout_to, b"HALF")
            writing.set()
            await asyncio.Event().wait()  # until cancelled
        return await real(argv, on_line, stdout_to)

    store.exec = slow

    async def go():
        task = asyncio.create_task(store.runner.execute(ID, "manual"))
        store.runner._task = task
        await asyncio.wait_for(writing.wait(), 10)
        assert len(partials(store)) == 1
        store.runner.cancel(store.runner.current.id)
        return await task

    r = asyncio.run(go())
    assert r.status == "failure" and r.message.code == "cancelled"
    assert old.read_bytes() == b"OLD-ARCHIVE" and partials(store) == [] and real.calls[-1][0] == "umount"


def test_an_unexpected_error_after_writing_removes_the_partial(store, monkeypatch):
    old = previous(store)
    monkeypatch.setattr("homebackup.archive.replace", lambda *a: (_ for _ in ()).throw(RuntimeError("boom")))
    r = run(store)
    assert r.status == "failure" and r.message.code == "step_failed"
    assert old.read_bytes() == b"OLD-ARCHIVE" and partials(store) == []


def test_a_failed_replace_is_reported(store, monkeypatch):
    previous(store)

    def refuse(*a):
        raise OSError(5, "Input/output error")

    monkeypatch.setattr("homebackup.archive.replace", refuse)
    r = run(store)
    assert r.status == "failure"
    assert r.message == Message(code="archive_replace_failed", params={"reason": "Input/output error"})
    assert partials(store) == []
    assert next(s for s in r.steps if s.role == "replace").exit_code == 1 and r.bytes is None and r.source_bytes is None


def test_a_partial_name_taken_is_refused_and_left_alone(store, monkeypatch):
    monkeypatch.setattr("homebackup.archive.sweep", lambda dfd, item_id: [])  # someone else's file, same name
    p = store.plan_for(store.items[ID])
    name = next(s for s in p.steps if s.role == "verify").argv[-1].rsplit("/", 1)[1]
    folder(store).mkdir(parents=True)
    (folder(store) / name).write_bytes(b"theirs")
    monkeypatch.setattr(store, "plan_for", lambda item, dry_run=False, notes=False: p)
    r = run(store)
    assert r.status == "failure" and r.message == Message(code="archive_partial_exists", params={"name": name})
    assert (folder(store) / name).read_bytes() == b"theirs"


def test_a_huge_stderr_line_without_totals_still_ends(store):
    real = store.exec

    async def noisy(argv, on_line, stdout_to=None):
        if argv[0] == "tar" and "-c" in argv:
            real.calls.append(argv)
            os.write(stdout_to, b"Z")
            on_line("x" * 200_000)
            return 0
        return await real(argv, on_line, stdout_to)

    store.exec = noisy
    r = run(store)
    assert r.status == "success" and r.source_bytes is None and r.bytes == 1


def test_a_failing_sweep_shows_as_a_failed_step(store, monkeypatch):
    def broken(dfd, item_id):
        raise OSError(errno.EIO, "Input/output error")

    monkeypatch.setattr("homebackup.archive.sweep", broken)
    r = run(store)
    sweep = next(s for s in r.steps if s.role == "sweep")
    assert r.status == "failure" and sweep.exit_code == 1 and sweep.duration_s is not None
    assert r.bytes is None and r.exit_code is None and store.exec.calls[-1][0] == "umount"


def test_the_failure_hook_gets_no_size_of_a_removed_partial(store):
    seen = []
    store.call_script = lambda entity, variables: seen.append(variables)
    store.save_item(store.items[ID].model_copy(update={"hooks": Hooks(on_failure="script.failed")}), ID)
    store.exec.on_call = lambda argv: 2 if argv[0] == "tar" and "-t" in argv else None
    r = run(store)
    assert r.status == "failure" and seen[0]["bytes"] == 0 and seen[0]["exit_code"] == 2
    assert store.history.get(r.id).bytes is None


def dir_fsync_fails(monkeypatch, err):
    """Syncing a folder raises `err`; files still sync."""
    real = os.fsync

    def fsync(fd):
        if stat.S_ISDIR(os.fstat(fd).st_mode):
            raise OSError(err, os.strerror(err))
        real(fd)

    monkeypatch.setattr(os, "fsync", fsync)


def test_a_folder_that_cannot_be_synced_after_the_rename_is_a_warning(store, monkeypatch):
    old = previous(store)
    dir_fsync_fails(monkeypatch, errno.EIO)
    r = run(store)
    assert r.status == "warning"
    assert r.message == Message(code="archive_not_synced", params={"reason": os.strerror(errno.EIO)})
    assert old.read_bytes() == b"FAKE-TAR-ZST" and partials(store) == []  # the new archive is in place
    assert r.bytes == len(b"FAKE-TAR-ZST") and next(s for s in r.steps if s.role == "replace").exit_code == 0
    msgs = [line.msg for line in store.history.read_log(r.id)]
    assert not [m for m in msgs if m.startswith("Removed ") and "leftover" not in m]
    assert any("in place" in m and "could not be synced" in m for m in msgs)


@pytest.mark.parametrize("err", sorted({errno.EINVAL, errno.ENOTSUP, errno.EOPNOTSUPP}))  # equal on Linux
def test_a_folder_that_cannot_sync_at_all_is_still_a_success(store, monkeypatch, err):
    previous(store)
    dir_fsync_fails(monkeypatch, err)
    assert run(store).status == "success"


def test_a_failed_rename_keeps_the_previous_archive(store, monkeypatch):
    old = previous(store)
    real = os.rename

    def refuse(src, dst, **kw):
        if ".partial-" in str(src):
            raise OSError(errno.EIO, os.strerror(errno.EIO))
        return real(src, dst, **kw)

    monkeypatch.setattr(os, "rename", refuse)
    r = run(store)
    assert r.status == "failure"
    assert r.message == Message(code="archive_replace_failed", params={"reason": os.strerror(errno.EIO)})
    assert old.read_bytes() == b"OLD-ARCHIVE" and partials(store) == []


def test_the_sync_warning_is_the_run_message_even_when_tar_says_exit_1(store, monkeypatch):
    previous(store)
    store.exec.on_call = lambda argv: 1 if argv[0] == "tar" and "-c" in argv else None
    dir_fsync_fails(monkeypatch, errno.EIO)
    r = run(store)
    assert r.status == "warning" and r.message == Message(code="archive_not_synced", params={"reason": os.strerror(errno.EIO)})
    assert r.exit_code == 1  # the changed files are still in the run's tar exit code and log


def test_a_read_only_target_fails_clearly_and_shows_the_step_as_failed(store, monkeypatch):
    old = previous(store)
    real = os.open

    def refuse(path, flags, *a, **kw):
        if flags & os.O_CREAT and ".partial-" in str(path):
            raise OSError(errno.EROFS, os.strerror(errno.EROFS))
        return real(path, flags, *a, **kw)

    monkeypatch.setattr(os, "open", refuse)
    r = run(store)
    assert r.status == "failure"
    assert r.message == Message(code="archive_write_failed", params={"reason": os.strerror(errno.EROFS)})
    assert next(s for s in r.steps if s.role == "archive").exit_code == -1  # failed, not "not run"; 1 is tar's amber one
    assert old.read_bytes() == b"OLD-ARCHIVE" and partials(store) == []
    assert "tar" not in [c[0] for c in store.exec.calls] and store.exec.calls[-1][0] == "umount"


def test_the_stale_mount_check_runs_off_the_event_loop(store, monkeypatch):
    seen, real_ismount, real_mkdir = [], os.path.ismount, pathlib.Path.mkdir

    def ismount(path):
        seen.append(("ismount", threading.get_ident()))
        return real_ismount(path)

    def mkdir(self, *a, **kw):
        if self.name == "tg3":  # the target's mount point
            seen.append(("mkdir", threading.get_ident()))
        return real_mkdir(self, *a, **kw)

    monkeypatch.setattr(os.path, "ismount", ismount)
    monkeypatch.setattr(pathlib.Path, "mkdir", mkdir)
    assert run(store).status == "success"
    assert {name for name, _ in seen} == {"ismount", "mkdir"}
    assert threading.get_ident() not in {thread for _, thread in seen}


def test_a_flush_error_that_is_not_a_full_disk_says_why(store, monkeypatch):
    old = previous(store)
    real = os.fsync

    def broken(fd):
        if not stat.S_ISDIR(os.fstat(fd).st_mode):
            raise OSError(errno.EIO, os.strerror(errno.EIO))
        real(fd)

    monkeypatch.setattr(os, "fsync", broken)
    r = run(store)
    assert r.status == "failure"
    assert r.message == Message(code="archive_write_failed", params={"reason": os.strerror(errno.EIO)})
    assert old.read_bytes() == b"OLD-ARCHIVE" and partials(store) == [] and store.exec.calls[-1][0] == "umount"


def test_a_folder_that_cannot_be_created_fails_clearly(store, monkeypatch):
    real = os.mkdir

    def refuse(path, *a, **kw):
        if path == "homeassistant":
            raise OSError(errno.EROFS, os.strerror(errno.EROFS))
        return real(path, *a, **kw)

    monkeypatch.setattr(os, "mkdir", refuse)
    r = run(store)
    assert r.status == "failure"
    assert r.message == Message(code="archive_write_failed", params={"reason": os.strerror(errno.EROFS)})
    assert next(s for s in r.steps if s.role == "sweep").exit_code == 1 and store.exec.calls[-1][0] == "umount"


def test_a_target_that_is_full_when_the_file_is_created_says_so(store, monkeypatch):
    real = os.open

    def full(path, flags, *a, **kw):
        if flags & os.O_CREAT and ".partial-" in str(path):
            raise OSError(errno.ENOSPC, os.strerror(errno.ENOSPC))
        return real(path, flags, *a, **kw)

    monkeypatch.setattr(os, "open", full)
    r = run(store)
    assert r.status == "failure" and r.message == Message(code="archive_no_space") and partials(store) == []
