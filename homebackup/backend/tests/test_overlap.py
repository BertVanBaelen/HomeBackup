import asyncio

import pytest
from test_cloud_target import BOX, R2, target

from homebackup import cloud
from homebackup.models import Item
from homebackup.overlap import Dest, footprint


def add(store, **kw) -> Item:
    base = {"id": "x1", "name": "extra", "type": "rsync", "source": "/media/music", "target_id": "tg3",
            "target_path": "music", "schedule": "0 1 * * *"}
    item = Item(**{**base, **kw})
    store.cfg.config.items.append(item)
    return item


def codes(store, item):
    return [(c.level, c.message.code) for c in store.check_item(item).checks if c.message.code.startswith("overlap")]


def test_two_plain_copies_into_the_same_folder_only_warn(store):
    extra = add(store, source="/media/other")
    assert codes(store, extra) == [("warning", "overlap_shared")]


def test_same_source_type_and_folder_is_a_duplicate(store):
    extra = add(store)
    assert codes(store, extra) == [("warning", "overlap_duplicate")]


def test_my_delete_into_a_related_folder_is_an_error_and_names_the_other(store):
    extra = add(store, delete=True, target_path="music/classical")
    found = store.check_item(extra).checks
    hit = next(c for c in found if c.message.code == "overlap_delete")
    assert hit.level == "error" and hit.message.params["item"] == "music-to-nas"


def test_the_other_item_deleting_is_only_a_warning(store):
    store.cfg.config.items[1] = store.items["it2"].model_copy(update={"delete": True})
    assert codes(store, add(store)) == [("warning", "overlap_deleted_by")]


def test_disabled_items_do_not_count(store):
    store.cfg.config.items[1] = store.items["it2"].model_copy(update={"enabled": False})
    assert codes(store, add(store, delete=True)) == []


def test_siblings_and_other_targets_do_not_overlap(store):
    assert codes(store, add(store, delete=True, target_path="music2")) == []
    assert codes(store, add(store, delete=True, target_id="tg2")) == []


def test_names_compare_case_insensitively_on_smb_but_not_on_ext4(store):
    assert codes(store, add(store, delete=True, target_path="MUSIC")) == [("error", "overlap_delete")]
    tg = store.targets["tg3"].model_copy(update={"kind": "share", "protocol": "nfs"})
    store.cfg.config.targets[2] = tg
    assert codes(store, add(store, delete=True, target_path="MUSIC")) == []


def test_immich_destination_is_read_from_the_real_plan(store):
    extra = add(store, source="/media/other", target_id="tg1", target_path="immich/backups", delete=True)
    assert ("error", "overlap_delete") in codes(store, extra)


def test_a_run_of_a_deleting_item_is_blocked_before_anything_is_mounted(store):
    extra = add(store, delete=True, target_path="music/classical")
    r = asyncio.run(store.runner.execute(extra.id, "manual"))
    assert r.status == "failure" and r.message.code == "overlap_delete"
    assert not store.exec.calls or store.exec.calls[-1][0] == "umount"
    assert not any(c[0] == "rsync" for c in store.exec.calls)


def test_a_run_with_only_a_warning_goes_ahead(store):
    extra = add(store, source="/media/other")
    r = asyncio.run(store.runner.execute(extra.id, "manual"))
    assert r.status in ("success", "warning") and any(c[0] == "rsync" for c in store.exec.calls)


def test_plan_preview_notes_carry_levels(store):
    extra = add(store, delete=True, target_path="music")
    notes = store.plan_for(extra, notes=True).notes
    assert any(n.level == "error" and n.message.code == "overlap_delete" for n in notes)


# --- cloud targets: judged by where they point, not by target id ------------------------------------
def cloud_item(store, id: str, base: dict = R2, path: str = "docs", source: str = "/share/documents",
               **target_fields) -> Item:
    """An item on a cloud target of its own."""
    t = target(base, id=f"tg_{id}", **target_fields)
    store.cfg.config.targets.append(t)
    return add(store, id=id, name=id, target_id=t.id, target_path=path, source=source)


@pytest.mark.parametrize("path,source,code", [
    ("docs", "/share/documents", "overlap_duplicate"),
    ("docs", "/share/other", "overlap_shared"),
    ("docs/old", "/share/documents", "overlap_shared"),
])
def test_two_targets_on_one_bucket(store, path, source, code):
    first = cloud_item(store, "first")
    second = cloud_item(store, "second", path=path, source=source)
    assert codes(store, first) == codes(store, second) == [("warning", code)]  # as parent and as child


@pytest.mark.parametrize("path,target_fields", [
    ("docs", {"account_id": "f" * 32}),
    ("docs", {"jurisdiction": "eu"}),
    ("docs", {"bucket": "other-bucket"}),
    ("Docs", {}),
    ("docs2", {}),
])
def test_other_cloud_places_do_not_overlap(store, path, target_fields):
    first = cloud_item(store, "first")
    second = cloud_item(store, "second", path=path, **target_fields)
    assert codes(store, first) == codes(store, second) == []


def test_a_storage_box_base_folder_and_prefix_make_one_path(store):
    first = cloud_item(store, "first", BOX, "b/c", folder="a")
    second = cloud_item(store, "second", BOX, "c", folder="a/b")
    assert codes(store, first) == codes(store, second) == [("warning", "overlap_duplicate")]
    assert codes(store, cloud_item(store, "third", BOX, "b/c", folder="a", host="u9.your-storagebox.de")) == []


def test_a_cloud_and_a_share_target_never_overlap(store):
    extra = cloud_item(store, "extra", path="music", source="/media/music")  # as music-to-nas on the share
    assert codes(store, extra) == codes(store, store.items["it2"]) == []


def test_a_cloud_footprint_is_the_place_and_the_prefix_without_a_plan(store, monkeypatch):
    extra = cloud_item(store, "extra", path="./Docs//x/")
    monkeypatch.setattr(store, "plan_for", lambda *a: pytest.fail("no plan is read"))
    t = store.targets[extra.target_id]
    assert footprint(store, extra, t) == [Dest((cloud.address(t), "my-bucket-1", "Docs", "x"), False)]


def test_check_item_shows_no_free_space_for_a_cloud_target(store):
    extra = cloud_item(store, "extra")
    store.last_free[extra.target_id] = 10**12  # it was a share before
    assert "free_space" not in [c.message.code for c in store.check_item(extra).checks]
