"""The restore endpoints: what a client may start, and what it is refused."""

import os
import re
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta

import pytest
from helpers import backed_up

from homebackup import restore
from homebackup import store as store_module
from homebackup.models import Item, RestoreItem, RestoreSpace, RunDetail
from homebackup.store import Refused

TG = "tg3"  # an SMB share
URL = f"/api/v1/targets/{TG}/restore"
GIB = 1024**3


@pytest.fixture
def s(store):
    """Items a, b and c on the share, each with a good backup and a source folder."""
    store.cfg.config.items = []
    for item_id in "abc":
        add(store, item_id)
    return store


def add(s, item_id, good=True):
    s.cfg.config.items.append(Item(id=item_id, name=f"n-{item_id}", source=f"/share/{item_id}", target_id=TG,
                                   target_path=f"docs/{item_id}", schedule="0 1 * * *"))
    if good:
        backed_up(s, item_id, started=s.clock() - timedelta(days=1))
    (s.sources["/share"] / item_id).mkdir(parents=True)


def row(item_id, status="success", **kw) -> RestoreItem:
    return RestoreItem(item_id=item_id, name=f"n-{item_id}", source=f"/share/{item_id}", archive=False,
                       status=status, **{"ticked": True} | kw)


def dry(s, *rows, **kw) -> str:
    """The record a finished dry run leaves; a str stands for an item that succeeded."""
    run = RunDetail(**{"id": f"restore-{uuid.uuid4().hex[:8]}", "item_id": TG, "kind": "restore", "trigger": "dry_run",
                       "status": "success", "started": s.clock() - timedelta(seconds=1),
                       "restore": [row(r) if isinstance(r, str) else r for r in rows]} | kw)
    s.history.save(run)
    return run.id


def start(client, dry_run_id, *ids, url=URL):
    return client.post(url, json={"dry_run_id": dry_run_id, "item_ids": list(ids)})


def refused(response) -> str:
    assert response.status_code == 409, response.text
    return response.json()["detail"]["code"]


def record(client, run_id) -> dict:
    return client.get(f"/api/v1/runs/{run_id}").json()["run"]


def finished(client, run_id) -> dict:
    end = time.time() + 10
    while (r := record(client, run_id))["status"] == "running":
        assert time.time() < end, "the restore did not finish"
        time.sleep(0.02)
    return r


def test_the_list_mounts_nothing(client, s):
    add(s, "new", good=False)
    s.exec.calls.clear()
    rows = client.get(URL).json()
    assert [(r["item_id"], r["message"] and r["message"]["code"]) for r in rows] == [
        ("a", None), ("b", None), ("c", None), ("new", "restore_never_backed_up")]
    assert s.exec.calls == []


def test_an_unknown_target_is_404(client, s):
    url = "/api/v1/targets/nope/restore"
    assert client.get(url).status_code == 404
    assert client.post(url + "/dry-run").status_code == 404
    assert start(client, dry(s, "a"), "a", url=url).status_code == 404


def test_a_dry_run_covers_every_item_that_can_be_restored(client, s):
    add(s, "new", good=False)
    response = client.post(URL + "/dry-run")
    assert response.status_code == 200, response.text
    run_id = response.json()["run_id"]
    assert re.fullmatch(r"restore-\d{14}-[0-9a-f]{4}", run_id)
    r = finished(client, run_id)
    assert (r["kind"], r["trigger"], r["item_id"], r["dry_run_id"]) == ("restore", "dry_run", TG, None)
    assert [x["item_id"] for x in r["restore"]] == ["a", "b", "c"]


def test_a_dry_run_with_nothing_to_restore_is_refused(client, s):
    assert refused(client.post("/api/v1/targets/tg2/restore/dry-run")) == "restore_needs_dry_run"
    assert s.history.newest_restore("tg2") is None and not s.runner.restores


@pytest.mark.parametrize("make", [
    lambda s: "nope",
    lambda s: backed_up(s, "a", trigger="dry_run").id,
    lambda s: dry(s, "a", item_id="tg2"),
    lambda s: dry(s, "a", status="running"),
    lambda s: dry(s, "a", trigger="manual"),
    lambda s: dry(s, row("a", "failure"), row("b", None), status="failure"),
], ids=["unknown", "of a backup", "of another target", "still running", "a restore", "no usable item"])
def test_what_is_not_a_usable_dry_run(client, s, make):
    assert refused(start(client, make(s), "a")) == "restore_needs_dry_run"
    assert not s.runner.restores


@pytest.mark.parametrize("ids", [[], ["x"], ["b"], ["c"], ["a", "b"], ["a", "x"]],
                         ids=["none", "not covered", "failed", "not reached", "with a failed one", "with an unknown one"])
def test_only_items_that_the_dry_run_got_through(client, s, ids):
    run_id = dry(s, row("a"), row("b", "failure"), row("c", None), status="failure")
    assert refused(start(client, run_id, *ids)) == "restore_needs_dry_run"
    assert s.history.newest_restore(TG).id == run_id and not s.runner.restores


def test_only_the_newest_restore_record_of_the_target_counts(client, s):
    old = dry(s, "a", started=s.clock() - timedelta(minutes=5))
    new = dry(s, "a")
    assert refused(start(client, old, "a")) == "restore_needs_dry_run"
    assert start(client, new, "a").status_code == 200


