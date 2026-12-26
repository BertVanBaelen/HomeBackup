"""The `compress` item option: stored safely, only for eligible items, refused with a readable message otherwise."""

import shutil
from pathlib import Path

import pytest
import yaml

from homebackup.config import SCHEMA_VERSION
from homebackup.models import Item, Target
from homebackup.plans import compress_error
from homebackup.store import Store

FIXTURES = Path(__file__).parent / "fixtures"
CONFIG = "homebackup.yaml"


def item(**kw) -> Item:
    return Item(**{"id": "it1", "name": "docs", "source": "/share/docs", "target_id": "tg1", "target_path": "docs",
                   "schedule": "0 2 * * *", "compress": True, **kw})


def target(**kw) -> Target:
    return Target(**{"id": "tg1", "name": "usb", "kind": "drive", "filesystem": "ext4", "find_by": "label",
                     "ident": "X", "rsync_flags": "-a", "min_free_bytes": 0, **kw})


def body(**kw) -> dict:
    return {"name": "docs", "source": "/share/docs", "target_id": "tg2", "target_path": "docs",
            "schedule": "0 2 * * *", "compress": True, **kw}


# --- the configuration records the option ------------------------------------------------------
def test_a_released_file_loads_with_compress_off_and_is_not_rewritten(tmp_path):
    shutil.copyfile(FIXTURES / "homebackup-0.5.0.yaml", tmp_path / CONFIG)  # config version 1
    before = (tmp_path / CONFIG).read_bytes()
    store = Store.demo(tmp_path, rsync_seconds=0, start_running=False)
    assert store.reload_config().valid
    assert len(store.items) == 5 and all(i.compress is False for i in store.items.values())
    assert (tmp_path / CONFIG).read_bytes() == before
    store.save_settings(store.settings)  # a save is what rewrites it
    saved = yaml.safe_load((tmp_path / CONFIG).read_text(encoding="utf-8"))
    assert saved["version"] == SCHEMA_VERSION and all(i["compress"] is False for i in saved["items"])


def test_a_saved_file_is_stamped_and_keeps_compress(client, tmp_path):
    created = client.post("/api/v1/items", json=body()).json()
    saved = yaml.safe_load((tmp_path / CONFIG).read_text(encoding="utf-8"))
    assert saved["version"] == SCHEMA_VERSION
    assert next(i for i in saved["items"] if i["id"] == created["id"])["compress"] is True
    assert all(i["compress"] is False for i in saved["items"] if i["id"] != created["id"])


def test_an_item_without_the_key_saves_with_compress_off(client):
    plain = body()
    del plain["compress"]
    created = client.post("/api/v1/items", json=plain)
    assert created.status_code == 201 and created.json()["compress"] is False
    assert client.get(f"/api/v1/items/{created.json()['id']}").json()["compress"] is False


# --- eligibility ---------------------------------------------------------------------------------
def test_an_eligible_item_has_no_error():
    assert compress_error(item(), target()) is None


def test_the_four_refusals_in_order():
    assert compress_error(item(type="immich"), target()).model_dump() == {"code": "compress_type",
                                                                           "params": {"type": "immich"}}
    assert compress_error(item(delete=True), target()).code == "compress_delete"
    assert compress_error(item(id="a b"), target()).model_dump() == {
        "code": "compress_item_id", "params": {"id": "a b"}}
    assert compress_error(item(), target(filesystem="vfat")).model_dump() == {
        "code": "compress_vfat", "params": {"filesystem": "vfat", "target": "usb"}}
    # the first broken rule wins
    everything = item(type="immich", delete=True, id="a b")
    assert compress_error(everything, target(filesystem="vfat")).code == "compress_type"
    assert compress_error(item(delete=True, id="a b"), target(filesystem="vfat")).code == "compress_delete"
    assert compress_error(item(id="a b"), target(filesystem="vfat")).code == "compress_item_id"


@pytest.mark.parametrize("bad", ["a.b", "a/b", "a b", "a:b", "a\n", "x" * 65, "ä"])
def test_an_id_outside_the_charset_is_refused(bad):
    assert compress_error(item(id=bad), target()).code == "compress_item_id"


@pytest.mark.parametrize("good", ["it_1a2b3c4d", "A-b_9", "x" * 64])
def test_an_id_inside_the_charset_passes(good):
    assert compress_error(item(id=good), target()) is None


def test_an_unsaved_item_has_no_id_yet_and_is_not_refused_for_it():
    assert compress_error(item(id=""), target()) is None


def test_only_a_drive_can_be_vfat():
    assert compress_error(item(), target(filesystem="exfat")) is None
    assert compress_error(item(), target(filesystem="auto")) is None
    assert compress_error(item(), target(kind="share", filesystem=None, protocol="smb", host="nas", share="b")) is None


def test_with_compress_off_nothing_is_refused():
    assert compress_error(item(compress=False, type="immich", delete=True, id="a b"), target(filesystem="vfat")) is None


# --- the API refuses and changes nothing -------------------------------------------------------------
def refused(resp, code, **params):
    assert resp.status_code == 422, resp.text
    assert resp.json()["detail"] == {"code": code, "params": params}


