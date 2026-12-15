"""What a run left on the target: `RunSummary.stored_bytes`, and `ItemView.stored` (the Dashboard line) made from it."""

import asyncio
import os

import pytest
from helpers import load_approved

from homebackup.models import Stored
from homebackup.system import parse_stats

HA_CONFIG, IMMICH_FULL, IMMICH_RECENT = "it5", "it3", "it4"
GB = 1024**3
ARCHIVE = len(b"FAKE-TAR-ZST")  # what the fake tar writes
posix = pytest.mark.skipif(os.name == "nt", reason="POSIX file semantics")


def run(store, item_id, trigger="manual"):
    return asyncio.run(store.runner.execute(item_id, trigger))


def view(store, item_id):
    return next(v for v in store.item_views() if v.id == item_id)


def rsync_ends_with(store, code):
    """rsync prints its statistics and then ends with `code`, as the real one does for 23 and 24."""
    real = store.exec

    async def fake(argv, on_line, stdout_to=None):
        result = await real(argv, on_line, stdout_to)
        return code if argv[0] == "rsync" else result

    store.exec = fake


def compressed(store):
    store.cfg.config.items[4] = store.items[HA_CONFIG].model_copy(update={"compress": True})


def test_stats_total_is_rsyncs_total_file_size_not_the_transferred_part():
    lines = ["Number of regular files transferred: 2", "Total file size: 5,368,709,120 bytes",
             "Total transferred file size: 15,676,334 bytes"]
    assert parse_stats(lines) == {"files": 2, "total": 5368709120, "bytes": 15676334}
    assert parse_stats(lines[2:]) == {"bytes": 15676334}


def test_an_rsync_run_records_what_it_synchronised(store):
    store.exec.rsync_total = 7 * GB
    r = run(store, HA_CONFIG)
    assert r.status == "success" and r.stored_bytes == 7 * GB
    assert store.history.get(r.id).stored_bytes == 7 * GB
    assert view(store, HA_CONFIG).stored == Stored(kind="synced", bytes=7 * GB, source_bytes=None, at=r.started)


def test_immich_full_sums_its_rsync_steps(store):
    store.exec.rsync_total = 2 * GB
    r = run(store, IMMICH_FULL)
    assert r.status in ("success", "warning") and sum(c[0] == "rsync" for c in store.exec.calls) == 2
    assert r.stored_bytes == 4 * GB and view(store, IMMICH_FULL).stored.kind == "synced"


def test_immich_recent_records_nothing(store):
    r = run(store, IMMICH_RECENT)
    assert r.status in ("success", "warning") and r.stored_bytes is None
    assert view(store, IMMICH_RECENT).stored is None


def test_a_dry_run_records_nothing_and_the_earlier_figure_stays(store):
    store.exec.rsync_total = 7 * GB
    good = run(store, HA_CONFIG)
    store.exec.rsync_total = 9 * GB  # the dry run reports statistics too
    dry = run(store, HA_CONFIG, "dry_run")
    assert dry.status == "success" and dry.stored_bytes is None
    assert view(store, HA_CONFIG).stored == Stored(kind="synced", bytes=7 * GB, source_bytes=None, at=good.started)


def test_a_warning_counts_as_good(store):
    store.exec.rsync_total = 7 * GB
    rsync_ends_with(store, 24)
    r = run(store, HA_CONFIG)
    assert r.status == "warning" and r.stored_bytes == 7 * GB
    assert view(store, HA_CONFIG).stored.at == r.started


def test_a_failed_run_records_nothing_and_the_view_keeps_the_good_figure(store):
    store.exec.rsync_total = 7 * GB
    good = run(store, HA_CONFIG)
    store.exec.rsync_total = 9 * GB
    rsync_ends_with(store, 11)
    bad = run(store, HA_CONFIG)
    assert bad.status == "failure" and bad.stored_bytes is None
    v = view(store, HA_CONFIG)
    assert v.last_run.status == "failure"
    assert v.stored == Stored(kind="synced", bytes=7 * GB, source_bytes=None, at=good.started)


def test_a_user_type_records_nothing(store, tmp_path):
    d = tmp_path / "ut" / "mine"  # a type of the user's own may copy anything, so its totals say nothing about the target
    d.mkdir(parents=True)
    (d / "type.json").write_text('{"id": "mine", "name": "Mine"}')
    (d / "plan.py").write_text(
        "def steps(item, ctx):\n    return [{'title': 'copy', 'argv': ['rsync', *ctx['rsync_flags'].split(), '--stats',"
        " item['source'] + '/', ctx['mount'] + '/mine/']}]\n")
    store.types = {**store.types, **load_approved(tmp_path / "ut")}
    store.cfg.config.items[4] = store.items[HA_CONFIG].model_copy(update={"type": "mine"})
    r = run(store, HA_CONFIG)
    assert r.status == "success" and sum(c[0] == "rsync" for c in store.exec.calls) == 1
    assert any("Total file size" in line for st in r.steps for line in st.output)  # the run did see a total
    assert r.stored_bytes is None and view(store, HA_CONFIG).stored is None


@posix
def test_a_compressed_run_records_the_archive_and_the_source_size(store):
    compressed(store)
    r = run(store, HA_CONFIG)
    assert r.status == "success" and r.files is None and r.stored_bytes == r.bytes == ARCHIVE
    assert view(store, HA_CONFIG).stored == Stored(kind="archive", bytes=ARCHIVE, source_bytes=10240, at=r.started)


@posix
def test_a_failed_archive_run_leaves_the_earlier_figure(store):
    compressed(store)
    good = run(store, HA_CONFIG)
    store.exec.on_call = lambda argv: 2 if argv[0] == "tar" and "-c" in argv else None
    bad = run(store, HA_CONFIG)
    assert bad.status == "failure" and bad.stored_bytes is None
    assert view(store, HA_CONFIG).stored == Stored(kind="archive", bytes=ARCHIVE, source_bytes=10240, at=good.started)


def test_a_run_saved_before_this_version_loads_without_the_figure(store):
    r = run(store, HA_CONFIG)
    store.history.con.execute("update runs set data = json_remove(data, '$.stored_bytes') where id = ?", (r.id,))
    assert "stored_bytes" not in store.history.con.execute("select data from runs where id = ?", (r.id,)).fetchone()[0]
    assert store.history.get(r.id).stored_bytes is None
    assert view(store, HA_CONFIG).stored is None


def test_the_items_api_carries_stored(client):
    items = {i["name"]: i for i in client.get("/api/v1/items").json()}
    hb = items["ha-backups"]
    assert hb["stored"]["kind"] == "synced" and hb["stored"]["bytes"] > 0 and hb["stored"]["source_bytes"] is None
    assert hb["stored"]["at"] == hb["last_success"]
    assert items["immich-recent"]["stored"] is None
