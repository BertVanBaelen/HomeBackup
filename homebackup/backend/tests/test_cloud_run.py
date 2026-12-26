"""The plan and the run of a cloud backup, with fake programs (add-cloud-targets 4.2, 6.1 to 6.3)."""

import asyncio
import json
import os
from pathlib import Path

import pytest
from test_cloud_secret import OBSCURED, SECRET, save
from test_cloud_target import BOX, R2
from test_cloud_target import item as new_item

from homebackup import cloud
from homebackup.models import Hooks, Message
from homebackup.store import Store

ITEM = "docs"
LOG = ["--use-json-log", "--stats=1s", "--stats-log-level=NOTICE", "--contimeout=10s", "--timeout=60s",
       "--low-level-retries=3"]
both = pytest.mark.parametrize("base", [R2, BOX], ids=["r2", "box"])


def add(store, base=R2, password=SECRET, target=None, **fields):
    """A cloud target with its secret, and one item on it -> (target, item)."""
    t = save(store, base, password=password, **(target or {}))
    return t, store.save_item(new_item(t.id, name=ITEM, **fields))


def run(store, it, trigger="manual"):
    return asyncio.run(store.runner.execute(it.id, trigger))


def copies(store) -> list[list[str]]:
    return [c for c in store.exec.calls if c[:2] == ["rclone", "copy"]]


def log(store, r) -> list[tuple[str, str]]:
    return [(line.level, line.msg) for line in store.history.read_log(r.id)]


def prints(store, code: int, *entries: dict | str):
    """rclone prints these lines and ends with `code`."""
    real = store.exec

    async def fake(argv, on_line, **kw):
        if argv[:2] != ["rclone", "copy"]:
            return await real(argv, on_line, **kw)
        real.calls.append(argv)
        for e in entries:
            on_line(e if isinstance(e, str) else json.dumps(e))
        return code

    fake.calls = real.calls
    store.exec = fake


def stats(**fields) -> dict:
    return {"level": "notice", "msg": "\nTransferred: 1 B / 1 B", "source": "accounting/stats.go:549",
            "stats": {"bytes": 0, "totalBytes": 0, "transfers": 0, "listed": 3, "speed": 0, "eta": None} | fields}


# --- the plan ---------------------------------------------------------------------------------
@pytest.mark.parametrize("base,remote,place", [
    (R2, "hb:my-bucket-1/docs/x", f"{R2['account_id']}.r2.cloudflarestorage.com/my-bucket-1"),
    (BOX, "hb:homebackup/docs/x", "u123456.your-storagebox.de/homebackup"),
], ids=["r2", "box"])
@pytest.mark.parametrize("dry_run", [False, True])
def test_the_plan_is_one_core_copy(store, base, remote, place, dry_run):
    _, it = add(store, base, target_path="./docs//x/", source="/share/documents/")
    plan = store.plan_for(it, dry_run)
    assert plan.error is None
    (step,) = plan.steps
    assert (step.n, step.origin, step.role, step.skipped, step.capture, step.guard) == (1, "core", None, False, None, None)
    assert step.title == Message(code="step_cloud_copy")
    assert step.why == Message(code="why_cloud_copy", params={"place": place})
    assert step.argv == ["rclone", "copy", "/share/documents", remote, "--config={rclone_config}", *LOG,
                         "--local-no-check-updated", "--partial-suffix=.hb-partial", "--max-duration=6h", "--cutoff-mode=soft",
                         *(["--dry-run"] if dry_run else [])]


def test_the_policy_judges_the_plan_by_the_target_and_the_item(store, monkeypatch):
    _, it = add(store)
    real = cloud.copy_argv
    for i, other in ((2, "/share"), (3, "hb:my-bucket-1/other"), (3, "/share/documents")):
        def wrong(*args, i=i, other=other):
            argv = real(*args)
            return [*argv[:i], other, *argv[i + 1:]]
        monkeypatch.setattr("homebackup.plans.copy_argv", wrong)
        plan = store.plan_for(it)
        assert plan.steps == [] and plan.error == Message(code="rclone_shape", params={"reason": "operands"})
        assert run(store, it).status == "failure" and copies(store) == []


