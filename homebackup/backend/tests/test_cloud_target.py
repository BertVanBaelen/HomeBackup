"""Cloud targets: validation, derived addresses, item rules and the config version guard (add-cloud-targets 3.1-3.3)."""

import asyncio
from pathlib import Path

import pytest
import yaml
from helpers import load_approved
from pydantic import ValidationError

from homebackup import cloud
from homebackup.fixtures import TARGETS
from homebackup.models import Item, Message, Target, TargetIn
from homebackup.plans import build_plan
from homebackup.store import Refused, Store

ACCOUNT = "0123456789abcdef" * 2
R2 = {"name": "r2", "kind": "cloud", "provider": "cloudflare", "account_id": ACCOUNT, "bucket": "my-bucket-1",
      "username": "0f1e2d3c4b5a69788796a5b4c3d2e1f0"}
BOX = {"name": "box", "kind": "cloud", "provider": "hetzner_storagebox", "host": "u123456.your-storagebox.de",
       "username": "u123456", "host_key": "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIExample", "folder": "homebackup"}
DRIVE = {"name": "usb", "kind": "drive", "find_by": "label", "ident": "X", "rsync_flags": "-rt", "min_free_bytes": 0}
SHARE = {"name": "nas", "kind": "share", "protocol": "smb", "host": "nas", "share": "b", "username": "u",
         "rsync_flags": "-rt", "min_free_bytes": 0}


def target(base: dict, **fields) -> Target:
    return Target(**{**base, **fields})


@pytest.mark.parametrize("base,fields", [
    (R2, {}), (R2, {"bucket": "abc"}), (R2, {"bucket": "a" * 63}), (R2, {"jurisdiction": "eu"}),
    (BOX, {}), (BOX, {"host": "u123456-sub1.your-storagebox.de", "username": "u123456-sub1"}),
    (BOX, {"host_key": "ecdsa-sha2-nistp256 AAAAE2VjZHNhLXNoYTItbmlzdHAyNTY"}),
    (BOX, {"host_key": "ssh-rsa AAAAB3NzaC1yc2E=="}), (BOX, {"folder": "back ups/ha"}),
])
def test_accepted_targets(base, fields):
    assert cloud.target_error(target(base, **fields)) is None


@pytest.mark.parametrize("base,field,value,code", [
    (R2, "provider", None, "cloud_provider"),
    *[(R2, "account_id", v, "cloud_account")
      for v in (None, ACCOUNT[:31], ACCOUNT.upper(), ACCOUNT + "\n", "x/../y")],
    *[(R2, "bucket", v, "cloud_bucket")
      for v in (None, "ab", "-ab", "abc-", "Ab", "a_b", "a.b", "a/b", "a" * 64, "abc\n")],
    *[(R2, "username", v, "cloud_key_id") for v in (None, "", "AK ID", "AKID\n", "AK=ID")],
    *[(BOX, "host", v, "cloud_host")
      for v in (None, "192.168.1.2", "localhost", "supervisor", "nas.local", "u1.your-storagebox.de.evil.com",
                "evil.com/u1.your-storagebox.de", "u1.your-storagebox.de:22", "u1.your-storagebox.de\n",
                "U1.your-storagebox.de")],
    *[(BOX, "username", v, "cloud_user") for v in (None, "root", "u1 x", "u1\n")],
    *[(BOX, "host_key", v, "cloud_host_key")
      for v in (None, "", "ssh-ed25519 AAAA\nssh-rsa AAAA", "ssh-ed25519 AAAA\n",
                "u1.your-storagebox.de ssh-ed25519 AAAA", "ssh-dss AAAA")],
    *[(BOX, "folder", v, "cloud_folder") for v in (None, "", "/abs", "a/", "a//b", ".", "..", "a/../b", "a\nb")],
])
def test_refused_targets(base, field, value, code):
    assert cloud.target_error(target(base, **{field: value})) == Message(code=code)


@pytest.mark.parametrize("secret,ok", [
    ("x" * 16, True), ("A1/+=_-z" * 4, True), ("x" * 128, True),
    ("", False), ("x" * 15, False), ("x" * 129, False), ("x" * 16 + "\n", False), ("a secret with spaces", False),
])
def test_r2_secret(secret, ok):
    assert cloud.secret_error(target(R2), secret) == (None if ok else Message(code="cloud_secret"))


