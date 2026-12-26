"""Data that leaves the network or the house: what is warned about, and the user's consent (add-cloud-targets 8.1-8.4)."""

import asyncio
from dataclasses import replace
from datetime import datetime
from zoneinfo import ZoneInfo

import pytest
import yaml
from test_cloud_secret import SECRET, save
from test_cloud_target import DRIVE, R2

from homebackup import leaving
from homebackup.models import Ack, Item, Target

NOW = datetime(2026, 12, 26, 12, tzinfo=ZoneInfo("Europe/Brussels"))
BOX_HOST = "u123456.your-storagebox.de"
PLAIN = f"not encrypted: smb://{BOX_HOST}/backup"


def share(host: str = BOX_HOST, **fields) -> Target:
    """An SMB share; on an Internet host unless `host` says otherwise."""
    return Target(**{"id": "tg_net", "name": "box", "kind": "share", "protocol": "smb", "host": host, "share": "backup",
                     "username": "u123456", "rsync_flags": "-rt", "min_free_bytes": 0, **fields})


CLOUD = Target(id="tg_r2", **R2)
SEALED = share(mount_options="vers=3.1.1,seal")


def item(t: Target, source: str = "/homeassistant", **fields) -> Item:
    return Item(**{"id": "a", "name": "ha", "source": source, "target_id": t.id, "target_path": "ha",
                   "schedule": "0 3 * * *", **fields})


def consented(i: Item, t: Target, at: datetime | None = NOW) -> Item:
    return i.model_copy(update={"ack": Ack(target_id=t.id, source=i.source, where=leaving.where(t), at=at)})


def add_net(store, t: Target | None = None) -> None:
    store.cfg.config.targets.append(t or share())
    store.cfg.save()


# --- which targets are on the Internet ------------------------------------------------------------
def test_a_drive_is_local_and_cloud_is_internet():
    assert leaving.target_class(Target(**DRIVE)) == "local"
    assert leaving.target_class(CLOUD) == "internet"


@pytest.mark.parametrize("host", ["192.168.1.20", "10.0.0.1", "172.16.0.1", "169.254.1.1", "fe80::1", "[fd00::1]",
                                  "nas", "NAS.local", "nas.local."])
def test_lan_hosts(host):
    assert leaving.target_class(share(host)) == "lan"


@pytest.mark.parametrize("host", ["172.32.0.1", "8.8.8.8", BOX_HOST, "nas.example.com", "nas.lan", "local.evil.com"])
def test_internet_hosts(host):
    assert leaving.target_class(share(host)) == "internet"


# --- what is warned about -------------------------------------------------------------------------
@pytest.mark.parametrize("t", [Target(**DRIVE), share("nas.local")], ids=["drive", "lan"])
@pytest.mark.parametrize("source", ["/homeassistant", "/backup", "/media/x", "/share"])
def test_what_stays_at_home_needs_no_word(t, source):
    assert leaving.look(item(t, source), t) is None


@pytest.mark.parametrize("t,source,state,warnings", [
    (CLOUD, "/homeassistant", "needed", [("error", "leaving_homeassistant", {"cloud": 1})]),
    (CLOUD, "/homeassistant/www", "needed", [("error", "leaving_homeassistant", {"cloud": 1})]),
    (CLOUD, "/backup", "note", [("ok", "leaving_backup", {})]),
    (CLOUD, "/media/x", "note", [("ok", "leaving_private", {})]),
    (CLOUD, "/share", "note", [("ok", "leaving_private", {})]),
    (SEALED, "/homeassistant", "needed", [("error", "leaving_homeassistant", {"cloud": 0})]),
    (SEALED, "/backup", "note", [("ok", "leaving_backup", {})]),
    (SEALED, "/media/x", "note", [("ok", "leaving_private", {})]),
    # unencrypted comes first, and needs an answer whatever the source is
    (share(), "/homeassistant", "needed", [("error", "leaving_plaintext", {"host": BOX_HOST}),
                                           ("error", "leaving_homeassistant", {"cloud": 0})]),
    (share(), "/backup", "needed", [("error", "leaving_plaintext", {"host": BOX_HOST}), ("ok", "leaving_backup", {})]),
    (share(), "/media/x", "needed", [("error", "leaving_plaintext", {"host": BOX_HOST}), ("ok", "leaving_private", {})]),
    (share(), "/share", "needed", [("error", "leaving_plaintext", {"host": BOX_HOST}), ("ok", "leaving_private", {})]),
    # NFS has no `seal`: an option of that name changes nothing
    (share(protocol="nfs", mount_options="seal"), "/media/x", "needed",
     [("error", "leaving_plaintext_nfs", {"host": BOX_HOST}), ("ok", "leaving_private", {})]),
])
def test_warnings_for_an_internet_target(t, source, state, warnings):
    found = leaving.look(item(t, source), t)
    assert (found.state, found.at) == (state, None)
    assert [(c.level, c.message.code, c.message.params) for c in found.warnings] == warnings


