import pytest

from homebackup.policy import tar_error

SRC = "/homeassistant"
MOUNT = "/mnt/hb/tg1"
PARTIAL = "/mnt/hb/tg1/docs/i1.tar.zst.partial-0a1b2c3d"
WRITE = ["tar", "--force-local", "-c", "--zstd", "--totals", "-f", "-", "-C", SRC, "."]
READ = ["tar", "--force-local", "--zstd", "-t", "-f", PARTIAL]


def write_with(*extra: str) -> list[str]:
    return WRITE[:-1] + list(extra) + ["."]


@pytest.mark.parametrize("argv", [
    WRITE,
    READ,
    write_with("--exclude=*.log"),
    write_with("--numeric-owner"),
    write_with("--one-file-system"),
])
def test_accepted(argv):
    assert tar_error(argv, SRC, MOUNT) is None


@pytest.mark.parametrize("extra, option", [
    (["-cf"], "-cf"),
    (["--checkpoint-ac=exec=x"], "--checkpoint-ac=exec=x"),
    (["--checkpoint-action=exec=x"], "--checkpoint-action=exec=x"),
    (["--checkpoint=1", "--checkpoint-action=exec=x"], "--checkpoint=1"),
    (["-T", "list"], "-T"),
    (["-X", "list"], "-X"),
    (["-g", "snap"], "-g"),
    (["-I", "sh"], "-I"),
    (["-F", "sh"], "-F"),
    (["-P"], "-P"),
    (["-h"], "-h"),
    (["--transform=s/a/b/"], "--transform=s/a/b/"),
    (["--to-command=x"], "--to-command=x"),
    (["--rsh-command=x"], "--rsh-command=x"),
    (["--remove-files"], "--remove-files"),
    (["--one-top-level"], "--one-top-level"),
    (["--index-file=x"], "--index-file=x"),
    (["--use-compress-program=x"], "--use-compress-program=x"),
    (["--exclude", "*.log"], "--exclude"),
    (["--exclude="], "--exclude="),
    (["--file=-"], "--file=-"),
])
def test_refused_option(extra, option):
    err = tar_error(write_with(*extra), SRC, MOUNT)
    assert err is not None
    assert err.code == "argv_not_allowed"
    assert err.params == {"program": "tar", "option": option, "hint": ""}


def _without(argv: list[str], *drop: str) -> list[str]:
    return [a for a in argv if a not in drop]


@pytest.mark.parametrize("argv, reason", [
    (_without(WRITE, "--force-local"), "force-local"),
    (_without(READ, "--force-local"), "force-local"),
    (_without(WRITE, "--zstd"), "zstd"),
    (_without(READ, "--zstd"), "zstd"),
    (WRITE[:2] + ["-t"] + WRITE[2:], "mode"),
    (_without(WRITE, "-c"), "mode"),
    (WRITE[:-1] + ["-f", "-", "."], "file"),
    (_without(WRITE, "-f", "-"), "file"),
    (READ[:-2], "file"),
    (READ + ["-f", PARTIAL], "file"),
    (["tar", "--force-local", "-c", "--zstd", "-f", "/mnt/hb/tg1/x", "-C", SRC, "."], "file"),
    (READ[:-1] + ["/etc/passwd"], "file"),
    (READ[:-1] + ["/mnt/hb/tg1/../tg2/x"], "file"),
    (READ[:-1] + [MOUNT], "file"),
    (READ[:-1] + ["docs/x.tar.zst"], "file"),
    (WRITE[:7] + ["-C", "/etc", "."], "directory"),
    (WRITE[:7] + ["-C", "/homeassistant/../etc", "."], "directory"),
    (WRITE[:7] + ["-C", "/homeassistant/sub", "."], "directory"),
    (WRITE[:7] + ["."], "directory"),
    (READ + ["-C", SRC], "directory"),
    (WRITE[:-1] + ["/etc"], "operands"),
    (WRITE[:-1] + [".", ".."], "operands"),
    (WRITE[:-1], "operands"),
    (WRITE[:7] + [".", "-C", SRC], "operands"),
    (READ + ["etc"], "operands"),
    (READ + ["--totals"], "mode"),
    (READ + ["--exclude=*.log"], "mode"),
    (READ + ["--one-file-system"], "mode"),
    (READ + ["--numeric-owner"], "mode"),
])
def test_refused_shape(argv, reason):
    err = tar_error(argv, SRC, MOUNT)
    assert err is not None
    assert err.code == "tar_shape"
    assert err.params == {"reason": reason}


def test_read_back_name_with_colon_is_refused():
    err = tar_error(READ[:-1] + ["/mnt/hb/tg1/host:x"], SRC, MOUNT)
    assert err is not None
    assert (err.code, err.params) == ("tar_shape", {"reason": "file"})


def test_value_option_without_value_is_refused():
    assert tar_error(WRITE + ["-C"], SRC, MOUNT) is not None
    assert tar_error(READ + ["-f"], SRC, MOUNT) is not None


@pytest.mark.parametrize("program", ["bsdtar", "/bin/tar", "rsync"])
def test_other_program_is_refused(program):
    assert tar_error([program] + WRITE[1:], SRC, MOUNT) is not None