@pytest.mark.parametrize("secret,ok", [
    ("p", True), ('-pä ss"% wörd', True),
    ("", False), ("a\nb", False), ("a\x00b", False), ("tab\t", False), ("del\x7f", False), ("half\ud800", False),
])
def test_storage_box_password(secret, ok):
    assert cloud.secret_error(target(BOX), secret) == (None if ok else Message(code="cloud_secret"))


def test_a_drive_and_a_share_have_no_cloud_rules():
    for t in TARGETS:
        assert cloud.target_error(t) is None and cloud.secret_error(t, "any\nthing") is None


@pytest.mark.parametrize("jurisdiction,infix", [(None, ""), ("default", ""), ("eu", ".eu"), ("fedramp", ".fedramp")])
def test_r2_endpoint_is_derived(jurisdiction, infix):
    t = target(R2, jurisdiction=jurisdiction)
    assert cloud.address(t) == f"{ACCOUNT}{infix}.r2.cloudflarestorage.com"


def test_place_remote_path_and_budget():
    r2, box = target(R2), target(BOX, folder="back ups/ha", budget_hours=12)
    assert cloud.place(r2) == (cloud.address(r2), "my-bucket-1")
    assert cloud.place(box) == ("u123456.your-storagebox.de", "back ups", "ha")
    assert cloud.remote_path(r2) == "hb:my-bucket-1"
    assert cloud.remote_path(box, "docs/x") == "hb:back ups/ha/docs/x"
    assert (cloud.budget(r2), cloud.budget(box)) == (6, 12)


@pytest.mark.parametrize("hours", [0, 169])
def test_budget_bounds(hours):
    with pytest.raises(ValidationError):
        target(R2, budget_hours=hours)


def item(target_id: str = "tg", **fields) -> Item:
    return Item(**{"name": "docs", "source": "/share/documents", "target_id": target_id, "target_path": "docs",
                   "schedule": "0 4 * * *", **fields})


@pytest.mark.parametrize("path,prefix", [("docs", "docs"), ("./docs//x/", "docs/x"), ("/docs/", "docs"), ("/", ""),
                                         (".", "")])
def test_prefix(path, prefix):
    assert cloud.prefix(item(target_path=path)) == prefix


@pytest.mark.parametrize("path", ["a/../..", "..", "../x", "a/..", "a\\..\\.."])
def test_a_target_path_never_climbs(path):
    with pytest.raises(ValidationError):  # cloud.prefix relies on it: normpath("a/../..") is ".."
        item(target_path=path)


# --- items on a cloud target ------------------------------------------------------------------
@pytest.mark.parametrize("fields,code,params", [
    ({"delete": True}, "cloud_delete", {}),
    ({"compress": True}, "cloud_compress", {}),
    ({"type": "immich"}, "cloud_type", {"type": "immich"}),
    ({"type": "copy-excluding"}, "cloud_type", {"type": "copy-excluding"}),
    ({"target_path": "/"}, "cloud_path", {}),
    ({"target_path": "."}, "cloud_path", {}),
    ({"target_path": "docs\n"}, "cloud_path", {}),
    ({"target_path": "a\x7f/b"}, "cloud_path", {}),
    # the order in which they are named
    ({"type": "immich", "delete": True, "compress": True, "target_path": "/"}, "cloud_type", {"type": "immich"}),
    ({"delete": True, "compress": True, "target_path": "/"}, "cloud_delete", {}),
    ({"compress": True, "target_path": "/"}, "cloud_compress", {}),
])
def test_items_a_cloud_target_refuses(store, client, fields, code, params):
    store.types = store.types | load_approved(Path(__file__).parent / "fixtures" / "types")
    box = asyncio.run(store.save_target(TargetIn(**BOX)))
    refused, want = item(box.id, **fields), Message(code=code, params=params)
    before = store.cfg.path.read_bytes()

    with pytest.raises(Refused) as e:
        store.save_item(refused)
    assert e.value.message == want
    r = client.post("/api/v1/items", json=refused.model_dump())
    assert r.status_code == 422 and r.json()["detail"] == {"code": code, "params": params}
    errors = [c.message for c in store.check_item(refused).checks if c.level == "error"]
    assert errors.count(want) == 1
    assert store.plan_for(refused).error == want
    plan = build_plan(refused, box, store.types, store.mount_root, "/x")
    assert plan.error == want and plan.steps == []
    assert store.cfg.path.read_bytes() == before


