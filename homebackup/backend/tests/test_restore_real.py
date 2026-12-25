"""Real rsync, GNU tar and zstd through the real restore plan and runner, on hostile and odd data.

mount/umount/blkid stay simulated (they need privileges), and so does the free space (the rule keeps 1 GiB free)."""

import io
import os
import shutil
import stat
import subprocess
import tarfile
import tempfile
from pathlib import Path

import pytest
from helpers import backed_up
from test_restore_run import TG, add, change, dry_run, on_target, real, source, undo_root

from homebackup import restore, runner
from homebackup.system import real_exec


def _programs() -> bool:
    if os.name != "posix" or not all(map(shutil.which, ("tar", "zstd", "rsync"))):
        return False
    return "GNU tar" in subprocess.run(["tar", "--version"], check=False, capture_output=True, text=True).stdout


pytestmark = pytest.mark.skipif(not _programs(), reason="needs POSIX, GNU tar, zstd and rsync")
both = pytest.mark.parametrize("compress", [False, True], ids=["mirror", "archive"])

OLD, NEW = 1_600_000_000, 1_700_000_000


class Hybrid:
    """rsync and tar are real, on the argv as planned; the rest is simulated."""

    def __init__(self, fake):
        self.fake, self.calls = fake, []
        self.staged: dict[str, os.stat_result] = {}  # what tar left in the run's own temporary folder

    async def __call__(self, argv, on_line, stdout_to=None):
        self.calls.append(argv)
        if argv[0] not in ("rsync", "tar"):
            return await self.fake(argv, on_line, stdout_to)
        code = await real_exec(argv, on_line, stdout_to)
        if "-x" in argv:
            run_folder = Path(argv[-1]).parent
            self.staged = {str(p.relative_to(run_folder)): os.lstat(p) for p in run_folder.rglob("*")}
        return code


@pytest.fixture
def s(store, monkeypatch):
    monkeypatch.setattr(runner, "UMOUNT_RETRY_S", 0)
    monkeypatch.setattr(restore, "_measure", lambda path: (1, 10**15))
    store.cfg.config.items = []
    store.exec = Hybrid(store.exec)
    return store


@pytest.fixture
def outside(tmp_path):
    d = tmp_path / "outside"
    d.mkdir()
    (d / "secret").write_text("SECRET")
    return d


def write(path: Path, text: str, mtime: int = OLD):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    os.utime(path, (mtime, mtime))


def backup(s, compress: bool, build):
    """Item "a", whose backup holds what `build(folder)` makes. Its source folder holds only mine.txt."""
    add(s, "a", compress=compress)
    if not compress:
        return build(on_target(s, "a"))
    with tempfile.TemporaryDirectory() as d:
        build(Path(d))
        subprocess.run(["tar", "-c", "--zstd", "-f", archive(s), "-C", d, "."], check=True)


def archive(s) -> Path:
    return on_target(s, "a") / "a.tar.zst"


def pack(s, *members):
    """Replaces the archive of item "a" by one of these members: (name, type, link target, mode)."""
    raw = io.BytesIO()
    with tarfile.open(fileobj=raw, mode="w", format=tarfile.GNU_FORMAT) as t:
        for name, kind, link, mode in members:
            info = tarfile.TarInfo(name)
            info.type, info.linkname, info.mode, info.mtime = kind, link, mode, OLD
            data = b"EVIL" if kind == tarfile.REGTYPE else b""
            info.size = len(data)
            t.addfile(info, io.BytesIO(data))
    archive(s).write_bytes(subprocess.run(["zstd", "-c"], input=raw.getvalue(), capture_output=True, check=True).stdout)


def files(root: Path) -> dict[str, object]:
    """Every file (content, mtime) and link (its target) below `root`, by relative name."""
    return {str(p.relative_to(root)): os.readlink(p) if p.is_symlink() else (p.read_bytes(), int(p.stat().st_mtime))
            for p in root.rglob("*") if p.is_symlink() or p.is_file()}


def undone(s, run) -> dict[str, object]:
    return files(Path(run.undo) / "a") if run.undo else {}


def result(run):
    row = run.restore[0]
    return row.status, row.message and row.message.code


