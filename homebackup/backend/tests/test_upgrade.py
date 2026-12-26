"""Upgrades and downgrades: newer config files are refused untouched, older ones keep loading, versions are stamped."""

import asyncio
import json
import shutil
import sqlite3
from pathlib import Path

import yaml
from fastapi.testclient import TestClient

from homebackup.config import SCHEMA_VERSION, Config
from homebackup.history import History
from homebackup.main import create_app
from homebackup.scheduler import Scheduler
from homebackup.store import Store

FIXTURES = Path(__file__).parent / "fixtures"
SNAPSHOT = FIXTURES / "config_schema.json"


def newer_file(tmp_path: Path) -> bytes:
    """A 0.5.0 file as a future HomeBackup would write it: higher version, a field this version does not know,
    and an item due every minute (so an idle scheduler proves something)."""
    data = yaml.safe_load((FIXTURES / "homebackup-0.5.0.yaml").read_text(encoding="utf-8"))
    data["version"] = SCHEMA_VERSION + 1
    data["settings"]["from_the_future"] = True
    data["items"][0]["schedule"] = "* * * * *"
    raw = yaml.safe_dump(data, sort_keys=False).encode()
    (tmp_path / "homebackup.yaml").write_bytes(raw)
    return raw


def test_newer_file_is_refused_and_the_add_on_runs_empty(tmp_path):
    newer_file(tmp_path)
    store = Store.demo(tmp_path, rsync_seconds=0, start_running=False)
    st = store.config_status()
    assert not st.valid and st.items == 0 and st.targets == 0 and not store.items
    assert st.message.code == "config_newer"
    assert st.message.params == {"found": SCHEMA_VERSION + 1, "supported": SCHEMA_VERSION}
    assert f"version {SCHEMA_VERSION + 1}" in st.error


def test_newer_file_status_api_and_saves_leave_the_file_byte_identical(tmp_path):
    raw = newer_file(tmp_path)
    store = Store.demo(tmp_path, rsync_seconds=0, start_running=False)
    with TestClient(create_app(store=store, extra_clients=("testclient",))) as client:
        body = client.get("/api/v1/config").json()
        assert body["valid"] is False and body["message"]["code"] == "config_newer"
        assert client.put("/api/v1/settings", json=client.get("/api/v1/settings").json()).status_code == 409
        target = {"name": "nas9", "kind": "share", "protocol": "smb", "host": "nas", "share": "b", "username": "u",
                  "password": "s3cret", "rsync_flags": "-rt", "min_free_bytes": 0}
        assert client.post("/api/v1/targets", json=target).status_code == 409
        assert client.post("/api/v1/config/check").json()["message"]["code"] == "config_newer"
    assert (tmp_path / "homebackup.yaml").read_bytes() == raw
    assert not store.targets and not store.items  # a refused save leaves nothing in memory for the scheduler
    assert not any((tmp_path / "secrets").glob("*.cred"))


def test_newer_file_keeps_the_scheduler_idle(tmp_path):
    newer_file(tmp_path)
    store = Store.demo(tmp_path, rsync_seconds=0, start_running=False)
    asyncio.run(Scheduler(store).tick())
    assert not store.runner.queue and store.runner.current is None


def test_a_string_version_cannot_sneak_past_the_guard(tmp_path):
    (tmp_path / "homebackup.yaml").write_text(f'version: "{SCHEMA_VERSION + 1}"\n')
    store = Store.demo(tmp_path, rsync_seconds=0, start_running=False)
    assert not store.config_status().valid


def test_config_schema_matches_the_snapshot():
    """Every schema change must bump Config.version: an older add-on drops fields it does not know on its next save,
    and the newer-file guard can only recognise a newer file by its version."""
    snap = json.loads(SNAPSHOT.read_text(encoding="utf-8"))
    schema = Config.model_json_schema()
    if schema != snap["schema"]:
        hint = ("bump SCHEMA_VERSION in homebackup/config.py, then " if snap["version"] == SCHEMA_VERSION else "")
        raise AssertionError(
            f"The Config schema changed: {hint}rewrite tests/fixtures/config_schema.json with\n"
            '  python -c "import json; from homebackup.config import SCHEMA_VERSION as v, Config; '
            "print(json.dumps({'version': v, 'schema': Config.model_json_schema()}, indent=1))\" "
            "> tests/fixtures/config_schema.json")
    assert snap["version"] == SCHEMA_VERSION, "Config.version changed: update tests/fixtures/config_schema.json"


def test_files_written_by_released_versions_load_and_are_not_rewritten(tmp_path):
    """Fixtures saved by the code of 0.3.0 (d986f9e), v0.3.3, 0.5.0 (77157d1) and 0.8.0, not written by hand."""
    for version in ("0.3.0", "0.3.3", "0.5.0", "0.8.0"):
        folder = tmp_path / version
        folder.mkdir()
        shutil.copyfile(FIXTURES / f"homebackup-{version}.yaml", folder / "homebackup.yaml")
        before = (folder / "homebackup.yaml").read_bytes()
        store = Store.demo(folder, rsync_seconds=0, start_running=False)
        assert store.reload_config().valid, version
        assert len(store.items) == 5 and len(store.targets) == 3, version
        assert store.settings.time_zone == "Europe/Brussels"  # not in the file: filled in, never written
        assert store.items["it4"].hooks.on_failure == "script.backup_failed"
        assert (folder / "homebackup.yaml").read_bytes() == before, version
        store.save_settings(store.settings.model_copy(update={"keep_runs": 31}))  # a save is what rewrites it
        assert yaml.safe_load((folder / "homebackup.yaml").read_text())["settings"]["keep_runs"] == 31


def test_a_save_stamps_the_running_schema_version(tmp_path, monkeypatch):
    shutil.copyfile(FIXTURES / "homebackup-0.5.0.yaml", tmp_path / "homebackup.yaml")
    store = Store.demo(tmp_path, rsync_seconds=0, start_running=False)
    monkeypatch.setattr("homebackup.config.SCHEMA_VERSION", SCHEMA_VERSION + 1)  # a later release
    store.save_settings(store.settings)
    assert yaml.safe_load((tmp_path / "homebackup.yaml").read_text())["version"] == SCHEMA_VERSION + 1


def test_history_database_is_stamped_and_keeps_older_runs(tmp_path):
    db = tmp_path / "history.db"
    con = sqlite3.connect(db)  # the 0.5.0 schema, unstamped
    con.execute("""create table runs (id text primary key, item_id text not null, status text not null,
                   trigger text not null, ts real not null, data text not null)""")
    con.execute("insert into runs values ('r1', 'it1', 'success', 'manual', 1.0, ?)",
                ('{"id": "r1", "item_id": "it1", "trigger": "manual", "status": "success", "started": '
                 + '"2026-01-01T00:00:00Z", "steps": []}',))
    con.commit()
    con.close()
    h = History(db, tmp_path / "logs")
    assert [r.id for r in h.query(None, None, 10, 0)[0]] == ["r1"]
    assert h.con.execute("pragma user_version").fetchone()[0] == History.SCHEMA_VERSION == 1
