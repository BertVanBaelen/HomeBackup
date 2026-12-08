"""Settings' log level drives the add-on log only; run logs stay complete and no level writes a secret."""

import asyncio
import logging
import re
import urllib.error

import pytest

from homebackup import ha

HA_CONFIG = "it5"  # ha-config on nas-backup (SMB)
PASSWORD = "pw-Zq8!kLm3"
TOKEN = "sv-token-7Hd2Pq"


@pytest.fixture(autouse=True)
def restore_level():
    logger = logging.getLogger("homebackup")
    old = logger.level
    yield
    logger.setLevel(old)


def set_level(store, level):
    store.save_settings(store.settings.model_copy(update={"log_level": level}))


def emitted(caplog, store, level):
    set_level(store, level)
    caplog.clear()
    log = logging.getLogger("homebackup.test")
    log.debug("d-line")
    log.info("i-line")
    log.warning("w-line")
    return [r.getMessage() for r in caplog.records if r.name == "homebackup.test"]


def test_log_level_applies_on_save_without_a_restart(caplog, store):
    assert emitted(caplog, store, "info") == ["i-line", "w-line"]
    assert emitted(caplog, store, "warning") == ["w-line"]
    assert emitted(caplog, store, "debug") == ["d-line", "i-line", "w-line"]


def test_log_level_applies_at_start_up(tmp_path):
    from homebackup.store import Store
    store = Store.demo(tmp_path, rsync_seconds=0, start_running=False)
    set_level(store, "debug")
    logging.getLogger("homebackup").setLevel(logging.INFO)
    Store.demo(tmp_path, rsync_seconds=0, start_running=False)  # a restart reads the saved level
    assert logging.getLogger("homebackup").level == logging.DEBUG


def test_debug_run_on_a_share_writes_no_secret_to_any_log(caplog, store, monkeypatch):
    monkeypatch.setenv("SUPERVISOR_TOKEN", TOKEN)

    class Unreachable:
        def open(self, req, timeout):
            assert TOKEN in req.headers["Authorization"]  # the token really is in play
            raise urllib.error.URLError("supervisor unreachable")

    monkeypatch.setattr(ha.urllib.request, "build_opener", lambda *a: Unreachable())
    store.call_script = ha.call_script  # the real hook path, so the token is used
    store.cfg.set_password(store.targets["tg3"], PASSWORD)
    cred = store.cfg.cred_path("tg3").read_text()
    assert PASSWORD in cred
    set_level(store, "debug")
    caplog.clear()
    run = asyncio.run(store.runner.execute(HA_CONFIG, "manual"))
    add_on_log = caplog.text
    run_log = "\n".join(f"{line.level} {line.msg}" for line in store.history.read_log(run.id))
    assert "mount -t cifs" in add_on_log and "mount -t cifs" in run_log  # debug mirrors the run: something to search
    assert "Hook script.backup_ok failed" in run_log
    for log in (add_on_log, run_log):
        assert PASSWORD not in log and TOKEN not in log and "password=" not in log
        assert all(line not in log for line in cred.splitlines())


def test_run_log_is_identical_at_every_level(store):
    def run_log(level):
        set_level(store, level)
        run = asyncio.run(store.runner.execute(HA_CONFIG, "manual"))
        # the run id, timestamps and durations differ between runs; the lines must not
        return [(line.level, re.sub(r"exit (\d+) · [\d.]+ s", r"exit \1", line.msg.replace(run.id, "RUN")))
                for line in store.history.read_log(run.id)]

    info = run_log("info")
    assert any(level == "CMD" for level, _ in info) and ("INFO", "Result: success") in info
    assert run_log("warning") == info == run_log("debug")



def test_a_password_typed_into_the_mount_options_is_masked_in_every_log(caplog, store):
    store.cfg.config.targets = [t.model_copy(update={"mount_options": "vers=3.0,password=hunter2,seal"}) if t.id == "tg3"
                                else t for t in store.cfg.config.targets]
    set_level(store, "debug")
    caplog.clear()
    run = asyncio.run(store.runner.execute(HA_CONFIG, "manual"))
    run_log = "\n".join(line.msg for line in store.history.read_log(run.id))
    assert "vers=3.0,password=***,seal" in run_log
    assert "hunter2" not in run_log and "hunter2" not in caplog.text
