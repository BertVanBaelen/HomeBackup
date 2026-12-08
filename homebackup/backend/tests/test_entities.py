import asyncio
import logging
import re
import threading
import urllib.error
from datetime import timedelta
from pathlib import Path

import httpx
import pytest

from homebackup import entities, ha
from homebackup.entities import Publisher, entity_ids, slug
from homebackup.main import create_app
from homebackup.models import Message, RunDetail
from homebackup.scheduler import Scheduler

DOCS = Path(__file__).parents[2] / "DOCS.md"


def add_run(store, item_id, minutes_ago, status="success", trigger="scheduled", message=None):
    start = store.clock() - timedelta(minutes=minutes_ago)
    store.history.save(RunDetail(id=f"{item_id}-{minutes_ago}-{trigger}", item_id=item_id, trigger=trigger,
                                 status=status, started=start, ended=start + timedelta(minutes=1),
                                 message=Message(code=message) if message else None))
    return start + timedelta(minutes=1)


@pytest.fixture
def fresh(store):
    store.history.con.execute("delete from runs")
    return store


def states(store, item_id):
    result, good, nxt = entity_ids(item_id)
    s = store.entity_states()
    return s[result], s[good], s[nxt]


# --- ids -----------------------------------------------------------------------------------
def test_safe_ids_are_used_as_they_are():
    assert slug("it_1a2b3c4d") == "it_1a2b3c4d"
    assert entity_ids("it5") == ["sensor.homebackup_it5_last_result", "sensor.homebackup_it5_last_success",
                                 "sensor.homebackup_it5_next_run"]


def test_an_id_with_unusual_characters_gets_a_safe_slug_with_a_hash():
    s = slug("Photos (Mum)!")
    assert re.fullmatch(r"photos_mum_h[0-9a-f]{8}", s)
    assert slug("!!!").startswith("item_") and slug("ëé") != slug("!!!")


def test_ids_that_slug_to_the_same_text_never_share_an_entity():
    ids = ["photos", "Photos", "photos!", "photos_", "photos__x", "photos_x", slug("Photos"), "x_h1234abcd"]
    slugs = [slug(i) for i in ids]
    assert len(set(slugs)) == len(ids)
    assert all(re.fullmatch(r"[a-z0-9]+(_[a-z0-9]+)*", s) for s in slugs)


# --- state (4.2) -----------------------------------------------------------------------------
def test_an_item_that_never_ran(fresh):
    result, good, nxt = states(fresh, "it5")
    assert result["state"] == "unknown" and good["state"] == "unknown"
    assert nxt["state"] == fresh._next_runs(fresh.items["it5"].schedule, 1)[0].isoformat()
    assert result["attributes"]["friendly_name"] == "ha-config last result"
    assert good["attributes"]["device_class"] == "timestamp"


def test_a_disabled_item_has_no_next_run(fresh):
    fresh.cfg.config.items = [i.model_copy(update={"enabled": False}) if i.id == "it5" else i
                              for i in fresh.cfg.config.items]
    assert states(fresh, "it5")[2]["state"] == "unknown"


def test_warning_counts_as_good_and_its_end_time_is_published(fresh):
    ended = add_run(fresh, "it5", 10, "warning")
    result, good, _ = states(fresh, "it5")
    assert result["state"] == "warning" and good["state"] == ended.isoformat()


def test_a_dry_run_after_a_failure_changes_nothing(fresh):
    ok = add_run(fresh, "it5", 30, "success")
    add_run(fresh, "it5", 20, "failure", message="rsync_failed")
    add_run(fresh, "it5", 10, "success", trigger="dry_run")
    result, good, _ = states(fresh, "it5")
    assert result["state"] == "failure" and result["attributes"]["message"] == "rsync_failed"
    assert good["state"] == ok.isoformat()


def test_a_cancelled_run_is_a_failure_and_keeps_the_last_good_run(fresh):
    ok = add_run(fresh, "it5", 30, "success")
    add_run(fresh, "it5", 10, "failure", trigger="manual", message="cancelled")
    add_run(fresh, "it5", 1, "running")
    result, good, _ = states(fresh, "it5")
    assert result["state"] == "failure" and result["attributes"]["message"] == "cancelled"
    assert good["state"] == ok.isoformat()


def test_rename_keeps_the_ids_and_changes_the_name(fresh):
    item = fresh.items["it5"]
    fresh.save_item(item.model_copy(update={"name": "renamed"}), "it5")
    result = states(fresh, "it5")[0]
    assert result["attributes"]["friendly_name"] == "renamed last result"


# --- publishing (4.4, 4.5) -------------------------------------------------------------------
def publish_once(store, send):
    async def go():
        store.publisher = Publisher(store, send)
        store.publisher.refresh()
        await store.publisher.task
    asyncio.run(go())


