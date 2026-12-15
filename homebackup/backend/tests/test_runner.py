import asyncio
import sys
from pathlib import Path

import pytest

from homebackup.models import Settings
from homebackup.store import Store

HA_CONFIG, HA_BACKUPS = "it5", "it1"  # ha-config on nas-backup (SMB); ha-backups on the unplugged usb-archive


def run(store, item_id, trigger="manual"):
    return asyncio.run(store.runner.execute(item_id, trigger))


def test_success_runs_core_and_type_steps_and_unmounts(store):
    r = run(store, HA_CONFIG)
    assert r.status == "success" and r.exit_code == 0 and r.files == 1204
    assert [c[0] for c in store.exec.calls] == ["mount", "df", "rsync", "umount"]
    assert all(s.exit_code == 0 for s in r.steps)
    log = store.history.read_log(r.id)
    assert log[0].msg.startswith("Run started") and any(line.level == "CMD" for line in log)
    assert store.history.get(r.id).status == "success"


def test_missing_drive_fails_without_mounting(store):
    r = run(store, HA_BACKUPS)
    assert r.status == "failure" and r.message.code == "target_not_found"
    assert r.message.params == {"target": "usb-archive", "label": "HB-ARCHIVE"}
    assert [c[0] for c in store.exec.calls] == ["blkid"]


def test_vanished_files_is_a_warning(store):
    store.exec.exit_codes["rsync"] = 24
    r = run(store, HA_CONFIG)
    assert r.status == "warning" and r.message.code == "rsync_vanished"
    assert store.exec.calls[-1][0] == "umount"


def test_rsync_error_fails_but_still_unmounts(store):
    store.exec.exit_codes["rsync"] = 11
    r = run(store, HA_CONFIG)
    assert r.status == "failure" and r.message.params["exit_code"] == 11
    assert store.exec.calls[-1][0] == "umount"


def test_not_enough_space_stops_before_copying(store):
    store.exec.free = 1024
    r = run(store, HA_CONFIG)
    assert r.message.code == "not_enough_space"
    assert "rsync" not in [c[0] for c in store.exec.calls] and store.exec.calls[-1][0] == "umount"


def test_dry_run_flag_and_kept_out_of_the_run_strip(store):
    before = next(v for v in store.item_views() if v.id == HA_CONFIG).recent
    r = run(store, HA_CONFIG, "dry_run")
    assert r.trigger == "dry_run" and "--dry-run" in store.exec.calls[2]
    assert next(v for v in store.item_views() if v.id == HA_CONFIG).recent == before


def test_cancel_stops_rsync_and_unmounts(tmp_path):
    store = Store.demo(tmp_path, rsync_seconds=30, start_running=False)

    async def go():
        task = asyncio.create_task(store.runner.execute(HA_CONFIG, "manual"))
        store.runner._task = task
        while not (store.runner.progress and store.runner.progress.percent > 0):
            await asyncio.sleep(0.05)
        store.runner.cancel(store.runner.current.id)
        return await task

    r = asyncio.run(go())
    assert r.status == "failure" and r.message.code == "cancelled"
    assert store.exec.calls[-1][0] == "umount"


def test_a_busy_target_is_unmounted_on_a_later_try(store, monkeypatch):
    monkeypatch.setattr("homebackup.runner.UMOUNT_RETRY_S", 0)
    tries = []

    def busy_once(argv):
        if argv[0] == "umount":
            tries.append(argv)
            return 32 if len(tries) == 1 else 0
        return None

    store.exec.on_call = busy_once
    r = run(store, HA_CONFIG)
    assert r.status == "success" and r.steps[-1].exit_code == 0
    assert len(tries) == 2 and tries[0] == tries[1] == r.steps[-1].argv


@pytest.mark.parametrize("rsync_exit, code", [(0, "umount_failed"), (11, "rsync_failed")])
def test_a_stuck_target_is_tried_a_bounded_number_of_times(store, monkeypatch, rsync_exit, code):
    from homebackup import runner
    monkeypatch.setattr(runner, "UMOUNT_RETRY_S", 0)
    store.exec.exit_codes["rsync"] = rsync_exit
    store.exec.on_call = lambda argv: 32 if argv[0] == "umount" else None
    r = run(store, HA_CONFIG)
    assert r.status == "failure" and r.message.code == code
    assert [c[0] for c in store.exec.calls].count("umount") == runner.UMOUNT_TRIES


def test_a_target_still_mounted_from_an_earlier_run_is_unmounted_first(store, monkeypatch):
    mp = store.mount_root / "tg3"
    monkeypatch.setattr("homebackup.runner.os.path.ismount", lambda p: Path(p) == mp)
    r = run(store, HA_CONFIG)
    assert r.status == "success"
    assert [c[0] for c in store.exec.calls] == ["umount", "mount", "df", "rsync", "umount"]
    assert store.exec.calls[0] == r.steps[-1].argv
    log = [line.msg for line in store.history.read_log(r.id)]
    i = log.index("Target still mounted from an earlier run: unmounting")
    assert log[i + 1].startswith("umount ") and log[i + 2].startswith("exit 0")