# --- the normal case -------------------------------------------------------------------------------------------------
def check_replace_create_keep(s, compress):
    def build(d):
        for name in ("older.txt", "newer.txt", "deep/er/new.txt"):
            write(d / name, "backup " + name)

    backup(s, compress, build)
    src = source(s, "a")
    write(src / "older.txt", "live", OLD - 1000)
    write(src / "newer.txt", "live, edited later", NEW)
    mine = files(src)["mine.txt"]

    r = real(s, "a")
    assert result(r) == ("success", None) and (r.restore[0].create, r.restore[0].replace) == (1, 2)
    after = {"mine.txt": mine} | {n: (f"backup {n}".encode(), OLD) for n in ("older.txt", "newer.txt", "deep/er/new.txt")}
    assert files(src) == after
    assert undone(s, r) == {"older.txt": (b"live", OLD - 1000), "newer.txt": (b"live, edited later", NEW)}
    assert r.undo_bytes == len("live") + len("live, edited later")

    r = real(s, "a")
    assert result(r) == ("success", None) and (r.restore[0].create, r.restore[0].replace, r.files) == (0, 0, 0)
    assert r.undo is None and files(src) == after and len(os.listdir(undo_root(s))) == 1  # only the first run's
    assert not list((s.data_dir / "tmp").iterdir())


@both
def test_replaces_creates_and_keeps(s, compress):
    check_replace_create_keep(s, compress)


@both
def test_the_undo_folder_on_another_file_system(s, tmp_path, compress):
    if not os.path.isdir("/dev/shm") or os.stat("/dev/shm").st_dev == tmp_path.stat().st_dev:
        pytest.skip("needs a second file system")
    with tempfile.TemporaryDirectory(dir="/dev/shm") as d:
        s.sources["/share"] = Path(d)
        check_replace_create_keep(s, compress)


@both
def test_a_source_folder_that_is_gone_is_created(s, compress):
    backup(s, compress, lambda d: write(d / "f", "x"))
    change(s, "a", source="/share/one/two/three")
    backed_up(s, "a")
    r = real(s, "a")
    assert result(r) == ("success", None)
    assert files(s.sources["/share"] / "one/two/three") == {"f": (b"x", OLD)}


@both
def test_odd_names_are_restored_and_counted(s, compress):
    names = ["new\nline", "\n", "é", "-rf", "--delete", r"lit\#012eral", r"\#012", "sp ace ", "tab\t", "back\\slash",
             os.fsdecode(b"not-utf8-\xff"), "d\nir/é\n", ">f+++++++++ 8 x", "a -> b"]

    def build(d):
        for name in names:
            write(d / name, "backup")

    backup(s, compress, build)
    src = source(s, "a")
    for name in names[::2]:
        write(src / name, "live")
    before = files(src)
    r = real(s, "a")
    after = files(src)
    assert result(r) == ("success", None) and {n: after[n][0] for n in names} == dict.fromkeys(names, b"backup")
    created, replaced = after.keys() - before.keys(), {n for n in before if after[n] != before[n]}
    assert (r.restore[0].create, r.restore[0].replace) == (len(created), len(replaced)) == (7, 7)
    assert undone(s, r) == {n: before[n] for n in replaced}


@pytest.mark.parametrize("window, replaced", [("", 1), (" --modify-window=2", 0)])
def test_exfat_times_do_not_count_as_changes(s, window, replaced):
    s.cfg.config.targets = [t.model_copy(update={"rsync_flags": "-rt" + window}) if t.id == TG else t
                            for t in s.cfg.config.targets]
    backup(s, False, lambda d: write(d / "f", "same", OLD + 1))
    write(source(s, "a") / "f", "same", OLD)
    r = real(s, "a")
    assert result(r) == ("success", None) and (r.restore[0].replace, r.files) == (replaced, replaced)
    assert bool(r.undo) == bool(replaced)