def test_a_source_link_out_of_its_root_is_refused(store, tmp_path, monkeypatch):
    real = Path.resolve
    monkeypatch.setattr(Path, "resolve", lambda self, strict=False: tmp_path / "data" if self.name == "evil"
                        else real(self, strict))
    _, it = add(store, source="/share/evil")
    r = run(store, it)
    assert r.status == "failure"
    assert r.message == Message(code="source_resolves_outside_roots", params={"source": "/share/evil"})
    assert copies(store) == []


@pytest.mark.skipif(os.name == "nt", reason="symlinks need privileges on Windows")
def test_a_real_source_link_out_of_its_root_is_refused(store, tmp_path):
    (tmp_path / "secrets-like").mkdir()
    (store.sources["/share"] / "evil").symlink_to(tmp_path / "secrets-like")
    _, it = add(store, source="/share/evil")
    assert run(store, it).message.code == "source_resolves_outside_roots" and copies(store) == []


def test_a_source_that_is_a_file_is_refused(store):
    _, it = add(store, source="/share/documents/taxes-2025.pdf")  # rclone would upload it as <prefix>/taxes-2025.pdf
    want = Message(code="cloud_source_file", params={"source": it.source})
    assert store.plan_for(it).error == want
    assert want in [c.message for c in store.check_item(it).checks if c.level == "error"]
    assert run(store, it).message == want and copies(store) == []


def test_a_file_as_source_is_still_fine_on_a_share(store):
    it = store.items["it5"].model_copy(update={"source": "/share/documents/taxes-2025.pdf"})
    assert store.plan_for(it).error is None


@pytest.mark.parametrize("path", ["/", ".", "//"])
def test_an_item_without_a_folder_never_runs(store, path):
    _, it = add(store)
    i = store.cfg.config.items.index(it)
    store.cfg.config.items[i] = it.model_copy(update={"target_path": path})  # edited by hand
    assert run(store, it).message.code == "cloud_path" and copies(store) == []


# --- the run ----------------------------------------------------------------------------------
@both
def test_a_run_copies_once_and_succeeds(store, base):
    _, it = add(store, base)
    before = len(store.exec.calls)
    r = run(store, it)
    assert (r.status, r.message, r.exit_code) == ("success", None, 0)
    (argv,) = store.exec.calls[before:]
    folder = store.data_dir.as_posix() + f"/tmp/{r.id}"
    want = store.plan_for(it).steps[0].argv
    assert argv == [f"--config={folder}/rclone.conf" if a == "--config={rclone_config}" else a for a in want]
    assert r.steps[0].exit_code == 0 and r.steps[0].argv == want
    assert (r.files, r.bytes, r.deleted, r.stored_bytes) == (1204, store.exec.rsync_bytes, 0, None)
    view = next(v for v in store.item_views() if v.id == it.id)
    assert view.stored is None and view.last_success == r.started
    assert store.history.get(r.id) == r


def test_a_dry_run_says_so(store):
    _, it = add(store)
    r = run(store, it, "dry_run")
    assert r.status == "success" and r.files == 1204 and copies(store)[0][-1] == "--dry-run"


@pytest.mark.parametrize("code,status,message", [
    (0, "success", None),
    (10, "warning", Message(code="cloud_budget", params={"hours": 6})),
    *[(c, "failure", Message(code="rclone_failed", params={"exit_code": c})) for c in (1, 2, 3, 4, 5, 6, 7, 8, 9, 143)],
])
def test_the_copy_decides_the_result(store, code, status, message):
    _, it = add(store)
    store.exec.exit_codes["rclone"] = code
    r = run(store, it)
    assert (r.status, r.message, r.exit_code) == (status, message, code)
    assert len(copies(store)) == 1 and r.steps[0].exit_code == code


def test_the_budget_message_names_the_targets_own_hours(store):
    _, it = add(store, target={"budget_hours": 12})
    store.exec.exit_codes["rclone"] = 10
    assert run(store, it).message.params == {"hours": 12}