def test_a_stale_mount_that_will_not_go_leaves_the_mount_step_to_fail(store, monkeypatch):
    from homebackup import runner
    monkeypatch.setattr(runner, "UMOUNT_RETRY_S", 0)
    monkeypatch.setattr("homebackup.runner.os.path.ismount", lambda p: True)
    store.exec.on_call = lambda argv: 32 if argv[0] in ("umount", "mount") else None
    r = run(store, HA_CONFIG)
    assert r.status == "failure" and r.message.code == "mount_failed"
    assert [c[0] for c in store.exec.calls] == ["umount"] * runner.UMOUNT_TRIES + ["mount"]


def test_retention_applied_after_a_run(store):
    store.cfg.config.settings.keep_runs = 3
    run(store, HA_CONFIG)
    assert store.history.query(HA_CONFIG, None, 100, 0)[1] == 3


def test_age_retention_applied_after_a_run(store):
    assert (Settings().keep_runs, Settings().keep_days) == (30, 90)  # the defaults DOCS names
    before = store.history.query(HA_CONFIG, None, 100, 0)[1]
    store.cfg.config.settings.keep_days = 1
    r = run(store, HA_CONFIG)
    rows, total, _ = store.history.query(HA_CONFIG, None, 100, 0)
    assert r.id in [x.id for x in rows] and 1 <= total < before
    assert all((store.clock() - x.started).days < 1 for x in rows)


def test_a_command_that_cannot_start_fails_the_run_instead_of_hanging(store):
    real = store.exec

    async def broken(argv, on_line):
        if argv[0] == "df":
            raise FileNotFoundError("df")
        return await real(argv, on_line)

    store.exec = broken
    r = run(store, HA_CONFIG)
    assert r.status == "failure" and r.message.code == "step_failed"
    assert store.runner.current is None and store.history.get(r.id).status == "failure"
    assert real.calls[-1][0] == "umount"


def test_runs_started_in_the_same_second_get_their_own_id(store):
    assert run(store, HA_CONFIG).id != run(store, HA_CONFIG, "dry_run").id


def test_user_type_failures_fail_the_run_with_a_generic_code(store, tmp_path):
    from helpers import load_approved
    d = tmp_path / "ut" / "mine"
    d.mkdir(parents=True)
    (d / "type.json").write_text('{"id": "mine", "name": "Mine"}')
    (d / "plan.py").write_text(
        "def steps(item, ctx):\n    return [{'title': 'copy', 'argv': ['rsync', '-a', item['source'] + '/', ctx['dst']]}]\n"
        "def preflight(item, ctx):\n    raise OSError('cannot read')\n")
    store.types = {**store.types, **load_approved(tmp_path / "ut")}
    store.cfg.config.items[4] = store.items["it5"].model_copy(update={"type": "mine"})
    r = run(store, HA_CONFIG)
    assert r.status == "failure" and r.message.code == "type_failed"
    assert not any(c[0] == "rsync" for c in store.exec.calls)


def test_a_plan_without_an_unmount_step_runs_every_step(store):
    # e.g. a cloud target: no mount, no unmount; the last step is the copy and must run
    real = store.plan_for

    def no_mount(item, dry_run=False, notes=False):
        p = real(item, dry_run, notes)
        p.steps = [s for s in p.steps if s.origin != "core"]
        return p

    store.plan_for = no_mount
    r = run(store, HA_CONFIG)
    assert r.status == "success" and [c[0] for c in store.exec.calls] == ["rsync"]


def test_plan_steps_carry_their_core_role(store):
    p = store.plan_for(store.items[HA_CONFIG])
    assert [s.role for s in p.steps] == ["mount", None, None, "umount"]


@pytest.mark.skipif(sys.platform == "win32", reason="symlinks need privileges on Windows")
def test_a_source_symlink_out_of_the_source_roots_is_refused_before_mounting(store, tmp_path):
    (tmp_path / "secrets-like").mkdir()
    (store.sources["/share"] / "evil").symlink_to(tmp_path / "secrets-like")
    store.cfg.config.items[4] = store.items[HA_CONFIG].model_copy(update={"source": "/share/evil"})
    r = run(store, HA_CONFIG)
    assert r.status == "failure" and r.message.code == "source_resolves_outside_roots"
    assert r.message.params == {"source": "/share/evil"}
    assert store.exec.calls == []


def test_a_source_that_resolves_outside_its_root_is_refused(store, tmp_path, monkeypatch):
    real = Path.resolve
    monkeypatch.setattr(Path, "resolve", lambda self, strict=False: tmp_path / "data" if self.name == "evil"
                        else real(self, strict))
    store.cfg.config.items[4] = store.items[HA_CONFIG].model_copy(update={"source": "/share/evil"})
    p = store.plan_for(store.items[HA_CONFIG])
    assert p.error.code == "source_resolves_outside_roots" and p.steps == []
    assert store.plan_for(store.items["it3"]).error is None