def test_a_plain_item_on_a_cloud_target_is_saved(store):
    box = asyncio.run(store.save_target(TargetIn(**BOX)))
    saved = store.save_item(item(box.id, target_path="./docs//x/"))
    assert store.reload_config().valid
    assert store.items[saved.id] == saved and store.targets[box.id] == box


# --- rsync_flags and min_free_bytes: required for what gets mounted, not for cloud ---------------
def edit_yaml(store: Store, new_target: dict):
    data = yaml.safe_load(store.cfg.path.read_text(encoding="utf-8"))
    data["targets"].append({"id": "tg_new", **new_target})
    store.cfg.path.write_text(yaml.safe_dump(data), encoding="utf-8")


@pytest.mark.parametrize("missing", ["rsync_flags", "min_free_bytes"])
@pytest.mark.parametrize("base", [DRIVE, SHARE], ids=["drive", "share"])
def test_a_drive_and_a_share_need_their_mount_fields(store, client, base, missing):
    body = {k: v for k, v in base.items() if k != missing}
    r = client.post("/api/v1/targets", json=body)
    assert r.status_code == 422 and f"{missing} is required" in r.text
    edit_yaml(store, body)
    status = store.reload_config()
    assert not status.valid and f"{missing} is required" in status.error
    assert status.targets == 3  # the last good config stays


def test_a_cloud_target_needs_no_mount_fields(store, client):
    r = client.post("/api/v1/targets", json=R2)
    assert r.status_code == 201
    assert (r.json()["rsync_flags"], r.json()["min_free_bytes"]) == ("", 0)
    edit_yaml(store, BOX)  # written by hand, without them
    status = store.reload_config()
    assert status.valid and status.targets == 5


# --- an invalid cloud target never gets in -----------------------------------------------------
def test_an_invalid_cloud_target_in_the_file_is_not_loaded(store):
    edit_yaml(store, {**BOX, "host": "192.168.1.2"})
    status = store.reload_config()
    assert not status.valid and status.message == Message(code="cloud_host")
    assert status.targets == 3 and "tg_new" not in store.targets


def test_an_invalid_cloud_target_is_not_saved(store, client):
    before = store.cfg.path.read_bytes()
    r = client.post("/api/v1/targets", json={**BOX, "host": "nas.local", "password": "pw"})
    assert r.status_code == 422 and r.json()["detail"] == {"code": "cloud_host", "params": {}}
    assert store.cfg.path.read_bytes() == before and len(store.targets) == 3
    assert [p.name for p in store.cfg.secrets_dir.iterdir()] == ["tg3.cred"]

    box = asyncio.run(store.save_target(TargetIn(**BOX)))
    before = store.cfg.path.read_bytes()
    r = client.put(f"/api/v1/targets/{box.id}", json={**BOX, "folder": "a/../b"})
    assert r.status_code == 422 and r.json()["detail"] == {"code": "cloud_folder", "params": {}}
    assert store.cfg.path.read_bytes() == before and store.targets[box.id] == box


# --- downgrade ---------------------------------------------------------------------------------
def test_an_older_add_on_leaves_a_file_with_a_cloud_target_alone(tmp_path, store, monkeypatch):
    box = asyncio.run(store.save_target(TargetIn(**BOX)))
    store.save_item(item(box.id))
    raw = (tmp_path / "homebackup.yaml").read_bytes()
    monkeypatch.setattr("homebackup.config.SCHEMA_VERSION", 2)  # 0.8.0 reads up to 2
    older = Store.demo(tmp_path, rsync_seconds=0, start_running=False)
    status = older.config_status()
    assert not status.valid and status.message.code == "config_newer" and status.message.params["supported"] == 2
    assert not older.items and not older.targets
    assert (tmp_path / "homebackup.yaml").read_bytes() == raw