def error(name: str, msg: str) -> dict:
    return {"level": "error", "object": name, "msg": msg}


# as printed by a run that --max-duration ends
STOPPED = [error("S3 bucket b path p", "max transfer duration reached as set by --max-duration"),
           {"level": "error", "msg": "Cancelling sync due to fatal error: max transfer duration reached as set by --max-duration"},
           {"level": "error", "msg": "Fatal error received - not attempting retries"},
           {"level": "notice", "msg": "Failed to copy with 72 errors: last error was: max transfer duration reached as set by "
            "--max-duration"}]
# errors that the stop itself causes: folders whose files were not sent yet, and a listing that it cut off
CUT_OFF = [error("d2/sub", "Failed to update directory timestamp or metadata: SetModTime failed: file does not exist"),
           error("d3", "error reading source directory: context deadline exceeded"),
           error("d4", "error reading destination directory: context deadline exceeded")]
READ_ONLY = {"level": "error", "object": "a", "msg": 'Failed to copy: Put mkParentDir failed: mkdir "/x" failed: sftp: '
             '"Read only file system" (SSH_FX_FAILURE)'}
DENIED = {"level": "error", "object": "a", "msg": "Failed to copy: operation error S3: PutObject, https response error "
          "StatusCode: 403, api error AccessDenied: Access Denied"}
ATTEMPT = {"level": "error", "msg": "Attempt 1/3 failed with 9 errors and: sftp: \"Read only file system\" (SSH_FX_FAILURE)"}


@pytest.mark.parametrize("entries,status,code,params", [
    ([*STOPPED, stats(errors=1, transfers=7)], "warning", "cloud_budget", {"hours": 6}),
    ([*STOPPED, stats(errors=1)], "warning", "cloud_budget", {"hours": 6}),  # all its time went to comparing
    ([*CUT_OFF, *STOPPED, stats(errors=72, transfers=7)], "warning", "cloud_budget", {"hours": 6}),
    ([*CUT_OFF, *STOPPED, stats(errors=5)], "warning", "cloud_budget", {"hours": 6}),
    *[([*CUT_OFF, error("a", msg), *STOPPED, stats(errors=5, transfers=7)], "warning", "rclone_partial", {"exit_code": 10})
      for msg in (
        'failed to open directory "a": open /share/documents/a: permission denied',
        'failed to get info about directory entry "/share/documents/a/f": lstat /share/documents/a/f: permission denied',
        "error reading source directory: input/output error",
        "error reading destination directory: input/output error",
        'partial file rename failed: Move Rename failed: sftp: "can\'t move object" (SSH_FX_FAILURE)',
        "corrupted on transfer: sizes differ src(Local file system at x) 9 vs dst(sftp://x) 5",
      )],
    ([error("", 'failed to open directory "": open /share/documents: permission denied'), *STOPPED, stats(errors=2)],
     "failure", "rclone_failed", {"exit_code": 10}),
    ([READ_ONLY, *STOPPED, stats(errors=1159)], "failure", "rclone_failed", {"exit_code": 10}),
    ([DENIED, *STOPPED, stats(errors=2)], "failure", "cloud_credentials", {}),
    ([READ_ONLY, *STOPPED, stats(errors=2, transfers=7)], "warning", "rclone_partial", {"exit_code": 10}),
    # an earlier attempt
    ([READ_ONLY, ATTEMPT, *STOPPED, stats(errors=1)], "failure", "rclone_failed", {"exit_code": 10}),
    ([READ_ONLY, ATTEMPT, *STOPPED, stats(errors=1, transfers=7)], "warning", "rclone_partial", {"exit_code": 10}),
])
def test_the_time_budget_does_not_hide_failed_uploads(store, entries, status, code, params):
    _, it = add(store)
    prints(store, 10, *entries)
    r = run(store, it)
    assert (r.status, r.message, r.exit_code) == (status, Message(code=code, params=params), 10)
    good = store.history.newest(it.id, good=True)
    assert (good.id if good else None) == (r.id if status == "warning" else None)


