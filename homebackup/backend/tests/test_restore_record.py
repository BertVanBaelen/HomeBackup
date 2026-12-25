"""A restore is a history record of kind `restore`, keyed by target id: no backup bookkeeping may see it."""

import json
from datetime import UTC, datetime, timedelta

import pytest

from homebackup.history import History
from homebackup.models import Message, RestoreItem, RestoreSpace, RunDetail, StepResult
from homebackup.scheduler import Scheduler

NOW = datetime(2026, 11, 10, 14, 0, tzinfo=UTC)


def record(run_id, now=NOW, days_ago=0, **fields):
    # "same" is both an item's and a target's id (possible in a hand-edited config): only `kind` separates them
    base = {"id": run_id, "item_id": "same", "trigger": "manual", "status": "success",
            "started": now - timedelta(days=days_ago)}
    return RunDetail(**base | fields)


def restore(run_id, **fields):
    return record(run_id, kind="restore", **fields)


@pytest.fixture
def same(store):
    """A daily item with one good backup, 30 days old; its target has the same id."""
    item = store.cfg.config.items[1].model_copy(update={"id": "same", "target_id": "same"})
    store.cfg.config.items = [item]
    store.cfg.config.targets = [store.cfg.config.targets[0].model_copy(update={"id": "same"})]
    store.history.save(record("good", now=store.clock(), days_ago=30, files=4, stored_bytes=123))
    return item


PLACES = {
    "for_item": lambda s, item: s.history.for_item("same", 1),
    "for_item_real": lambda s, item: s.history.for_item("same", 1, real=True),
    "newest": lambda s, item: s.history.newest("same"),
    "newest_good": lambda s, item: s.history.newest("same", good=True),
    "item_view": lambda s, item: (v := s._view(item)) and (v.last_run, v.last_success, v.recent, v.stored),
    "attention": lambda s, item: s.status().attention,
    "due_slot": lambda s, item: Scheduler(s).due_slot(item, s.clock().replace(second=0, microsecond=0)),
    "entity_states": lambda s, item: s.entity_states(),
}


@pytest.mark.parametrize("place", PLACES.values(), ids=PLACES.keys())
def test_a_newer_restore_changes_nothing_about_the_backup(store, same, place):
    before = place(store, same)
    assert before  # there is something a restore record could hide
    store.history.save(restore("restore-1", now=store.clock(), ended=store.clock()))
    assert place(store, same) == before


def test_prune_counts_backups_and_restores_apart(tmp_path):
    h = History(tmp_path / "h.db", tmp_path / "logs")
    h.save(record("good", days_ago=5))
    h.save(restore("older-restore", days_ago=4))
    h.save(record("failed", status="failure", days_ago=2))
    h.save(record("dry", trigger="dry_run", days_ago=1))
    h.save(restore("restore"))  # newer than the failed backup: it must not take that run's "newest real" place
    assert h.prune(keep_runs=1, keep_days=90, now=NOW, live=["same"]) == ["older-restore"]
    assert h.newest("same", good=True).id == "good" and h.newest_restore("same").id == "restore"


def test_prune_never_keeps_a_restore_past_its_age(tmp_path):
    h = History(tmp_path / "h.db", tmp_path / "logs")
    h.save(record("good", days_ago=100))
    h.save(restore("restore", days_ago=100))
    assert h.prune(keep_runs=30, keep_days=90, now=NOW, live=["same"]) == ["restore"]


def test_a_row_saved_by_0_7_counts_as_a_backup(tmp_path):
    h = History(tmp_path / "h.db", tmp_path / "logs")
    run = record("old")
    data = json.loads(run.model_dump_json())
    del data["kind"]
    h.con.execute("insert into runs values (?, ?, ?, ?, ?, ?)",
                  (run.id, run.item_id, run.status, run.trigger, run.started.timestamp(), json.dumps(data)))
    assert h.newest("same").id == "old" and h.for_item("same")[0].kind == "backup"
    assert h.newest_restore("same") is None


def test_a_restore_record_needs_no_new_schema(tmp_path):
    h = History(tmp_path / "h.db", tmp_path / "logs")
    h.save(restore("restore"))
    assert h.con.execute("pragma user_version").fetchone()[0] == 1
    assert len(h.con.execute("pragma table_info(runs)").fetchall()) == 6


def test_an_interrupted_restore_fails_and_keeps_its_details(tmp_path):
    h = History(tmp_path / "h.db", tmp_path / "logs")
    item = RestoreItem(item_id="it1", name="music", source="/media/music", archive=False, ticked=True, create=2,
                       space=[RestoreSpace(folder="undo", path="/config", fs=1, need=2, free=3)])
    step = StepResult(n=1, origin="core", role="copy", item_id="it1", title=Message(code="step_restore_copy"))
    h.save(restore("restore", status="running", restore=[item], undo="/config/restore-undo/restore", steps=[step]))
    h.mark_interrupted()
    got = h.get("restore")
    assert (got.status, got.message.code, got.kind) == ("failure", "interrupted", "restore")
    assert got.undo == "/config/restore-undo/restore" and got.restore == [item] and got.steps == [step]


def test_newest_restore_is_the_one_started_last_dry_runs_included(tmp_path):
    h = History(tmp_path / "h.db", tmp_path / "logs")
    assert h.newest_restore("same") is None
    h.save(restore("done", days_ago=2))
    h.save(restore("dry", trigger="dry_run", status="failure", days_ago=1))
    h.save(record("backup"))
    assert h.newest_restore("same").id == "dry"
    h.save(restore("running", status="running"))
    assert h.newest_restore("same").id == "running"
    assert h.newest_restore("other") is None