def test_a_mirror_leaves_the_archives_of_an_earlier_compress_behind(s):
    def build(d):
        write(d / "f", "x")
        write(d / "a.tar.zst", "archive")
        write(d / "a.tar.zst.partial-aa", "partial")
        write(d / "sub/a.tar.zst", "the user's own")

    backup(s, False, build)
    r = real(s, "a")
    assert result(r) == ("success", None) and r.restore[0].create == 2
    assert files(source(s, "a")).keys() == {"mine.txt", "f", "sub/a.tar.zst"}


# --- links -----------------------------------------------------------------------------------------------------------
@both
def test_links_on_the_target_never_bring_in_what_they_point_to(s, outside, compress):
    def build(d):
        write(d / "file", "x")
        (d / "x").symlink_to(outside)
        (d / "x-file").symlink_to(outside / "secret")
        (d / "esc").symlink_to("../../..")
        (d / "ok").symlink_to("file")

    backup(s, compress, build)
    r = real(s, "a")
    assert result(r) == ("success", None) and r.restore[0].create == 2
    assert files(source(s, "a")).keys() == {"mine.txt", "file", "ok"}
    assert os.readlink(source(s, "a") / "ok") == "file"
    assert not any(name.startswith(("a/x/", "a/esc/")) for name in s.exec.staged)


@both
@pytest.mark.parametrize("name, build", [("sub", lambda d: write(d / "sub/secret", "backup")),
                                         ("file", lambda d: write(d / "file", "backup"))])
def test_a_link_out_of_the_source_is_refused(s, outside, compress, name, build):
    """Such a link would be lost without an undo copy."""
    backup(s, compress, build)
    dry = dry_run(s, "a")  # the link comes after it
    link = source(s, "a") / name
    link.symlink_to(outside if name == "sub" else outside / "secret")
    before, there = files(outside), files(source(s, "a"))
    r = real(s, "a", dry=dry)
    assert result(r) == ("failure", "restore_link_in_way")
    assert r.restore[0].message.params == {"path": str(link)}
    assert files(source(s, "a")) == there and files(outside) == before and undone(s, r) == {}
    if not compress:  # an archive is only compared once it is extracted
        assert result(dry_run(s, "a")) == ("failure", "restore_link_in_way")


@both
def test_a_link_inside_the_source_makes_way_and_is_kept(s, compress):
    backup(s, compress, lambda d: write(d / "sub/f", "backup"))
    src = source(s, "a")
    write(src / "other/f", "other")
    (src / "sub").symlink_to("other")
    r = real(s, "a")
    assert result(r) == ("success", None)
    assert not (src / "sub").is_symlink() and files(src)["sub/f"] == (b"backup", OLD)
    assert files(src)["other/f"] == (b"other", OLD) and undone(s, r) == {"sub": "other"}


@both
def test_a_file_makes_way_for_a_folder_and_is_kept(s, compress):
    backup(s, compress, lambda d: write(d / "sub/f", "backup"))
    write(source(s, "a") / "sub", "a file")
    r = real(s, "a")
    assert result(r) == ("success", None) and files(source(s, "a"))["sub/f"] == (b"backup", OLD)
    assert undone(s, r) == {"sub": (b"a file", OLD)}


@both
def test_a_full_folder_where_the_backup_has_a_file_stays(s, compress):
    def build(d):
        write(d / "thing", "a file")
        write(d / "z", "restored too")

    backup(s, compress, build)
    write(source(s, "a") / "thing/keep", "keep")
    r = real(s, "a")
    assert result(r) == ("warning", "rsync_partial") and r.status == "warning"
    assert r.restore[0].message.params == {"exit_code": 23}
    assert files(source(s, "a")).keys() == {"mine.txt", "thing/keep", "z"}
    assert files(source(s, "a"))["thing/keep"] == (b"keep", OLD)


# --- hostile archives ------------------------------------------------------------------------------------------------
FILE, LINK, HARD, FIFO = tarfile.REGTYPE, tarfile.SYMTYPE, tarfile.LNKTYPE, tarfile.FIFOTYPE
UNSAFE, FAILED = "restore_archive_unsafe", "restore_extract_failed"