@pytest.mark.parametrize("exit_code", [6, 8])
@pytest.mark.parametrize("entries,status,code", [
    ([READ_ONLY, stats(errors=1, transfers=7)], "warning", "rclone_partial"),
    ([READ_ONLY, stats(errors=1)], "failure", "rclone_failed"),
    ([DENIED, stats(errors=1)], "failure", "cloud_credentials"),
])
def test_a_partial_exit_needs_a_file_that_was_uploaded(store, exit_code, entries, status, code):
    _, it = add(store)
    prints(store, exit_code, *entries)
    r = run(store, it)
    params = {} if code == "cloud_credentials" else {"exit_code": exit_code}
    assert (r.status, r.message) == (status, Message(code=code, params=params))
    assert (store.history.newest(it.id, good=True) is not None) == (status == "warning")


def test_a_copy_that_cannot_start_is_a_failure(store):
    _, it = add(store)

    def missing(argv):
        raise FileNotFoundError("rclone")

    store.exec.on_call = missing
    r = run(store, it)
    assert r.status == "failure" and r.message.code == "step_failed" and r.files is None
    assert store.runner.current is None and not (store.data_dir / "tmp" / r.id).exists()


SOURCE_GONE = {"level": "error", "msg": "error reading source root directory: directory not found",
               "object": "Local file system at /share/documents", "objectType": "*local.Fs"}
NEW_FS = 'Failed to create file system for "hb:my-bucket-1/docs": '


@both
@pytest.mark.parametrize("exit_code,entries,code", [
    (3, [SOURCE_GONE, {"level": "error", "msg": "Attempt 1/3 failed with 1 errors and: directory not found"}, stats(),
         {"level": "notice", "msg": "Failed to copy: directory not found"}], "cloud_source_missing"),
    # whatever the order of the lines
    (3, [{"level": "error", "msg": "Attempt 1/3 failed with 1 errors and: directory not found"}, SOURCE_GONE],
     "cloud_source_missing"),
    (1, [{"level": "critical", "msg": NEW_FS + "NewFs: couldn't connect SSH: ssh: handshake failed: knownhosts: key mismatch"}],
     "cloud_host_key_refused"),
    (1, [{"level": "critical", "msg": NEW_FS + "NewFs: couldn't connect SSH: ssh: handshake failed: knownhosts: key is unknown"}],
     "cloud_host_key_refused"),
    (1, [{"level": "error", "object": "a", "msg": "Failed to copy: operation error S3: PutObject, https response error "
          "StatusCode: 403, api error RequestTimeTooSkewed: The difference between the request time and the server's time "
          "is too large."}], "cloud_clock"),
    (1, [{"level": "error", "msg": "tls: failed to verify certificate: x509: certificate has expired or is not yet valid"}],
     "cloud_clock"),
    (1, [{"level": "critical", "msg": NEW_FS + "NewFs: couldn't connect SSH: ssh: handshake failed: ssh: unable to "
          "authenticate, attempted methods [none password], no supported methods remain"}], "cloud_credentials"),
    (3, [{"level": "error", "msg": "error listing: operation error S3: ListObjectsV2, https response error StatusCode: 403, "
          "api error SignatureDoesNotMatch: The request signature we calculated does not match"}], "cloud_credentials"),
    (1, [{"level": "error", "object": "a", "msg": "Failed to copy: operation error S3: PutObject, https response error "
          "StatusCode: 404, api error NoSuchBucket: The specified bucket does not exist"}], "cloud_place_missing"),
    (3, [{"level": "error", "msg": "error listing: directory not found"}], "cloud_place_missing"),
    (5, [{"level": "error", "object": "a", "msg": "Failed to copy: operation error S3: PutObject, exceeded maximum number of "
          "attempts, 3, request send failed, Put \"https://x\": dial tcp 127.0.0.1:9099: connect: connection refused"}],
     "host_unreachable"),
    (1, [{"level": "critical", "msg": NEW_FS + "NewFs: couldn't connect SSH: dial tcp: lookup x: no such host"}],
     "host_unreachable"),
    (1, [{"level": "critical", "msg": NEW_FS + "is a file not a directory"}], "rclone_failed"),
    # the statistics name the files that are on their way: those names are not errors
    (1, [stats(transferring=[{"name": "dial i/o timeout.mp3"}])], "rclone_failed"),
])
def test_a_failure_says_what_is_wrong(store, base, exit_code, entries, code):
    t, it = add(store, base)
    prints(store, exit_code, *entries)
    r = run(store, it)
    params = {"cloud_place_missing": {"place": "/".join(cloud.place(t))}, "host_unreachable": {"host": cloud.address(t)},
              "rclone_failed": {"exit_code": exit_code}}
    assert r.status == "failure" and r.message == Message(code=code, params=params.get(code, {}))


