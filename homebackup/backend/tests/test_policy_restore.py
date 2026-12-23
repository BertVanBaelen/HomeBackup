import pytest

from homebackup.policy import restore_error, restore_tar_error

SRC = "/mnt/hb/tg1/docs"
DEST = "/share/docs"
UNDO = "/config/restore-undo/r1/it1"
ARCHIVE = "/mnt/hb/tg1/docs/it1.tar.zst"
STAGING = "/data/tmp/r1/it1"

PLAIN = ["-r", "-t", "-l", "--safe-links"]
OWNERS = ["-p", "-o", "-g", "--numeric-ids", "--chmod=ug-s"]
FLAG_SETS = [PLAIN, PLAIN + OWNERS, PLAIN + OWNERS + ["-H"], PLAIN + ["--modify-window=2"]]
EXCLUDE = ["--exclude=/it1.tar.zst*"]
OPERANDS = [SRC + "/", DEST + "/"]

LIST = ["tar", "--force-local", "--zstd", "-t", "-v", "--numeric-owner", "-f", ARCHIVE]
EXTRACT = ["tar", "--force-local", "--zstd", "-x", "--numeric-owner", "-f", ARCHIVE, "-C", STAGING]


def compare(flags=PLAIN, ex=()) -> list[str]:
    return ["rsync", *flags, "--dry-run", "--out-format=%i %l %n", "--stats", *ex, *OPERANDS]


def copy(flags=PLAIN, ex=()) -> list[str]:
    return ["rsync", *flags, "--info=progress2", "--outbuf=L", "--stats", "--backup", "--backup-dir=" + UNDO, *ex,
            *OPERANDS]


def check(argv: list[str]):
    return restore_error(argv, SRC, DEST, UNDO)


def _without(argv: list[str], *drop: str) -> list[str]:
    return [a for a in argv if a not in drop]


@pytest.mark.parametrize("make", [compare, copy])
@pytest.mark.parametrize("flags", FLAG_SETS)
@pytest.mark.parametrize("ex", [[], EXCLUDE])
def test_rsync_accepted(make, flags, ex):
    assert check(make(flags, ex)) is None


@pytest.mark.parametrize("make", [compare, copy])
@pytest.mark.parametrize("token", [
    "--delete", "--delete-after", "--del", "--remove-source-files", "--inplace", "-e", "--rsh=x", "--mkpath", "--force",
    "-K", "-L", "-a", "-rt", "-D", "--copy-links", "--files-from=x", "--log-file=x", "--temp-dir=/x", "--rsync-path=x",
    "--modify-window=x", "--exclude=*.db", "--backup-dir=/config",
])
def test_rsync_refused_option(make, token):
    argv = make()
    argv[-2:-2] = [token]
    err = check(argv)
    assert err is not None
    assert err.code == "argv_not_allowed"
    assert err.params == {"program": "rsync", "option": token, "hint": ""}


@pytest.mark.parametrize("make", [compare, copy])
@pytest.mark.parametrize("operands", [
    [SRC + "/", "/share/"],
    [SRC + "/", "/share/docs2/"],
    [SRC + "/", "/share/docs/../x/"],
    [SRC + "/", DEST],
    [SRC + "/", "/data/"],
    ["/mnt/hb/tg1/", DEST + "/"],
    [SRC, DEST + "/"],
    [SRC + "/", SRC + "/", DEST + "/"],
    [DEST + "/", SRC + "/"],
    [],
])
def test_rsync_refused_operands(make, operands):
    err = check(_without(make(), *OPERANDS) + operands)
    assert err is not None
    assert (err.code, err.params) == ("restore_shape", {"reason": "operands"})


@pytest.mark.parametrize("argv, reason", [
    (_without(compare(), "--dry-run"), "mode"),
    (_without(copy(), "--backup", "--backup-dir=" + UNDO), "mode"),
    (copy()[:1] + ["--dry-run"] + copy()[1:], "mode"),
    (_without(copy(), "--backup-dir=" + UNDO), "backup-dir"),
    (_without(copy(), "--backup"), "mode"),
    (compare()[:1] + ["--backup-dir=" + UNDO] + compare()[1:], "backup-dir"),
    (_without(compare(), "--safe-links"), "safe-links"),
    (_without(copy(), "--safe-links"), "safe-links"),
])
def test_rsync_refused_shape(argv, reason):
    err = check(argv)
    assert err is not None
    assert (err.code, err.params) == ("restore_shape", {"reason": reason})


@pytest.mark.parametrize("argv", [[], ["/usr/bin/rsync"] + compare()[1:], ["tar"] + compare()[1:]])
def test_rsync_other_program_is_refused(argv):
    err = check(argv)
    assert err is not None and err.code == "program_not_allowed"


@pytest.mark.parametrize("argv", [LIST, EXTRACT])
def test_tar_accepted(argv):
    assert restore_tar_error(argv, ARCHIVE, STAGING) is None


@pytest.mark.parametrize("argv", [
    *[good + extra for good in (LIST, EXTRACT) for extra in (
        ["-P"], ["--absolute-names"], ["--to-command=x"], ["-I", "x"], ["--checkpoint-action=exec=x"], ["x"],
        ["-f", "/x"], ["-C", "/x"])],
    [*LIST[:-1], "/mnt/hb/tg1/docs/other.tar.zst"],
    [*LIST, "-C", STAGING],
    [*EXTRACT[:-3], "/mnt/hb/tg2/it1.tar.zst", *EXTRACT[-2:]],
    [*EXTRACT[:-1], "/share/docs"],
    EXTRACT[:-2],
    [*LIST[:3], "-x", *LIST[3:]],
    [*EXTRACT[:3], "-t", *EXTRACT[3:]],
    _without(LIST, "--force-local"),
    _without(EXTRACT, "--force-local"),
    _without(EXTRACT, "--numeric-owner"),
    ["bsdtar", *LIST[1:]],
    [],
])
def test_tar_refused(argv):
    err = restore_tar_error(argv, ARCHIVE, STAGING)
    assert err is not None
    assert (err.code, err.params) == ("restore_shape", {"reason": "tar"})