@pytest.mark.parametrize("options,plain", [("seal", False), ("vers=3.1.1,seal", False), ("", True), ("noseal", True),
                                           ("sealed", True), ("vers=3.0", True)])
def test_only_seal_encrypts_smb(options, plain):
    t = share(mount_options=options)
    assert leaving.where(t) == ("not encrypted: " if plain else "") + f"smb://{BOX_HOST}/backup"
    assert (leaving.look(item(t, "/media"), t).state == "needed") is plain


def test_where_a_cloud_target_points():
    assert leaving.where(CLOUD) == f"{R2['account_id']}.r2.cloudflarestorage.com/my-bucket-1"


# --- what an acknowledgement covers ---------------------------------------------------------------
def test_an_acknowledgement_with_a_date_is_acknowledged_and_without_one_pending():
    found = leaving.look(consented(item(CLOUD), CLOUD), CLOUD)
    assert (found.state, found.at) == ("acknowledged", NOW)
    found = leaving.look(consented(item(CLOUD), CLOUD, at=None), CLOUD)
    assert (found.state, found.at) == ("pending", None)


@pytest.mark.parametrize("t,change,moved", [
    (CLOUD, {}, {"id": "tg_other"}),
    (CLOUD, {"source": "/homeassistant/www"}, {}),
    (CLOUD, {}, {"bucket": "other-bucket"}),
    (share(), {}, {"host": "nas.example.com"}),
    (share(), {}, {"share": "other"}),
    (SEALED, {}, {"mount_options": "vers=3.1.1"}),
])
def test_what_asks_again(t, change, moved):
    now = t.model_copy(update=moved)
    changed = consented(item(t), t).model_copy(update={"target_id": now.id, **change})
    assert leaving.look(changed, now).state == "needed"


def test_a_new_name_or_schedule_does_not_ask_again():
    changed = consented(item(CLOUD), CLOUD).model_copy(update={"name": "new", "schedule": "0 5 * * *"})
    assert leaving.look(changed, CLOUD.model_copy(update={"name": "new"})).state == "acknowledged"


def test_a_yes_covers_the_same_place_encrypted_and_never_unencrypted():
    plain = share()
    agreed = consented(item(plain), plain)
    found = leaving.look(agreed, SEALED)  # the user followed the warning's own advice
    assert (found.state, found.at, found.where) == ("acknowledged", NOW, f"smb://{BOX_HOST}/backup")
    assert leaving.look(consented(item(plain), plain, at=None), SEALED).state == "pending"
    assert leaving.look(consented(item(SEALED), SEALED), plain).state == "needed"
    for change in ({"source": "/homeassistant/www"}, {"target_id": "tg_other"}):  # these still compare exactly
        now = SEALED.model_copy(update={"id": change.get("target_id", SEALED.id)})
        assert leaving.look(agreed.model_copy(update=change), now).state == "needed"


@pytest.mark.parametrize("name", ["backup (not encrypted)", "not encrypted: backup"])
def test_a_share_named_like_the_marker_gives_no_yes_for_the_unencrypted_one(name):
    sealed = share(share=name, mount_options="seal")
    agreed = consented(item(sealed), sealed)
    assert leaving.look(agreed, sealed).state == "acknowledged"
    assert leaving.look(agreed, share()).state == "needed"


# --- saving and acknowledging ---------------------------------------------------------------------
BODY = {"name": "ha", "source": "/homeassistant", "target_id": "tg_net", "target_path": "ha", "schedule": "0 3 * * *"}
FORGED = {"target_id": "tg_net", "source": "/homeassistant", "where": PLAIN, "at": "2026-01-01T00:00:00Z"}


def view(client, item_id: str) -> dict:
    return next(v for v in client.get("/api/v1/items").json() if v["id"] == item_id)


