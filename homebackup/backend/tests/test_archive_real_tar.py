"""Real GNU tar + zstd through the real plan and runner; mount/umount/df/blkid stay simulated (they need root)."""

import asyncio
import os
import shutil
import subprocess
from pathlib import Path

import pytest

from homebackup.store import Store
from homebackup.system import real_exec


def _gnu_tar_and_zstd() -> bool:
    if os.name != "posix" or not shutil.which("tar") or not shutil.which("zstd"):
        return False
    out = subprocess.run(["tar", "--version"], check=False, capture_output=True, text=True).stdout
    return "GNU tar" in out.splitlines()[0] if out else False


pytestmark = pytest.mark.skipif(not _gnu_tar_and_zstd(), reason="needs POSIX, GNU tar and zstd")

ID = "it5"  # ha-config, source /homeassistant, SMB target tg3, target_path "homeassistant"


@pytest.fixture
def src(tmp_path):
    d = tmp_path / "src"
    (d / "sub").mkdir(parents=True)
    (d / "configuration.yaml").write_text("homeassistant:\n  name: test\n" * 200)
    (d / "sub" / "a.txt").write_text("hello\n")
    return d


@pytest.fixture
def store(tmp_path, src):
    s = Store.demo(tmp_path / "data", rsync_seconds=0, start_running=False)
    s.cfg.config.items[4] = s.items[ID].model_copy(update={"compress": True})
    fake = s.exec

    async def hybrid(argv, on_line, stdout_to=None):
        """Every tar is real (reading `src` where the plan says /homeassistant); the rest is simulated."""
        if argv[0] == "tar":
            argv = [str(src) if a == "/homeassistant" else a for a in argv]
            return await (real_exec(argv, on_line, stdout_to) if stdout_to is not None else real_exec(argv, on_line))
        return await fake(argv, on_line, stdout_to)

    s.exec = hybrid
    return s


def final(store) -> Path:
    return store.mount_root / "tg3" / "homeassistant" / f"{ID}.tar.zst"


def partials(store):
    f = final(store).parent
    return sorted(p.name for p in f.iterdir() if ".partial-" in p.name) if f.exists() else []


def listing(path: Path) -> list[str]:
    r = subprocess.run(["tar", "--force-local", "--zstd", "-tf", str(path)], capture_output=True, text=True, check=True)
    return r.stdout.split()


def run(store):
    return asyncio.run(store.runner.execute(ID, "manual"))


def test_first_run_writes_a_readable_archive_and_a_second_run_replaces_it(store, src):
    r = run(store)
    assert r.status == "success", r.message
    assert {"./configuration.yaml", "./sub/a.txt"} <= set(listing(final(store))) and partials(store) == []
    assert r.bytes == final(store).stat().st_size and isinstance(r.source_bytes, int) and r.source_bytes > 0
    inode = final(store).stat().st_ino

    (src / "new.txt").write_text("second\n")
    r = run(store)
    assert r.status == "success", r.message
    assert "./new.txt" in listing(final(store)) and final(store).stat().st_ino != inode and partials(store) == []


def test_a_missing_source_fails_and_keeps_the_previous_archive(store, src):
    assert run(store).status == "success"
    good = final(store).read_bytes()
    shutil.rmtree(src)
    r = run(store)
    assert r.status == "failure" and r.message.code == "archive_failed"
    assert final(store).read_bytes() == good and partials(store) == [] and r.bytes is None


def test_a_partial_damaged_before_the_read_back_never_replaces(store, src):
    assert run(store).status == "success"
    good = final(store).read_bytes()
    real = store.exec

    async def truncate(argv, on_line, stdout_to=None):
        if argv[0] == "tar" and "-t" in argv:
            p = Path(argv[-1])
            p.write_bytes(p.read_bytes()[: p.stat().st_size // 2])
        return await real(argv, on_line, stdout_to)

    store.exec = truncate
    (src / "big.txt").write_text("x" * 100_000)
    r = run(store)
    assert r.status == "failure" and r.message.code == "archive_verify_failed"
    assert final(store).read_bytes() == good and partials(store) == [] and r.bytes is None