@pytest.mark.parametrize("members, listed, extracted", [
    ([("{out}/evil", FILE, "", 0o644)], UNSAFE, UNSAFE),
    ([("../evil", FILE, "", 0o644)], UNSAFE, FAILED),  # -t strips the ../ and exits 0, -x refuses it with exit 2
    ([("l", LINK, "{out}", 0o777), ("l/evil", FILE, "", 0o644)], None, FAILED),
    ([("h", HARD, "{out}/secret", 0o644)], UNSAFE, FAILED),  # without its leading / the target is not there
    ([("{out}/secret", FILE, "", 0o644), ("h", HARD, "{out}/secret", 0o644)], UNSAFE, UNSAFE),
    ([("l", LINK, "{out}", 0o777), ("h", HARD, "l/secret", 0o644)], None, FAILED),
], ids=["absolute", "dotdot", "through-link", "hard-link-absolute", "hard-link-absolute-both", "hard-link-through-link"])
def test_an_archive_that_reaches_out(s, outside, members, listed, extracted):
    backup(s, True, lambda d: write(d / "f", "good"))
    good = dry_run(s, "a")
    pack(s, *[(name.format(out=outside), kind, link.format(out=outside), mode) for name, kind, link, mode in members])
    before, there = files(outside), files(source(s, "a"))
    assert result(dry_run(s, "a"))[1] == listed

    r = real(s, "a", dry=good)  # swapped in after the dry run
    assert result(r) == ("failure", extracted)
    assert files(source(s, "a")) == there and files(outside) == before
    secret = os.stat(outside / "secret")
    assert not any(os.path.samestat(secret, st) for st in s.exec.staged.values())  # no hard link to it was unpacked
    assert s.exec.staged and all(name.split("/")[0] == "a" for name in s.exec.staged)  # nothing next to staging
    assert not list((s.data_dir / "tmp").iterdir()) and r.undo is None


def test_a_fifo_is_skipped_and_setuid_is_dropped(s):
    backup(s, True, lambda d: None)
    pack(s, ("pipe", FIFO, "", 0o644), ("suid", FILE, "", 0o6755), ("dir", tarfile.DIRTYPE, "", 0o2755))
    r = real(s, "a")
    assert result(r) == ("success", None) and r.restore[0].create == 1
    # tar keeps setuid only for root (the add-on); as another user (CI) it is gone already in staging
    assert stat.S_ISFIFO(s.exec.staged["a/pipe"].st_mode)
    assert s.exec.staged["a/suid"].st_mode & 0o7777 == (0o6755 if os.geteuid() == 0 else 0o755)
    src = source(s, "a")
    assert not os.path.lexists(src / "pipe")
    assert [stat.S_IMODE((src / n).stat().st_mode) for n in ("suid", "dir")] == [0o755, 0o755]


@pytest.mark.parametrize("flags", ["-rt", "-a"])
def test_setuid_is_dropped_from_a_mirror(s, flags):
    # behaviour only: with -rt rsync drops setuid by itself, so that case does not test --chmod
    s.cfg.config.targets = [t.model_copy(update={"rsync_flags": flags}) if t.id == TG else t
                            for t in s.cfg.config.targets]

    def build(d):
        write(d / "suid", "x")
        (d / "suid").chmod(0o6755)

    backup(s, False, build)
    assert result(real(s, "a")) == ("success", None)
    assert stat.S_IMODE((source(s, "a") / "suid").stat().st_mode) == 0o755


def test_a_truncated_archive(s):
    backup(s, True, lambda d: (d / "f").write_bytes(os.urandom(300_000)))
    good = dry_run(s, "a")
    archive(s).write_bytes(archive(s).read_bytes()[:150_000])
    there = files(source(s, "a"))
    assert result(dry_run(s, "a")) == ("failure", FAILED)
    r = real(s, "a", dry=good)
    assert result(r) == ("failure", FAILED) and files(source(s, "a")) == there
    assert not list((s.data_dir / "tmp").iterdir())


def test_hard_links_in_an_archive_are_kept(s):
    def build(d):
        write(d / "one", "linked")
        os.link(d / "one", d / "two")

    backup(s, True, build)
    r = real(s, "a")
    src = source(s, "a")
    assert result(r) == ("success", None) and r.restore[0].create == 2
    assert (src / "one").stat().st_ino == (src / "two").stat().st_ino and files(src)["two"] == (b"linked", OLD)
