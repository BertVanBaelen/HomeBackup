import errno
import os

import pytest

from homebackup import archive
from homebackup.archive import ArchiveError

pytestmark = pytest.mark.skipif(os.name == "nt", reason="POSIX file semantics")


def _folder(tmp_path, rel="a/b", create=True):
    mount = tmp_path / "mnt"
    mount.mkdir(exist_ok=True)
    return mount, archive.open_folder(str(mount), rel, create)


def test_open_folder_creates_nested(tmp_path):
    mount, dfd = _folder(tmp_path)
    try:
        assert (mount / "a" / "b").is_dir() and not (mount / "a").is_symlink()
        os.close(os.open("probe", os.O_WRONLY | os.O_CREAT, 0o600, dir_fd=dfd))
        assert (mount / "a" / "b" / "probe").is_file()
    finally:
        os.close(dfd)


@pytest.mark.parametrize("inside", [False, True])
def test_open_folder_refuses_symlink_component(tmp_path, inside):
    mount = tmp_path / "mnt"
    mount.mkdir()
    dest = mount / "real" if inside else tmp_path / "outside"
    dest.mkdir()
    (mount / "a").symlink_to(dest)
    with pytest.raises(ArchiveError) as e:
        archive.open_folder(str(mount), "a/b", True)
    assert e.value.code == "archive_folder_unsafe" and e.value.params == {"path": "a/b"}
    assert not (dest / "b").exists()


def test_open_folder_refuses_file_component(tmp_path):
    mount = tmp_path / "mnt"
    (mount / "a").mkdir(parents=True)
    (mount / "a" / "b").write_text("x")
    with pytest.raises(ArchiveError) as e:
        archive.open_folder(str(mount), "a/b", True)
    assert e.value.code == "archive_folder_unsafe"


def test_open_folder_refuses_dotdot(tmp_path):
    mount = tmp_path / "mnt"
    mount.mkdir()
    with pytest.raises(ArchiveError):
        archive.open_folder(str(mount), "../escape", True)
    assert not (tmp_path / "escape").exists()


def test_open_folder_missing_without_create(tmp_path):
    mount = tmp_path / "mnt"
    mount.mkdir()
    with pytest.raises(FileNotFoundError):
        archive.open_folder(str(mount), "a/b", False)
    assert list(mount.iterdir()) == []


def test_create_partial_refuses_existing_and_symlink(tmp_path):
    mount, dfd = _folder(tmp_path)
    try:
        (mount / "a" / "b" / "x.partial").write_text("old")
        with pytest.raises(ArchiveError) as e:
            archive.create_partial(dfd, "x.partial")
        assert e.value.code == "archive_partial_exists" and e.value.params == {"name": "x.partial"}
        assert (mount / "a" / "b" / "x.partial").read_text() == "old"

        planted = tmp_path / "x"  # stands in for /tmp/x, outside the mount
        (mount / "a" / "b" / "y.partial").symlink_to(planted)
        with pytest.raises(ArchiveError):
            archive.create_partial(dfd, "y.partial")
        assert not planted.exists()

        fd = archive.create_partial(dfd, "z.partial")
        os.write(fd, b"new")
        os.close(fd)
        p = mount / "a" / "b" / "z.partial"
        assert p.read_bytes() == b"new" and p.stat().st_mode & 0o777 == 0o600
    finally:
        os.close(dfd)


def test_replace_swaps_content(tmp_path):
    mount, dfd = _folder(tmp_path)
    folder = mount / "a" / "b"
    try:
        (folder / "i.tar.zst").write_bytes(b"old")
        (folder / "i.tar.zst.partial-1").write_bytes(b"new")
        archive.replace(dfd, "i.tar.zst.partial-1", "i.tar.zst")
        assert (folder / "i.tar.zst").read_bytes() == b"new"
        assert sorted(p.name for p in folder.iterdir()) == ["i.tar.zst"]
    finally:
        os.close(dfd)


@pytest.mark.parametrize("code", sorted({errno.EINVAL, errno.ENOTSUP, errno.EOPNOTSUPP}))  # equal on Linux
def test_sync_folder_tolerates_a_folder_that_cannot_be_synced(tmp_path, monkeypatch, code):
    mount, dfd = _folder(tmp_path)
    folder = mount / "a" / "b"
    try:
        (folder / "i.tar.zst.partial-1").write_bytes(b"new")

        def no_sync(fd):
            raise OSError(code, os.strerror(code))

        monkeypatch.setattr(os, "fsync", no_sync)
        archive.replace(dfd, "i.tar.zst.partial-1", "i.tar.zst")
        archive.sync_folder(dfd)  # e.g. some SMB/FUSE mounts: the rename stands
        assert (folder / "i.tar.zst").read_bytes() == b"new"
        monkeypatch.setattr(os, "fsync", lambda fd: (_ for _ in ()).throw(OSError(errno.EIO, "I/O error")))
        (folder / "i.tar.zst.partial-2").write_bytes(b"newer")
        archive.replace(dfd, "i.tar.zst.partial-2", "i.tar.zst")  # the rename alone does not sync
        assert (folder / "i.tar.zst").read_bytes() == b"newer"
        with pytest.raises(OSError):
            archive.sync_folder(dfd)
    finally:
        os.close(dfd)


