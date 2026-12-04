import asyncio

from homebackup.models import Item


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