def test_the_consent_is_the_servers_own(client, store):
    add_net(store)
    store.clock = lambda: NOW
    made = client.post("/api/v1/items", json=BODY | {"ack": FORGED}).json()
    url = f"/api/v1/items/{made['id']}"
    assert made["ack"] is None
    assert client.put(url, json=BODY | {"ack": FORGED}).json()["ack"] is None
    assert view(client, made["id"])["leaving"]["state"] == "needed"
    for found in (client.post("/api/v1/items/check", json=made | {"ack": FORGED}),
                  client.post("/api/v1/plans", json=made | {"ack": FORGED}), client.get(f"{url}/plan")):
        assert found.json()["leaving"]["state"] == "needed" and found.json()["leaving"]["where"] == PLAIN

    r = client.post(f"{url}/acknowledge", json={"source": "/homeassistant", "where": PLAIN})
    stored = {"target_id": "tg_net", "source": "/homeassistant", "where": PLAIN, "at": NOW.isoformat()}
    assert r.status_code == 200 and r.json()["ack"] == stored
    assert client.put(url, json=BODY | {"ack": FORGED}).json()["ack"] == stored
    assert client.put(url, json=BODY).json()["ack"] == stored
    assert yaml.safe_load(store.cfg.path.read_text(encoding="utf-8"))["items"][-1]["ack"] == stored

    assert client.post("/api/v1/config/check").json()["valid"]
    seen = view(client, made["id"])
    assert seen["ack"] == stored
    assert (seen["leaving"]["state"], seen["leaving"]["at"]) == ("acknowledged", NOW.isoformat())
    for found in (client.post("/api/v1/items/check", json=made), client.get(f"{url}/plan")):
        assert found.json()["leaving"]["state"] == "acknowledged"
    # an item not saved yet has no consent, whatever it looks like
    assert client.post("/api/v1/items/check", json=BODY).json()["leaving"]["state"] == "needed"


def test_acknowledging_what_is_no_longer_there_is_refused(client, store):
    add_net(store)
    made = client.post("/api/v1/items", json=BODY).json()
    url = f"/api/v1/items/{made['id']}/acknowledge"
    lan = {"source": "/homeassistant", "where": "not encrypted: smb://nas.local/backup"}
    for path, body in ((url, {"source": "/media", "where": PLAIN}),
                       (url, {"source": "/homeassistant", "where": "smb://other/backup"}),
                       ("/api/v1/items/it5/acknowledge", lan)):  # its data stays at home: nothing to agree to
        r = client.post(path, json=body)
        assert r.status_code == 409 and r.json()["detail"] == {"code": "leaving_changed", "params": {}}
    assert store.items[made["id"]].ack is None and store.items["it5"].ack is None
    assert client.post("/api/v1/items/nope/acknowledge", json=lan).status_code == 404


def test_items_and_checks_at_home_say_nothing(client):
    assert view(client, "it5")["leaving"] is None
    assert client.get("/api/v1/items/it5/plan").json()["leaving"] is None
    assert client.post("/api/v1/items/check", json=BODY | {"target_id": "nope"}).json()["leaving"] is None


def test_types_never_see_the_consent(store):
    add_net(store)
    saved = store.save_item(item(share()))
    store.acknowledge(saved.id, saved.source, PLAIN)
    seen: list[dict] = []
    real = store.types["rsync"]
    store.types["rsync"] = replace(real, steps=lambda i, c: seen.append(i) or real.steps(i, c),
                                   preflight=lambda i, c: seen.append(i) or {"errors": [], "notes": []},
                                   folders=lambda i, c: seen.append(i) or [])
    store.check_item(store.items[saved.id])
    assert len(seen) >= 3 and all("ack" not in i for i in seen)


# --- the run log ----------------------------------------------------------------------------------
def run_log(store, saved: Item, trigger: str = "manual"):
    r = asyncio.run(store.runner.execute(saved.id, trigger))
    return store.history.read_log(r.id)


@pytest.mark.parametrize("t,source,ack,level", [
    (share(), "/homeassistant", "none", "WARN"),
    (share(), "/media/music", "pending", "WARN"),
    (share(), "/homeassistant", "given", "WARN"),
    (SEALED, "/media/music", "none", "INFO"),
    (R2, "/share/documents", "none", "INFO"),
    (R2, "/homeassistant", "none", "WARN"),
], ids=["needed", "pending", "acknowledged", "note-share", "note-cloud", "needed-cloud"])
@pytest.mark.parametrize("trigger", ["manual", "dry_run"])
def test_the_run_log_says_that_data_leaves(store, t, source, ack, level, trigger):
    if t is R2:
        t = save(store, R2, password=SECRET)
    else:
        add_net(store, t)
    saved = store.save_item(item(t, source))
    if ack != "none":
        saved.ack = consented(saved, t, at=NOW if ack == "given" else None).ack
    lines = run_log(store, saved, trigger)
    assert lines[1].level == level
    for part in (source, t.name, leaving.where(t), "leaves your network"):
        assert part in lines[1].msg
    assert any(line.level == "CMD" for line in lines[2:])


@pytest.mark.parametrize("item_id", ["it5", "it3"], ids=["lan-share", "drive"])
def test_the_run_log_says_nothing_about_what_stays_at_home(store, item_id):
    lines = run_log(store, store.items[item_id])
    assert lines and not any("leaves your network" in line.msg for line in lines)
