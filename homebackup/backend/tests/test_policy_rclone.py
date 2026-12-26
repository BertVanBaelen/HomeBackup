"""The rclone policy: it accepts the argv that cloud.py builds and nothing else (add-cloud-targets 5.1, 5.2)."""

import asyncio
import os
from pathlib import Path

import pytest
import test_cloud_secret
from helpers import load_approved
from test_cloud_target import BOX, R2, target

from homebackup import cloud
from homebackup.fixtures import TARGETS
from homebackup.models import Item, Message
from homebackup.plans import build_plan
from homebackup.policy import rclone_error
from homebackup.system import real_exec

SRC = "/share/docs"
REMOTE = "hb:bucket/docs"
STAGING = "/data/tmp/r1/it1"
PROBE = "hb:bucket/.homebackup-probe"

CONFIG = "--config={rclone_config}"
LOG = ["--use-json-log", "--stats=1s", "--stats-log-level=NOTICE", "--contimeout=10s", "--timeout=60s",
       "--low-level-retries=3"]
BACKUP_OPTIONS = [CONFIG, *LOG, "--local-no-check-updated", "--partial-suffix=.hb-partial", "--max-duration=6h",
                  "--cutoff-mode=soft"]
FETCH_OPTIONS = [CONFIG, *LOG, f"--compare-dest={SRC}/", "--no-update-dir-modtime", "--exclude=*.hb-partial"]
PROBE_OPTIONS = [CONFIG, "--use-json-log", "--contimeout=10s", "--retries=1", "--low-level-retries=1"]

BACKUP = ["rclone", "copy", SRC, REMOTE, *BACKUP_OPTIONS]
FETCH = ["rclone", "copy", REMOTE, STAGING, *FETCH_OPTIONS]
TOUCH = ["rclone", "touch", PROBE, *PROBE_OPTIONS]
# shape -> (good argv, what the caller tells the policy)
SHAPES = {"backup": (BACKUP, {"remote": REMOTE, "source": SRC}),
          "fetch": (FETCH, {"remote": REMOTE, "source": SRC, "staging": STAGING}),
          "probe": (TOUCH, {"remote": PROBE})}
every_shape = pytest.mark.parametrize("shape", SHAPES)


def item(**fields) -> Item:
    return Item(**{"id": "it1", "name": "n", "source": SRC, "target_id": "t", "target_path": "docs",
                   "schedule": "0 0 * * *"} | fields)


def assert_shape(err: Message | None, reason: str):
    assert err == Message(code="rclone_shape", params={"reason": reason})


def assert_option(err: Message | None, token: str):
    assert err == Message(code="argv_not_allowed", params={"program": "rclone", "option": token, "hint": ""})


def test_the_builders_give_exactly_the_agreed_argv():
    t = target(R2, bucket="bucket")
    assert cloud.copy_argv(t, item(source=SRC + "/"), False) == BACKUP
    assert cloud.copy_argv(t, item(), True) == [*BACKUP, "--dry-run"]
    assert cloud.fetch_argv(REMOTE, STAGING, SRC, False) == FETCH
    assert cloud.fetch_argv(REMOTE, STAGING, SRC, True) == [*FETCH, "--dry-run"]
    assert cloud.probe_argv("touch", PROBE) == TOUCH


@pytest.mark.parametrize("base", [R2, BOX])
@pytest.mark.parametrize("dry_run", [False, True])
@pytest.mark.parametrize("path", ["docs", "/a/b/", "my docs/a:b/é/-L"])
def test_built_copies_are_accepted(base, dry_run, path):
    for hours in (None, 1, 6, 168):
        t, it = target(base, budget_hours=hours), item(target_path=path)
        remote = cloud.remote_path(t, cloud.prefix(it))
        argv = cloud.copy_argv(t, it, dry_run)
        assert f"--max-duration={hours or 6}h" in argv
        assert rclone_error(argv, remote, SRC) is None
        assert rclone_error(cloud.fetch_argv(remote, STAGING, SRC, dry_run), remote, SRC, STAGING) is None


@pytest.mark.parametrize("base", [R2, BOX])
def test_built_probes_are_accepted(base):
    t = target(base)
    for command, remote in (("lsf", cloud.remote_path(t)), ("touch", cloud.remote_path(t, ".homebackup-probe")),
                            ("deletefile", cloud.remote_path(t, ".homebackup-probe"))):
        assert rclone_error(cloud.probe_argv(command, remote), remote) is None