def test_a_subset_with_an_unticked_item_and_a_warning(client, s):
    run_id = dry(s, row("a", ticked=False), row("b", "warning", create=3, bytes=9), row("c"), status="warning")
    response = start(client, run_id, "a", "b")
    assert response.status_code == 200, response.text
    r = finished(client, response.json()["run_id"])
    assert (r["kind"], r["trigger"], r["dry_run_id"]) == ("restore", "manual", run_id)
    assert [x["item_id"] for x in r["restore"]] == ["a", "b"]


def test_items_that_fit_alone_but_not_together(client, s):
    def needs(item_id):
        space = RestoreSpace(folder="destination", path=f"/share/{item_id}", fs=1, need=6 * GIB, free=10 * GIB)
        return row(item_id, space=[space])

    run_id = dry(s, needs("a"), needs("b"))
    response = start(client, run_id, "a", "b")
    assert refused(response) == "restore_no_space"
    assert response.json()["detail"]["params"] == {"path": "/share/a", "free": 10 * GIB, "min": 12 * GIB + 12 * GIB // 10}
    assert s.history.newest_restore(TG).id == run_id and not s.runner.restores
    assert start(client, run_id, "a").status_code == 200


def test_only_the_largest_staging_folder_counts(client, s):
    def needs(item_id, staging):
        return row(item_id, space=[
            RestoreSpace(folder=f, path=f"/{f}/{item_id}", fs=1, need=n * GIB, free=20 * GIB)
            for f, n in (("destination", 2), ("staging", staging))])

    # a and c: 2 + 2 + 9 GiB plus 10 % fits in the 20 GiB, where 2 + 2 + 9 + 9 would not
    run_id = dry(s, needs("a", 9), needs("b", 15), needs("c", 9))
    response = start(client, run_id, "a", "b")
    assert refused(response) == "restore_no_space"
    assert response.json()["detail"]["params"]["min"] == 19 * GIB + 19 * GIB // 10
    assert start(client, run_id, "a", "c").status_code == 200


def test_a_restore_waits_for_a_backup_and_only_one_is_started(client, s):
    s.exec.rsync_seconds = 60
    client.post("/api/v1/items/a/run")
    end = time.time() + 10
    while not (backup := s.runner.current):
        assert time.time() < end
        time.sleep(0.02)
    run_id = dry(s, row("a", create=1, files=1, bytes=1), "b")
    response = start(client, run_id, "a", "b")
    assert response.status_code == 200, response.text
    waiting = response.json()["run_id"]

    def untouched(r):
        return [(x["status"], x["create"], x["files"], x["bytes"]) for x in r["restore"]] == [(None,) * 4] * 2

    r = record(client, waiting)
    assert r["status"] == "running" and r["message"]["code"] == "restore_waiting" and untouched(r)
    again = start(client, run_id, "a", "b")  # a second press, or a second tab
    assert refused(again) == "target_busy" and again.json()["detail"]["params"] == {"target": "nas-backup"}
    assert refused(client.post(URL + "/dry-run")) == "target_busy"
    assert list(s.runner.restores) == [waiting]

    assert client.post(f"/api/v1/runs/{waiting}/cancel").status_code == 202
    r = record(client, waiting)  # nothing was restored, so no item may say it was
    assert (r["status"], r["message"]["code"]) == ("failure", "cancelled") and untouched(r)
    assert refused(start(client, run_id, "a", "b")) == "restore_needs_dry_run"  # one dry run, at most one restore

    queued = client.post(URL + "/dry-run").json()["run_id"]
    assert refused(start(client, queued, "a")) == "restore_needs_dry_run"
    client.post(f"/api/v1/runs/{queued}/cancel")
    client.post(f"/api/v1/runs/{backup.id}/cancel")


def test_two_presses_at_the_same_moment_start_one(s, monkeypatch):
    look = store_module.restorable
    monkeypatch.setattr(store_module, "restorable", lambda *a: time.sleep(0.2) or look(*a))  # both are inside

    def press(_):
        try:
            return s.start_restore(TG) and "started"
        except Refused as e:
            return e.message.code

    with ThreadPoolExecutor(2) as pool:
        assert sorted(pool.map(press, range(2))) == ["started", "target_busy"]


def test_runs_names_the_newest_good_run_of_each_item(client, s):
    a, now = s.history.newest("a", good=True).id, s.clock()
    warned = backed_up(s, "b", status="warning", started=now - timedelta(hours=2))
    backed_up(s, "b", status="failure", started=now - timedelta(hours=1))
    backed_up(s, "b", trigger="dry_run", started=now)
    dry(s, "b")
    s.cfg.config.items = [i for i in s.cfg.config.items if i.id != "c"]  # c is deleted: its runs stay
    page = client.get("/api/v1/runs", params={"status": "failure", "limit": 1}).json()
    assert sorted(page["restorable"]) == sorted([a, warned.id])


@pytest.mark.skipif(os.name == "nt", reason="POSIX file semantics")
def test_a_dry_run_and_then_the_restore(client, s, monkeypatch):
    monkeypatch.setattr(restore, "_measure", lambda path: (1, 10**15))
    for item_id in "abc":
        (s.mount_root / TG / "docs" / item_id).mkdir(parents=True)
    dry_run_id = client.post(URL + "/dry-run").json()["run_id"]
    r = finished(client, dry_run_id)
    assert r["status"] == "success" and [x["status"] for x in r["restore"]] == ["success"] * 3
    response = start(client, dry_run_id, "b")
    assert response.status_code == 200, response.text
    r = finished(client, response.json()["run_id"])
    assert r["status"] == "success", r
    assert [(x["item_id"], x["status"], x["copy_started"]) for x in r["restore"]] == [("b", "success", True)]
    assert refused(start(client, dry_run_id, "b")) == "restore_needs_dry_run"
