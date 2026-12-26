"""Upgrades and downgrades: newer config files are refused untouched, older ones keep loading, versions are stamped."""

import asyncio
import json
import shutil
import sqlite3
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest
import yaml
from fastapi.testclient import TestClient
from helpers import drain
from test_cloud_target import R2

from homebackup.config import SCHEMA_VERSION, Config
from homebackup.history import History
from homebackup.main import create_app
from homebackup.models import TargetIn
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


# --- items older than the data-leaving warnings --------------------------------------------------
BOX_HOST = "u123456.your-storagebox.de"
PLAIN = f"smb://{BOX_HOST}/backup"  # sealed below, so not marked "not encrypted: "


def internet_nas(tmp_path: Path, version: int | None) -> bytes:
    """The 0.8.0 file with its NAS on the Internet, sealed: of its two items only the config folder needs a yes."""
    data = yaml.safe_load((FIXTURES / "homebackup-0.8.0.yaml").read_text(encoding="utf-8"))
    nas = next(t for t in data["targets"] if t["id"] == "tg3")
    nas["host"], nas["mount_options"] = BOX_HOST, "seal"
    if version is None:
        del data["version"]
    else:
        data["version"] = version
    raw = yaml.safe_dump(data, sort_keys=False).encode()
    (tmp_path / "homebackup.yaml").write_bytes(raw)
    return raw


def states(store: Store) -> dict[str, str | None]:
    return {v.id: v.leaving and v.leaving.state for v in store.item_views()}


@pytest.mark.parametrize("version", [1, 2])
def test_an_older_file_keeps_its_internet_backup_running_and_shows_it_as_pending(tmp_path, version):
    raw = internet_nas(tmp_path, version)
    store = Store.demo(tmp_path, rsync_seconds=0, start_running=False)
    assert states(store) == {"it1": None, "it2": "note", "it3": None, "it4": None, "it5": "pending"}
    assert {i: x.ack and x.ack.at for i, x in store.items.items() if x.ack} == {"it5": None}

    now = datetime(2026, 12, 26, 1, 0, tzinfo=ZoneInfo("Europe/Brussels"))
    store.clock = lambda: now
    scheduler = Scheduler(store)
    asyncio.run(scheduler.tick())  # the first sighting
    now = now.replace(hour=2)  # it5 runs at 01:30
    asyncio.run(scheduler.tick())
    assert list(store.runner.queue) == [("it5", "scheduled")]
    asyncio.run(drain(store))
    assert any(c[0] == "rsync" for c in store.exec.calls)
    assert (tmp_path / "homebackup.yaml").read_bytes() == raw  # loading and running rewrite nothing

    store.save_settings(store.settings)
    assert yaml.safe_load((tmp_path / "homebackup.yaml").read_text())["version"] == 3
    again = Store.demo(tmp_path, rsync_seconds=0, start_running=False)
    assert states(again)["it5"] == "pending"
    again.acknowledge("it5", "/homeassistant", PLAIN)
    assert states(again)["it5"] == "acknowledged"
    nas = again.targets["tg3"]
    asyncio.run(again.save_target(TargetIn(**nas.model_dump() | {"host": "nas.example.com"}), "tg3"))
    assert states(again)["it5"] == "needed"


@pytest.mark.parametrize("version", [3, None], ids=["current", "hand-written"])
def test_a_current_or_hand_written_file_asks_first(tmp_path, version):
    internet_nas(tmp_path, version)
    store = Store.demo(tmp_path, rsync_seconds=0, start_running=False)
    assert states(store)["it5"] == "needed" and not any(i.ack for i in store.items.values())


@pytest.mark.parametrize("version", [1, 2])
def test_a_cloud_item_in_an_older_file_is_new_and_asks_first(tmp_path, version):
    """No version 1 or 2 install had cloud targets: one in such a file was added by hand, for this version."""
    data = yaml.safe_load((FIXTURES / "homebackup-0.8.0.yaml").read_text(encoding="utf-8"))
    data["version"] = version
    data["targets"].append({"id": "tg_r2", **R2})
    next(i for i in data["items"] if i["id"] == "it5")["target_id"] = "tg_r2"  # the config folder
    (tmp_path / "homebackup.yaml").write_text(yaml.safe_dump(data), encoding="utf-8")
    store = Store.demo(tmp_path, rsync_seconds=0, start_running=False)
    assert states(store)["it5"] == "needed" and store.items["it5"].ack is None
    assert store.held(store.items["it5"])