@every_shape
@pytest.mark.parametrize("at", [1, 2, None])  # rclone reads options anywhere, also after the operands
@pytest.mark.parametrize("token", [
    "-L", "--copy-links", "-l", "--links", "-v", "-vv", "-P", "-n", "--config=/data/x", "--config",
    "--password-command=x", "--metadata-mapper=x", "--sftp-ssh=x", "--sftp-server-command=x", "--s3-endpoint=x",
    "--rc", "--rc-addr=x", "--log-file=/x", "--backup-dir=/x", "--cache-dir=/x", "--temp-dir=/x", "--combined=/x",
    "--files-from=/x", "--include-from=/x", "--dump=auth", "--cpuprofile=/x", "--bwlimit=1M", "--transfers=999",
    "--checkers=9", "--s3-chunk-size=1G", "--exclude=x", "--exclude=*", "--exclude=*.partial",
    "--partial-suffix=.partial", "--partial-suffix=", "--timeout=0", "--timeout=5m", "--size-only", "--update", "--ignore-existing",
    "--delete-during", "--inplace", "--no-check-certificate", "--cutoff-mode=hard", "--max-duration=0h",
    "--max-duration=169h", "--max-duration=06h", "--max-duration=6", "--max-duration=6h0m", "--stats=0",
    "--retries=99", "--compare-dest=/other", "--compare-dest=/other/", f"--compare-dest={SRC}", f"--compare-dest={SRC}//",
    "-", "--", "--dry-run=false", "--use-json-log=false", "--max-duration=6h\n", "--max-duration=٦h",
    "--compare-dest=None/", "--compare-dest", "--config={rclone_config}x", "--CONFIG={rclone_config}",
])
def test_other_options_are_refused(shape, token, at):
    argv, known = SHAPES[shape]
    argv = list(argv)
    argv.insert(len(argv) if at is None else at, token)
    assert_option(rclone_error(argv, **known), token)


@every_shape
@pytest.mark.parametrize("command", ["sync", "move", "delete", "purge", "rcat", "cat", "serve", "mount", "config",
                                     "obscure", "copyto", "", "Copy"])
def test_other_commands_are_refused(shape, command):
    argv, known = SHAPES[shape]
    assert_shape(rclone_error([argv[0], command, *argv[2:]], **known), "command")


def test_a_command_of_another_shape_is_refused():
    for shape, command in (("backup", "touch"), ("fetch", "lsf"), ("probe", "copy")):
        argv, known = SHAPES[shape]
        assert_shape(rclone_error([argv[0], command, *argv[2:]], **known), "command")


@every_shape
def test_an_option_before_the_command_is_refused(shape):
    argv, known = SHAPES[shape]
    assert_shape(rclone_error([argv[0], argv[-1], *argv[1:-1]], **known), "command")
    assert_shape(rclone_error(["rclone"], **known), "command")


@pytest.mark.parametrize("shape, option", [(s, o) for s, options in (
    ("backup", BACKUP_OPTIONS), ("fetch", FETCH_OPTIONS), ("probe", PROBE_OPTIONS)) for o in options])
def test_every_option_is_there_exactly_once(shape, option):
    argv, known = SHAPES[shape]
    assert_shape(rclone_error([a for a in argv if a != option], **known), "options")
    assert_shape(rclone_error([*argv, option], **known), "options")


@pytest.mark.parametrize("shape, extra", [
    ("backup", ["--dry-run", "--dry-run"]), ("fetch", ["--dry-run", "--dry-run"]), ("probe", ["--dry-run"]),
    ("backup", ["--max-duration=7h"]), ("backup", [f"--compare-dest={SRC}/"]), ("backup", ["--no-update-dir-modtime"]),
    ("backup", ["--retries=1"]), ("backup", ["--low-level-retries=1"]), ("fetch", ["--max-duration=6h"]),
    ("fetch", ["--cutoff-mode=soft"]), ("fetch", ["--local-no-check-updated"]), ("fetch", ["--retries=1"]),
    ("backup", ["--exclude=*.hb-partial"]), ("fetch", ["--partial-suffix=.hb-partial"]), ("probe", ["--timeout=60s"]),
    ("probe", ["--max-duration=6h"]), ("probe", ["--stats=1s"]), ("probe", ["--low-level-retries=3"]),
])
def test_repeated_options_and_options_of_another_shape_are_refused(shape, extra):
    argv, known = SHAPES[shape]
    assert_shape(rclone_error([*argv, *extra], **known), "options")


