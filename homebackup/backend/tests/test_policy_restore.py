from types import SimpleNamespace

import pytest

from homebackup import policy
from homebackup.policy import restore_error, restore_tar_error

SRC = "/mnt/hb/tg1/docs"
DEST = "/share/docs"
UNDO = "/config/restore-undo/r1/it1"
ARCHIVE = "/mnt/hb/tg1/docs/it1.tar.zst"
STAGING = "/data/tmp/r1/it1"

PLAIN = ["-r", "-t", "-l", "--safe-links"]
OWNERS = ["-p", "-o", "-g", "--numeric-ids", "--chmod=ug-s"]
FLAG_SETS = [PLAIN, PLAIN + OWNERS, PLAIN + OWNERS + ["-H"], PLAIN + ["--modify-window=2"], PLAIN + ["--modify-window=9999"],
             PLAIN + ["--modify-window=-1"]]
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
    "--modify-window=x", "--modify-window=12345", "--modify-window=-2", "--modify-window=-11",
    "--exclude=*.db", "--backup-dir=/config",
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


@pytest.mark.parametrize("make", [compare, copy])
@pytest.mark.parametrize("flag", PLAIN)
def test_rsync_required_flag_is_missing(make, flag):
    err = check(make(_without(PLAIN, flag)))
    assert err is not None
    assert (err.code, err.params) == ("restore_shape", {"reason": "flags"})


@pytest.mark.parametrize("make", [compare, copy])
@pytest.mark.parametrize("flags", [
    *[_without(OWNERS, flag) for flag in OWNERS],  # all but one: without --chmod=ug-s a setuid bit would come back
    *[[flag] for flag in OWNERS],
])
def test_rsync_owner_flags_are_all_or_none(make, flags):
    err = check(make(PLAIN + flags))
    assert err is not None
    assert (err.code, err.params) == ("restore_shape", {"reason": "owners"})


@pytest.fixture(params=["posix", "nt"])
def system(request, monkeypatch) -> str:
    """The path rule as on Linux and as on the Windows demo, whichever of the two runs the test."""
    monkeypatch.setattr(policy, "os", SimpleNamespace(name=request.param))
    return request.param


def with_path(name: str, value: str):
    """The verdict on argv that would be accepted if `value` were a good path for `name`."""
    if name in ("archive", "staging"):
        paths = {"archive": ARCHIVE, "staging": STAGING, name: value}
        argv = [*EXTRACT[:6], paths["archive"], "-C", paths["staging"]]
        return restore_tar_error(argv, **paths)
    paths = {"source": SRC, "dest": DEST, "undo": UNDO, name: value}
    argv = [*_without(copy(), "--backup-dir=" + UNDO, *OPERANDS), "--backup-dir=" + paths["undo"],
            paths["source"] + "/", paths["dest"] + "/"]
    return restore_error(argv, **paths)


PATH_NAMES = ["source", "dest", "undo", "archive", "staging"]


def _refused_for_path(err) -> bool:
    return err is not None and (err.code, err.params) == ("restore_shape", {"reason": "path"})


@pytest.mark.parametrize("name", PATH_NAMES)
@pytest.mark.parametrize("value", [
    "", "/", "//share/docs", "x", "share/docs", "host:/x", "h::m", "C:", "C:/", "C:x", "/share/docs/../../data",
    "/share/docs/", "/share/./docs", "/share//docs",
])
def test_bad_path_is_refused(system, name, value):
    assert _refused_for_path(with_path(name, value))


@pytest.mark.parametrize("name", PATH_NAMES)
@pytest.mark.parametrize("value", ["C:/x/y", "h:/x"])
def test_drive_letter_is_a_path_on_windows_only(system, name, value):
    err = with_path(name, value)
    assert err is None if system == "nt" else _refused_for_path(err)  # on Linux rsync reads it as host:path


@pytest.mark.parametrize("name", PATH_NAMES)
def test_good_path_is_accepted(system, name):
    assert with_path(name, "/share/a b/c:d") is None