def test_counts_come_from_the_last_statistics_line(store):
    _, it = add(store)
    prints(store, 0, stats(bytes=1, transfers=1), stats(bytes=9, transfers=2, totalBytes=9), "a line that is not JSON")
    r = run(store, it)
    assert (r.files, r.bytes, r.deleted, r.stored_bytes) == (2, 9, 0, None)


def test_no_statistics_at_all_is_no_files(store):
    _, it = add(store)
    prints(store, 0)
    r = run(store, it)
    assert (r.status, r.files, r.bytes, r.deleted) == ("success", 0, 0, 0)


def test_progress_follows_the_statistics(store):
    _, it = add(store)
    seen = []
    real = store.exec

    async def fake(argv, on_line, **kw):
        for s in (stats(), stats(bytes=25, totalBytes=100, speed=12.7, eta=6), stats(bytes=150, totalBytes=100, speed=None),
                  {"level": "notice", "msg": "", "stats": {}}):
            on_line(json.dumps(s))
            p = store.runner.progress
            seen.append((p.percent, p.bytes_done, p.bytes_total, p.speed, p.eta_s))
        return 0

    store.exec = fake
    assert run(store, it).status == "success"
    assert seen == [(0, 0, 0, 0, 0), (25, 25, 100, 12, 6), (100, 150, 100, 0, 0), (0, 0, 0, 0, 0)]
    store.exec = real


def test_the_log_shows_text_and_no_statistics(store):
    _, it = add(store)
    prints(store, 1, stats(transfers=1),
           {"level": "notice", "msg": "Skipped copy as --dry-run is set (size 9)", "skipped": "copy", "size": 9, "object": "a"},
           {"level": "notice", "msg": "Can't follow symlink without -L/--copy-links", "object": "lnk"},
           {"level": "error", "msg": "Failed to copy: two\nlines", "object": "b.txt"})
    r = run(store, it)
    lines = log(store, r)
    text = "\n".join(m for _, m in lines) + "\n".join(r.steps[0].output)
    assert '"stats"' not in text and "Transferred" not in text and "Skipped copy" not in text
    assert ("INFO", "lnk: Can't follow symlink without -L/--copy-links") in lines
    assert ("ERROR", "b.txt: Failed to copy: two") in lines and ("ERROR", "lines") in lines
    assert r.steps[0].output == ["lnk: Can't follow symlink without -L/--copy-links", "b.txt: Failed to copy: two", "lines"]
    (cmd,) = [m for level, m in lines if level == "CMD"]
    assert "--config={rclone_config}" in cmd and "rclone.conf" not in cmd


def test_step_hands_over_what_a_dry_run_would_copy(store):
    _, it = add(store)
    r = run(store, it)
    last = json.dumps(stats(transfers=1))
    prints(store, 0, {"skipped": "copy", "object": "a", "size": 9, "msg": "x"}, last,
           {"skipped": "set directory modification time", "object": "d", "msg": "x"}, {"level": "notice", "msg": "bye"})
    skipped = []
    got = asyncio.run(store.runner._step(r, r.steps[0], r.steps[0].argv, lambda level, msg: None,
                                         on_skip=lambda name, size: skipped.append((name, size))))
    assert got == (0, ["bye", last]) and r.steps[0].output == ["bye"] and skipped == [("a", 9)]