def test_replace_refuses_directory_final(tmp_path):
    mount, dfd = _folder(tmp_path)
    folder = mount / "a" / "b"
    try:
        (folder / "i.tar.zst").mkdir()
        (folder / "i.tar.zst.partial-1").write_bytes(b"new")
        with pytest.raises(ArchiveError) as e:
            archive.replace(dfd, "i.tar.zst.partial-1", "i.tar.zst")
        assert e.value.code == "archive_replace_failed" and e.value.params == {"reason": "not a file"}
        assert (folder / "i.tar.zst").is_dir() and (folder / "i.tar.zst.partial-1").read_bytes() == b"new"
    finally:
        os.close(dfd)


def test_replace_over_symlink_replaces_the_link(tmp_path):
    mount, dfd = _folder(tmp_path)
    folder = mount / "a" / "b"
    target = tmp_path / "victim"
    target.write_bytes(b"precious")
    try:
        (folder / "i.tar.zst").symlink_to(target)
        (folder / "i.tar.zst.partial-1").write_bytes(b"new")
        archive.replace(dfd, "i.tar.zst.partial-1", "i.tar.zst")
        assert not (folder / "i.tar.zst").is_symlink() and (folder / "i.tar.zst").read_bytes() == b"new"
        assert target.read_bytes() == b"precious"
    finally:
        os.close(dfd)


def test_sweep_removes_only_own_partials(tmp_path):
    mount, dfd = _folder(tmp_path)
    folder = mount / "a" / "b"
    try:
        for name in ["i.tar.zst.partial-0a1b2c3d", "i.tar.zst.partial-ffffffff", "other.tar.zst.partial-1",
                     "i.tar.zst", "notes.txt", "i2.tar.zst.partial-1"]:
            (folder / name).write_bytes(b"x")
        (folder / "i.tar.zst.partial-x").mkdir()
        (folder / "i.tar.zst.partial-link").symlink_to(tmp_path / "victim")
        removed = archive.sweep(dfd, "i")
        assert sorted(removed) == ["i.tar.zst.partial-0a1b2c3d", "i.tar.zst.partial-ffffffff",
                                   "i.tar.zst.partial-link"]
        assert sorted(p.name for p in folder.iterdir()) == [
            "i.tar.zst", "i.tar.zst.partial-x", "i2.tar.zst.partial-1", "notes.txt", "other.tar.zst.partial-1"]
    finally:
        os.close(dfd)


def test_sweep_skips_an_entry_that_becomes_a_directory(tmp_path, monkeypatch):
    mount, dfd = _folder(tmp_path)
    folder = mount / "a" / "b"
    try:
        (folder / "i.tar.zst.partial-1").write_bytes(b"x")
        (folder / "i.tar.zst.partial-2").write_bytes(b"x")
        real = os.lstat

        def swap(name, dir_fd=None):  # after the check, partial-1 is replaced by a directory
            st = real(name, dir_fd=dir_fd)
            if name == "i.tar.zst.partial-1":
                os.unlink(name, dir_fd=dir_fd)
                os.mkdir(name, dir_fd=dir_fd)
            return st

        monkeypatch.setattr(os, "lstat", swap)
        assert archive.sweep(dfd, "i") == ["i.tar.zst.partial-2"]
        assert (folder / "i.tar.zst.partial-1").is_dir()
    finally:
        os.close(dfd)


def test_remove_partial(tmp_path):
    mount, dfd = _folder(tmp_path)
    try:
        (mount / "a" / "b" / "p").write_bytes(b"x")
        archive.remove_partial(dfd, "p")
        assert not (mount / "a" / "b" / "p").exists()
        archive.remove_partial(dfd, "p")  # already gone: no error
    finally:
        os.close(dfd)


def test_a_target_that_refuses_writes_gives_a_clear_error(tmp_path, monkeypatch):
    mount, dfd = _folder(tmp_path)
    try:
        real_open = os.open

        def refuse(path, flags, *a, **kw):
            if flags & os.O_CREAT:
                raise OSError(errno.EROFS, os.strerror(errno.EROFS))
            return real_open(path, flags, *a, **kw)

        monkeypatch.setattr(os, "open", refuse)
        with pytest.raises(ArchiveError) as e:
            archive.create_partial(dfd, "x.partial")
        assert e.value.code == "archive_write_failed" and e.value.params == {"reason": os.strerror(errno.EROFS)}
        monkeypatch.undo()

        def no_mkdir(*a, **kw):
            raise OSError(errno.EROFS, os.strerror(errno.EROFS))

        monkeypatch.setattr(os, "mkdir", no_mkdir)
        with pytest.raises(ArchiveError) as e:
            archive.open_folder(str(mount), "a/new", True)
        assert e.value.code == "archive_write_failed" and e.value.params == {"reason": os.strerror(errno.EROFS)}
    finally:
        os.close(dfd)