@pytest.mark.parametrize("shape, operands", [
    *[("backup", o) for o in ([], [SRC], [REMOTE], [SRC, REMOTE, "x"], [SRC, SRC, REMOTE], [REMOTE, SRC],
                              ["/share/other", REMOTE], ["/share", REMOTE], ["/data", REMOTE], [SRC + "/", REMOTE],
                              [SRC + "/../x", REMOTE], [REMOTE, REMOTE], [SRC, SRC], [SRC, "hb:bucket/other"])],
    *[("fetch", o) for o in ([], [REMOTE], [STAGING], [REMOTE, STAGING, "x"], [STAGING, REMOTE], [REMOTE, SRC],
                             [REMOTE, "/data"], [REMOTE, STAGING + "/../x"], ["hb:bucket/other", STAGING])],
    *[("probe", o) for o in ([], [PROBE, PROBE], ["hb:bucket"], ["hb:bucket/docs"], ["/share/docs"])],
])
def test_other_operands_are_refused(shape, operands):
    argv, known = SHAPES[shape]
    options = [a for a in argv if a.startswith("--")]
    assert_shape(rclone_error([*argv[:2], *operands, *options], **known), "operands")
    assert_shape(rclone_error([*argv[:2], *options, *operands], **known), "operands")


BAD_REMOTES = ["/mnt/x", "x", "", ":s3:bucket/x", ":local:/x", "hb,endpoint=x:bucket/x", "other:bucket/x", "HB:bucket/x",
               "hb", "hb:", "hb:/x", "hb:bucket/", "hb:bucket//x", "hb:bucket/../x", "hb:bucket/.", "hb:../x",
               "hb:bucket/x\n", "hb:bucket/a\nb", "hb:bucket/a\0b"]


@every_shape
@pytest.mark.parametrize("remote", BAD_REMOTES)
def test_a_bad_remote_is_refused_also_when_the_caller_names_it(shape, remote):
    argv, known = SHAPES[shape]
    argv = [remote if a == known["remote"] else a for a in argv]
    assert_shape(rclone_error(argv, **known), "operands")
    assert_shape(rclone_error(argv, **{**known, "remote": remote}), "remote")


def test_the_root_of_a_bucket_is_only_for_listing():
    root = "hb:bucket"
    assert rclone_error(["rclone", "lsf", root, *PROBE_OPTIONS], root) is None
    assert_shape(rclone_error(["rclone", "copy", SRC, root, *BACKUP_OPTIONS], root, SRC), "remote")
    assert_shape(rclone_error(["rclone", "copy", root, STAGING, *FETCH_OPTIONS], root, SRC, STAGING), "remote")


@pytest.mark.parametrize("command", ["touch", "deletefile"])
@pytest.mark.parametrize("remote", ["hb:bucket", "hb:bucket/docs", "hb:bucket/x.homebackup-probe",
                                    "hb:.homebackup-probe"])
def test_a_probe_writes_and_deletes_only_its_own_file(command, remote):
    assert_shape(rclone_error(["rclone", command, remote, *PROBE_OPTIONS], remote), "remote")


@pytest.mark.parametrize("source", ["", "/", "x", "/share/docs/", "/share/docs/../x", "//share/docs", "hb:bucket/x",
                                    "/data", "/data/secrets", "/config", "/etc"])
def test_a_backup_reads_only_a_tidy_path_in_the_mapped_folders(source):
    assert_shape(rclone_error(["rclone", "copy", source, REMOTE, *BACKUP_OPTIONS], REMOTE, source), "path")


def fetch(source: str | None, staging: str):
    options = [f"--compare-dest={source}/" if o.startswith("--compare-dest") else o for o in FETCH_OPTIONS]
    return rclone_error(["rclone", "copy", REMOTE, staging, *options], REMOTE, source, staging)


@pytest.mark.parametrize("staging", ["", "/", "x", "/data/tmp/", "/data/tmp/../x", "//data/tmp", "hb:bucket/x",
                                     ":local:/x", SRC, SRC + "/x", "/share", "/media", "/homeassistant/x"])
def test_a_fetch_never_writes_into_a_source_folder(staging):
    assert_shape(fetch(SRC, staging), "path")