# --- the config and the secret ------------------------------------------------------------------
@both
@pytest.mark.parametrize("end", ["success", "failure", "cancel"])
def test_the_config_exists_only_while_rclone_runs(store, base, end):
    _, it = add(store, base)
    seen = {}

    async def fake(argv, on_line, **kw):
        folder = Path(next(a for a in argv if a.startswith("--config=")).split("=", 1)[1]).parent
        assert folder.parent == store.data_dir / "tmp"
        seen.update({p.name: p.read_text() for p in folder.iterdir()})
        if os.name != "nt":
            assert folder.stat().st_mode & 0o777 == 0o700
        if end == "cancel":
            store.runner.cancel(store.runner.current.id)
            await asyncio.sleep(5)
        return 1 if end == "failure" else 0

    store.exec = fake

    async def go():
        store.runner._task = asyncio.create_task(store.runner.execute(it.id, "manual"))
        return await store.runner._task

    r = asyncio.run(go())
    assert r.status == ("success" if end == "success" else "failure")
    assert (r.message and r.message.code) == {"success": None, "failure": "rclone_failed", "cancel": "cancelled"}[end]
    assert set(seen) == ({"rclone.conf"} if base is R2 else {"rclone.conf", "known_hosts"})
    assert (SECRET if base is R2 else OBSCURED) in seen["rclone.conf"]
    assert list((store.data_dir / "tmp").iterdir()) == []


@both
def test_without_a_saved_secret_rclone_never_starts(store, base):
    _, it = add(store, base, password=None)
    r = run(store, it)
    assert r.status == "failure" and r.message == Message(code="cloud_secret_missing")
    assert r.steps[0].exit_code == -1 and copies(store) == []


@both
def test_a_secret_that_is_not_one_line_of_text_is_a_readable_failure(store, base):
    t, it = add(store, base)
    store.cfg.set_password(t, "x\nssh = /bin/sh")
    r = run(store, it)
    assert r.status == "failure" and r.message == Message(code="cloud_secret") and copies(store) == []
    assert not any("/bin/sh" in m or "Traceback" in m for _, m in log(store, r))
    assert any(level == "ERROR" and "one line of text" in m for level, m in log(store, r))


def test_a_config_left_by_a_crash_is_swept_at_start(store):
    left = store.data_dir / "tmp" / "it-1"
    left.mkdir(parents=True)
    cloud.write_config(add(store)[0], SECRET, left)
    Store.demo(store.data_dir, rsync_seconds=0, start_running=False)
    assert not left.exists()


@both
def test_the_secret_is_in_no_log_and_no_record(store, base):
    _, it = add(store, base)
    for code in (0, 1, 10):
        store.exec.exit_codes = {"rclone": code}
        r = run(store, it)
        text = (store.history.logs / f"{r.id}.log").read_text(encoding="utf-8") + r.model_dump_json()
        assert SECRET not in text and "OBSCURED-" not in text


# --- like any other item ------------------------------------------------------------------------
def test_hooks_and_history(store):
    called = []
    store.call_script = lambda script, variables: called.append((script, variables))
    _, it = add(store, hooks=Hooks(on_warning="script.mine"))
    store.exec.exit_codes["rclone"] = 10
    r = run(store, it, "scheduled")
    assert called == [("script.mine", {"item": ITEM, "result": "warning", "files": 0, "bytes": 0, "deleted": 0,
                                       "exit_code": 10, "message": "cloud_budget"})]
    assert store.history.newest(it.id, good=True).id == r.id


def test_a_half_restored_source_is_not_uploaded_by_a_schedule(store, monkeypatch):
    _, it = add(store)
    monkeypatch.setattr(store, "half_restored", lambda item: item.source)
    assert run(store, it, "scheduled").message.code == "restore_unfinished" and copies(store) == []
    assert run(store, it).status == "success"