def test_a_pass_posts_every_entity_and_removes_deleted_items(store):
    sent = []
    publish_once(store, lambda eid, body: sent.append((eid, body)))
    assert {e for e, _ in sent} == set(store.entity_states())
    pub = store.publisher
    store.delete_item("it5")
    sent.clear()

    async def again():
        pub.refresh()
        await pub.task
    asyncio.run(again())
    assert [e for e, body in sent if body is None] == entity_ids("it5")
    assert not set(entity_ids("it5")) & pub.known


def test_a_pass_stops_at_the_first_unreachable_core_and_logs_one_warning(store, caplog):
    calls = []

    def down(eid, body):
        calls.append(eid)
        raise OSError("connection refused")

    with caplog.at_level(logging.WARNING, logger="homebackup"):
        publish_once(store, down)
    assert len(calls) == 1
    assert any("Home Assistant" in r.message for r in caplog.records if r.levelno == logging.WARNING)


def test_one_refused_entity_does_not_stop_the_others_and_warns_once_per_outage(store, caplog):
    sent, bad = [], entity_ids("it5")[0]

    def refuse_one(eid, body):
        if eid == bad:
            raise urllib.error.HTTPError("u", 400, "bad", None, None)
        sent.append(eid)

    def warnings():
        return [r for r in caplog.records if r.levelno == logging.WARNING]

    async def go():
        pub = store.publisher = Publisher(store, refuse_one)
        for send in (refuse_one, refuse_one, lambda eid, body: None, refuse_one):
            pub.send = send
            pub.refresh()
            await pub.task

    with caplog.at_level(logging.WARNING, logger="homebackup"):
        asyncio.run(go())
    assert set(sent) == set(store.entity_states()) - {bad}
    assert len(warnings()) == 2 and bad in warnings()[0].getMessage()


def test_a_hanging_core_delays_no_run_no_scheduler_check_and_no_api_request(store, caplog):
    """The fake Core holds every request until the test releases it: whatever finishes meanwhile did not wait."""
    release = threading.Event()
    started = threading.Event()

    def hang(eid, body):
        started.set()
        release.wait(10)
        raise TimeoutError("timed out")

    store.publisher = Publisher(store, hang)
    app = create_app(store=store)

    async def go():
        try:
            await Scheduler(store).tick()
            first = store.publisher.task
            assert not first.done()
            assert await asyncio.to_thread(started.wait, 5)
            run = await store.runner.execute("it5", "manual")
            assert run.status == "success" and store.history.get(run.id).status == "success"
            transport = httpx.ASGITransport(app=app)
            async with httpx.AsyncClient(transport=transport, base_url="http://localhost") as c:
                assert (await c.get("/api/v1/status")).status_code == 200
            assert not first.done() and store.publisher.task is first  # all of the above happened while Core hung
        finally:
            release.set()
        await store.publisher.task

    with caplog.at_level(logging.WARNING, logger="homebackup"):
        asyncio.run(go())
    assert any("timed out" in r.getMessage() for r in caplog.records if r.levelno == logging.WARNING)


# --- demo and docs (4.6, 4.7) ----------------------------------------------------------------
def test_demo_publishes_nothing_to_the_network(tmp_path, monkeypatch):
    from homebackup.store import Store

    def no_network(*a, **kw):
        raise AssertionError("network used")

    monkeypatch.setattr(ha, "_request", no_network)
    store = Store.demo(tmp_path, rsync_seconds=0, start_running=False)

    async def go():
        await store.runner.execute("it5", "manual")
        await Scheduler(store).tick()
        await store.publisher.task
    asyncio.run(go())


def test_the_documented_entity_ids_match_the_code():
    text = DOCS.read_text(encoding="utf-8")
    for item_id in ("it_1a2b3c4d", "Photos (Mum)"):
        for eid in entity_ids(item_id):
            assert eid in text, eid
    assert entities.SUFFIXES == ("last_result", "last_success", "next_run")


def test_a_refused_entity_never_hides_a_later_outage_and_a_bad_proxy_answer_is_not_unhandled(store, caplog):
    from http.client import BadStatusLine
    bad, mode = entity_ids("it5")[0], ["refused"]

    def send(eid, body):
        if mode[0] == "refused" and eid == bad:
            raise urllib.error.HTTPError("u", 405, "no", None, None)
        if mode[0] == "down":
            raise OSError("connection refused")
        if mode[0] == "garbled":
            raise BadStatusLine("garbled")

    async def go():
        pub = store.publisher = Publisher(store, send)
        for mode[0] in ("refused", "down", "garbled", "ok"):
            pub.refresh()
            await pub.task  # a pass that raised would raise here

    with caplog.at_level(logging.WARNING, logger="homebackup"):
        asyncio.run(go())
    texts = [r.getMessage() for r in caplog.records if r.levelno == logging.WARNING]
    assert len(texts) == 2 and "HTTP 405" in texts[0] and "connection refused" in texts[1]