def test_a_typed_item_is_refused_and_the_file_is_untouched(client, store, tmp_path):
    before = (tmp_path / CONFIG).read_bytes()
    n = len(store.items)
    refused(client.post("/api/v1/items", json=body(type="immich", immich_mode="full")), "compress_type", type="immich")
    assert (tmp_path / CONFIG).read_bytes() == before and len(store.items) == n


def test_a_mirror_delete_item_is_refused_and_the_file_is_untouched(client, store, tmp_path):
    before = (tmp_path / CONFIG).read_bytes()
    n = len(store.items)
    refused(client.post("/api/v1/items", json=body(delete=True)), "compress_delete")
    assert (tmp_path / CONFIG).read_bytes() == before and len(store.items) == n


def make_vfat_target(client) -> str:
    t = client.post("/api/v1/targets", json={"name": "old-stick", "kind": "drive", "filesystem": "vfat",
                                             "find_by": "label", "ident": "OLD", "rsync_flags": "-rt",
                                             "min_free_bytes": 0})
    assert t.status_code == 201
    return t.json()["id"]


def test_a_vfat_target_is_refused_and_the_file_is_untouched(client, tmp_path):
    vfat = make_vfat_target(client)
    before = (tmp_path / CONFIG).read_bytes()
    refused(client.post("/api/v1/items", json=body(target_id=vfat)), "compress_vfat", filesystem="vfat",
            target="old-stick")
    assert (tmp_path / CONFIG).read_bytes() == before


def test_put_is_refused_the_same_way_and_the_file_is_untouched(client, store, tmp_path):
    vfat = make_vfat_target(client)
    before = (tmp_path / CONFIG).read_bytes()
    it5 = client.get("/api/v1/items/it5").json()
    refused(client.put("/api/v1/items/it5", json={**it5, "compress": True, "type": "immich"}), "compress_type",
            type="immich")
    refused(client.put("/api/v1/items/it5", json={**it5, "compress": True, "delete": True}), "compress_delete")
    refused(client.put("/api/v1/items/it5", json={**it5, "compress": True, "target_id": vfat}), "compress_vfat",
            filesystem="vfat", target="old-stick")
    assert (tmp_path / CONFIG).read_bytes() == before and store.items["it5"].compress is False


def test_put_checks_the_id_the_item_will_keep(client, store):
    """The id in the body is ignored on PUT: the stored id is what must be a safe file name."""
    # as a hand edit could leave it (a copy: the demo's Item objects are shared between tests)
    store.cfg.config.items[0] = store.cfg.config.items[0].model_copy(update={"id": "bad id"})
    ok = client.get("/api/v1/items/it2").json()
    assert client.put("/api/v1/items/it2", json={**ok, "id": "ignored id", "compress": True}).status_code == 200
    refused(client.put("/api/v1/items/bad id", json=body(id="it_ok")), "compress_item_id", id="bad id")


def test_an_eligible_item_saves_updates_and_turns_compress_off(client, tmp_path):
    created = client.post("/api/v1/items", json=body())
    assert created.status_code == 201 and created.json()["compress"] is True
    put = client.put(f"/api/v1/items/{created.json()['id']}",
                     json={**created.json(), "compress": False, "delete": True})
    assert put.status_code == 200 and put.json()["compress"] is False  # no refusal once the option is off


# --- the editor's live check -----------------------------------------------------------------------------
def checks(client, **kw) -> list[dict]:
    r = client.post("/api/v1/items/check", json=body(**kw))
    assert r.status_code == 200
    return r.json()["checks"]


def test_check_reports_the_refusal_as_an_error(client):
    found = [c for c in checks(client, type="immich", immich_mode="full") if c["message"]["code"] == "compress_type"]
    assert found == [{"level": "error", "message": {"code": "compress_type", "params": {"type": "immich"}}}]
    assert [c["level"] for c in checks(client, delete=True) if c["message"]["code"] == "compress_delete"] == ["error"]


def test_check_warns_about_media_and_backup_but_the_item_still_saves(client):
    for source in ("/media/photos", "/media", "/backup"):
        found = [c for c in checks(client, source=source) if c["message"]["code"] == "compress_media"]
        assert found == [{"level": "warning", "message": {"code": "compress_media", "params": {}}}], source
        assert not [c for c in checks(client, source=source) if c["message"]["code"] == "compress_type"]
    assert client.post("/api/v1/items", json=body(source="/media/photos")).status_code == 201


def test_check_is_quiet_when_there_is_nothing_to_say(client):
    codes = {c["message"]["code"] for c in checks(client)}  # /share source: no media warning, eligible
    assert not {c for c in codes if c.startswith("compress_")}
    codes = {c["message"]["code"] for c in checks(client, source="/media/photos", compress=False, delete=True,
                                                  type="immich", immich_mode="full")}
    assert not {c for c in codes if c.startswith("compress_")}
    assert "compress_media" not in {c["message"]["code"] for c in checks(client, source="/mediafiles")}