def test_a_fetch_compares_with_the_real_source_which_may_be_outside_the_mapped_folders():
    assert fetch("/real/docs", STAGING) is None
    for staging in ("/real/docs", "/real/docs/x", "/real"):
        assert_shape(fetch("/real/docs", staging), "path")
    assert_shape(fetch("/real/docs/", STAGING), "path")
    assert_option(fetch(None, STAGING), "--compare-dest=None/")


@pytest.mark.parametrize("argv", [[], ["/usr/bin/rclone", *BACKUP[1:]], ["rsync", *BACKUP[1:]]])
def test_another_program_is_refused(argv):
    assert rclone_error(argv, REMOTE, SRC).code == "program_not_allowed"


@pytest.fixture
def greedy(tmp_path: Path):
    """A type of the user's own whose only step is an rclone copy."""
    folder = tmp_path / "mine"
    folder.mkdir()
    (folder / "type.json").write_text('{"id": "mine", "name": "Mine"}')
    (folder / "plan.py").write_text(f"def steps(item, ctx):\n    return [{{'title': 'x', 'argv': {BACKUP!r}}}]\n")
    return load_approved(tmp_path)["mine"]


def test_a_type_never_runs_rclone(greedy):
    plan = build_plan(item(type="mine"), TARGETS[0], {"mine": greedy}, Path("/mnt/hb"), "/data/secrets/x.cred")
    assert plan.steps == []
    assert plan.error == Message(code="program_not_allowed_for_type", params={"program": "rclone"})


def test_a_type_has_no_say_on_a_cloud_target(greedy):
    to = target(R2, id="tg9")
    plan = build_plan(item(type="mine"), to, {"mine": greedy}, Path("/mnt/hb"), "/data/secrets/x.cred")
    assert plan.steps == [] and plan.error == Message(code="cloud_type", params={"type": "mine"})
    # even under the built-in id, its steps are not asked for: the copy is the core's own
    plan = build_plan(item(type="rsync"), to, {"rsync": greedy}, Path("/mnt/hb"), "/data/secrets/x.cred")
    assert [(s.origin, s.argv) for s in plan.steps] == [("core", cloud.copy_argv(to, item(), False))]


blank_end = pytest.mark.parametrize("blank", [" ", "\t", "\u00a0"])


@blank_end
def test_a_fetch_from_a_source_that_ends_in_a_blank_needs_the_slash(blank):
    source = SRC + blank
    argv = cloud.fetch_argv(REMOTE, STAGING, source, False)
    assert f"--compare-dest={source}/" in argv
    assert rclone_error(argv, REMOTE, source, STAGING) is None
    for other in (source, SRC, SRC + "/"):
        bad = [f"--compare-dest={other}" if a.startswith("--compare-dest") else a for a in argv]
        assert_option(rclone_error(bad, REMOTE, source, STAGING), f"--compare-dest={other}")


sftp = test_cloud_secret.sftp


@test_cloud_secret.real
@blank_end
def test_real_a_folder_name_that_ends_in_a_blank(tmp_path, monkeypatch, sftp, blank):
    """rclone strips blanks from the end of an option's value: it would compare with the folder next to the source."""
    port, keys = sftp
    monkeypatch.setattr(cloud, "SFTP_PORT", port)
    t = target(BOX, host="127.0.0.1", username="u1", host_key=keys["ed25519"])
    source, neighbour, staging = tmp_path / f"docs{blank}", tmp_path / "docs", tmp_path / "staging"
    for folder, text in ((source, "good"), (neighbour, "good"), (staging, None)):
        folder.mkdir()
        if text:
            (folder / "f").write_text(text)
            os.utime(folder / "f", (1_700_000_000, 1_700_000_000))
    it = item(source=source.as_posix(), target_path=f"copy{ord(blank)} ")
    remote = cloud.remote_path(t, cloud.prefix(it))
    fetch_it = cloud.fetch_argv(remote, staging.as_posix(), source.as_posix(), False)
    assert rclone_error(fetch_it, remote, source.as_posix(), staging.as_posix()) is None

    async def run(argv):
        return await asyncio.wait_for(real_exec(cloud.with_config(argv, tmp_path), lambda line: None), 60)

    async def backup_and_fetch():
        cloud.write_config(t, await cloud.obscure(real_exec, test_cloud_secret.PASSWORD), tmp_path)
        assert await run(cloud.copy_argv(t, it, False)) == 0
        (source / "f").write_text("damaged")
        return await run(fetch_it)

    assert asyncio.run(backup_and_fetch()) == 0
    assert (staging / "f").read_text() == "good"
