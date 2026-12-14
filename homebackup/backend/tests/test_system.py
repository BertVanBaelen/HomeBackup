import asyncio
import os
import shutil

import pytest

from homebackup import system
from homebackup.system import FakeExec, NotAllowed, parse_blkid_export, parse_progress, parse_stats, real_exec

posix = pytest.mark.skipif(os.name == "nt", reason="POSIX file semantics")


def test_blkid_export():
    text = "DEVNAME=/dev/sda2\nUUID=3E4F-91AB\nTYPE=exfat\n\nDEVNAME=/dev/sdb1\nLABEL=HB-ARCHIVE\nUUID=a-b\nTYPE=ext4\n"
    d = parse_blkid_export(text)
    assert [x.device for x in d] == ["/dev/sda2", "/dev/sdb1"]
    assert d[0].uuid == "3E4F-91AB" and d[0].label is None and d[1].label == "HB-ARCHIVE"


def test_progress_line():
    assert parse_progress("  1,234,567  47%   38.12MB/s    0:11:02 (xfr#12, to-chk=100/2000)") == (
        1234567, 47.0, int(38.12 * 1024**2), 662)
    assert parse_progress("sending incremental file list") is None


def test_stats():
    lines = ["Number of regular files transferred: 2,318", "Total transferred file size: 15,676,334 bytes",
             "Number of deleted files: 12"]
    assert parse_stats(lines) == {"files": 2318, "bytes": 15676334, "deleted": 12}


def test_fake_exec_refuses_programs_outside_allow_list():
    with pytest.raises(NotAllowed):
        asyncio.run(FakeExec([])(["sh", "-c", "rm -rf /"], print))


def test_real_exec_stdout_to_existing_file_fails_without_truncating(tmp_path):
    out = tmp_path / "out"
    out.write_bytes(b"keep")
    with pytest.raises(FileExistsError):
        asyncio.run(real_exec(["find", str(tmp_path)], print, stdout_to=str(out)))
    assert out.read_bytes() == b"keep"


@posix
def test_real_exec_stdout_to_symlink_fails(tmp_path):
    victim = tmp_path / "victim"
    (tmp_path / "out").symlink_to(victim)
    with pytest.raises(FileExistsError):
        asyncio.run(real_exec(["find", str(tmp_path)], print, stdout_to=str(tmp_path / "out")))
    assert not victim.exists()


@posix
def test_real_exec_stdout_to_new_path_is_private(tmp_path):
    out = tmp_path / "out"
    assert asyncio.run(real_exec(["find", str(tmp_path / "x"), "-print0"], print, stdout_to=str(out))) != 0
    assert out.stat().st_mode & 0o777 == 0o600


@posix
def test_real_exec_stdout_to_fd(tmp_path):
    (tmp_path / "f").write_bytes(b"")
    fd = os.open(tmp_path / "out", os.O_WRONLY | os.O_CREAT, 0o600)
    try:
        assert asyncio.run(real_exec(["find", str(tmp_path / "f")], print, stdout_to=fd)) == 0
        os.write(fd, b"after")  # left open for the caller
    finally:
        os.close(fd)
    assert (tmp_path / "out").read_bytes() == f"{tmp_path / 'f'}\n".encode() + b"after"


@posix
@pytest.mark.skipif(shutil.which("tar") is None, reason="needs tar")
def test_real_exec_drops_tar_options(monkeypatch):
    monkeypatch.setattr(system, "ALLOWED", (*system.ALLOWED, "tar"))
    monkeypatch.setenv("TAR_OPTIONS", "--definitely-not-an-option")
    assert asyncio.run(real_exec(["tar", "--version"], lambda _: None)) == 0


def test_fake_exec_stdout_to_path_and_fd(tmp_path):
    fake = FakeExec([])
    fake.find_output = [b"/src/a"]
    asyncio.run(fake(["find", "/src"], print, stdout_to=str(tmp_path / "p")))
    assert (tmp_path / "p").read_bytes() == b"/src/a\0"
    with pytest.raises(FileExistsError):
        asyncio.run(fake(["find", "/src"], print, stdout_to=str(tmp_path / "p")))
    fd = os.open(tmp_path / "q", os.O_WRONLY | os.O_CREAT | getattr(os, "O_BINARY", 0), 0o600)
    try:
        asyncio.run(fake(["find", "/src"], print, stdout_to=fd))
    finally:
        os.close(fd)
    assert (tmp_path / "q").read_bytes() == b"/src/a\0"
