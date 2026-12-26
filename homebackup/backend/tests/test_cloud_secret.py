"""Cloud secrets: how they are saved, the generated rclone config, and where they never show up (3.4, 4.1)."""

import asyncio
import logging
import os
import shutil
import socket
import subprocess
import time

import pytest
import yaml
from test_cloud_target import ACCOUNT, BOX, R2, SHARE, target

from homebackup import cloud
from homebackup.models import TargetIn
from homebackup.store import Store
from homebackup.system import FakeExec, real_exec

SECRET = "CLEAR-s3cret-value0"
OBSCURED = f"OBSCURED-0000000000000000-{len(SECRET)}"  # what FakeExec prints for it
KEYS = {"ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIExample": "ssh-ed25519",
        "ssh-rsa AAAAB3NzaC1yc2EAAAADAQABAAAB==": "rsa-sha2-512 rsa-sha2-256",
        "ecdsa-sha2-nistp256 AAAAE2VjZHNhLXNoYTItbmlzdHAyNTY=": "ecdsa-sha2-nistp256",
        "ecdsa-sha2-nistp384 AAAAE2VjZHNhLXNoYTItbmlzdHAzODQ=": "ecdsa-sha2-nistp384",
        "ecdsa-sha2-nistp521 AAAAE2VjZHNhLXNoYTItbmlzdHA1MjE=": "ecdsa-sha2-nistp521"}
posix = pytest.mark.skipif(os.name == "nt", reason="POSIX file modes and links")


def save(store, base: dict, target_id: str | None = None, **fields):
    return asyncio.run(store.save_target(TargetIn(**{**base, **fields}), target_id))


# --- the generated config ---------------------------------------------------------------------
@pytest.mark.parametrize("jurisdiction,infix", [("default", ""), ("eu", ".eu"), ("fedramp", ".fedramp")])
def test_config_text_r2(jurisdiction, infix):
    assert cloud.config_text(target(R2, jurisdiction=jurisdiction), SECRET, "/x/known_hosts") == f"""\
[hb]
type = s3
provider = Cloudflare
access_key_id = 0f1e2d3c4b5a69788796a5b4c3d2e1f0
secret_access_key = {SECRET}
endpoint = https://{ACCOUNT}{infix}.r2.cloudflarestorage.com
no_check_bucket = true
"""


@pytest.mark.parametrize("host_key,algorithms", KEYS.items())
def test_config_text_storage_box(host_key, algorithms):
    assert cloud.config_text(target(BOX, host_key=host_key), OBSCURED, "/x/known_hosts") == f"""\
[hb]
type = sftp
host = u123456.your-storagebox.de
port = 23
user = u123456
pass = {OBSCURED}
known_hosts_file = /x/known_hosts
host_key_algorithms = {algorithms}
shell_type = none
md5sum_command = none
sha1sum_command = none
disable_hashcheck = true
"""


@pytest.mark.parametrize("host_key", KEYS)
def test_a_storage_box_config_always_has_a_known_hosts_file(tmp_path, host_key):
    t = target(BOX, host_key=host_key)
    assert cloud.target_error(t) is None
    cloud.write_config(t, OBSCURED, tmp_path)
    assert f"known_hosts_file = {tmp_path.as_posix()}/known_hosts" in (tmp_path / "rclone.conf").read_text().splitlines()
    assert (tmp_path / "known_hosts").read_text() == f"[u123456.your-storagebox.de]:23 {host_key}\n"


@pytest.mark.parametrize("base", [R2, BOX], ids=["r2", "box"])
def test_a_secret_of_more_than_one_line_never_becomes_config(tmp_path, base):
    # e.g. a share's password, which has no rules, under a target that was turned into a cloud one by hand
    with pytest.raises(ValueError) as e:
        cloud.write_config(target(base), "x\nssh = /bin/sh", tmp_path)
    assert "/bin/sh" not in str(e.value) and list(tmp_path.iterdir()) == []


def test_r2_needs_no_known_hosts(tmp_path):
    cloud.write_config(target(R2), SECRET, tmp_path)
    assert [p.name for p in tmp_path.iterdir()] == ["rclone.conf"]


def test_write_config_never_writes_over_a_file(tmp_path):
    for base in (R2, BOX):
        folder = tmp_path / base["name"]
        folder.mkdir()
        cloud.write_config(target(base), OBSCURED, folder)
        with pytest.raises(FileExistsError):
            cloud.write_config(target(base), OBSCURED, folder)


@posix
def test_write_config_is_private_from_creation(tmp_path):
    old = os.umask(0)
    try:
        cloud.write_config(target(BOX), OBSCURED, tmp_path)
    finally:
        os.umask(old)
    assert {p.name: p.stat().st_mode & 0o777 for p in tmp_path.iterdir()} == {"rclone.conf": 0o600, "known_hosts": 0o600}


@posix
def test_write_config_does_not_follow_a_planted_link(tmp_path):
    (tmp_path / "victim").write_text("keep")
    folder = tmp_path / "run"
    folder.mkdir()
    (folder / "rclone.conf").symlink_to(tmp_path / "victim")
    with pytest.raises(FileExistsError):
        cloud.write_config(target(R2), SECRET, folder)
    assert (tmp_path / "victim").read_text() == "keep"


def test_with_config_changes_the_whole_token_only(tmp_path):
    argv = ["rclone", "lsf", "x--config={rclone_config}", "{rclone_config}", "--config={rclone_config}"]
    assert cloud.with_config(argv, tmp_path) == [*argv[:4], f"--config={tmp_path.as_posix()}/rclone.conf"]


# --- obscure ----------------------------------------------------------------------------------
@pytest.mark.parametrize("code,lines,want", [
    (0, ["a" * 22], "a" * 22), (0, ["a notice", "aB-_" * 6], "aB-_" * 6),
    (1, ["a" * 22], None), (0, [], None), (0, ["a" * 21], None), (0, ["a" * 22 + " b"], None), (0, ["a" * 22, "x"], None),
])
def test_obscure(code, lines, want):
    async def fake(argv, on_line, stdout_to=None, stdin=None):
        assert (argv, stdin) == (["rclone", "obscure", "-"], "pä".encode())
        for line in lines:
            on_line(line)
        return code
    assert asyncio.run(cloud.obscure(fake, "pä")) == want


# --- saving -----------------------------------------------------------------------------------
def on_disk(store) -> dict[str, bytes]:
    """The YAML file and every credentials file."""
    return {p.name: p.read_bytes() for p in (store.cfg.path, *store.cfg.secrets_dir.iterdir())}


def test_r2_stores_the_secret(store):
    t = save(store, R2, password=SECRET)
    assert store.cfg.secret(t) == SECRET and store._stored_secret(t) == SECRET


def test_a_storage_box_stores_the_obscured_password_only(tmp_path, store):
    t = save(store, BOX, password=SECRET)
    assert store.cfg.secret(t) == OBSCURED
    assert not [p for p in tmp_path.rglob("*") if p.is_file() and SECRET.encode() in p.read_bytes()]


@pytest.mark.parametrize("password", ["a=b", "password=x", "tail ", "a\npassword=b"])
def test_secret_is_what_was_saved(store, password):
    t = save(store, SHARE, password=password)
    assert store.cfg.secret(t) == password


def test_no_secret_saved(store):
    assert store.cfg.secret(target(R2, id="tg_none")) is None
    assert store._stored_secret(target(R2)) is None and store._stored_secret(target(R2, id="tg_none")) is None


@pytest.mark.parametrize("password,exit_code,code", [("two\nlines", 0, "cloud_secret"), ("new", 1, "cloud_secret_failed")])
def test_a_refused_or_failed_secret_changes_nothing(store, client, password, exit_code, code):
    t = save(store, BOX, password=SECRET)
    before, config = on_disk(store), store.cfg.config.model_copy(deep=True)
    store.exec.exit_codes = {"rclone": exit_code}
    body = {**BOX, "name": "renamed", "password": password}
    for r in (client.put(f"/api/v1/targets/{t.id}", json=body), client.post("/api/v1/targets", json=body)):
        assert r.status_code == 422 and r.json()["detail"] == {"code": code, "params": {}}
    assert on_disk(store) == before and store.cfg.config == config


@pytest.mark.parametrize("password", [None, ""])
@pytest.mark.parametrize("base,stored", [(R2, SECRET), (BOX, OBSCURED), (SHARE, SECRET)], ids=["r2", "box", "share"])
def test_an_empty_password_keeps_the_old_one(store, base, stored, password):
    t = save(store, base, password=SECRET)
    save(store, base, t.id, name="renamed", password=password)
    assert store.targets[t.id].name == "renamed" and store.cfg.secret(t) == stored


@pytest.mark.parametrize("before,after", [
    (SHARE, R2), (SHARE, BOX), (R2, SHARE), (R2, BOX), (BOX, R2), (SHARE, {**SHARE, "protocol": "nfs"}),
])
def test_another_kind_provider_or_protocol_forgets_the_password(store, before, after):
    t = save(store, before, password=SECRET)
    changed = target(after, id=t.id)
    assert store._stored_secret(t) and store._stored_secret(changed) is None  # also before it is saved
    save(store, after, t.id)
    assert not store.cfg.cred_path(t.id).exists() and store._stored_secret(changed) is None


def test_the_old_password_is_gone_even_when_the_save_fails(store, monkeypatch):
    t = save(store, SHARE, password=SECRET)
    monkeypatch.setattr(store.cfg, "save", lambda: (_ for _ in ()).throw(OSError("disk full")))
    with pytest.raises(OSError):
        save(store, R2, t.id)
    assert not store.cfg.cred_path(t.id).exists()


def test_a_target_deleted_while_its_password_is_obscured(store, client):
    t = save(store, BOX)
    store.exec.on_call = lambda argv: store.delete_target(t.id)
    r = client.put(f"/api/v1/targets/{t.id}", json={**BOX, "password": SECRET})
    assert r.status_code == 404
    assert t.id not in store.targets and not store.cfg.cred_path(t.id).exists()


def test_a_file_that_became_invalid_while_the_password_is_obscured(store, client):
    def break_it(argv):
        store.cfg.path.write_text("items: [")
        store.reload_config()

    store.exec.on_call = break_it
    r = client.post("/api/v1/targets", json={**BOX, "password": SECRET})
    assert r.status_code == 409 and r.json()["detail"]["code"] == "config_invalid"
    assert len(store.targets) == 3 and store.cfg.path.read_text() == "items: ["


def test_testing_a_share_never_uses_a_saved_cloud_secret(store, client):
    t = save(store, R2, password=SECRET)
    client.post("/api/v1/targets/test", json={**SHARE, "id": t.id})
    mount = next(c for c in store.exec.calls if c[0] == "mount")
    assert str(store.cfg.cred_path(t.id)) not in " ".join(mount)


def turned_by_hand(store, t, into: dict) -> dict:
    """homebackup.yaml edited: the same id, another kind of target -> the store after a reload, and after a restart."""
    data = yaml.safe_load(store.cfg.path.read_text(encoding="utf-8"))
    data["targets"] = [{**into, "id": t.id} if x["id"] == t.id else x for x in data["targets"]]
    store.cfg.path.write_text(yaml.safe_dump(data), encoding="utf-8")
    assert store.reload_config().valid
    return {"reload": store, "restart": Store.demo(store.data_dir, rsync_seconds=0, start_running=False)}


@pytest.mark.parametrize("before,after", [(SHARE, R2), (SHARE, BOX), (R2, BOX), (BOX, R2), (R2, SHARE), (BOX, SHARE)])
def test_a_secret_is_not_reused_for_a_target_changed_by_hand(store, before, after):
    t = save(store, before, password=SECRET)
    for s in turned_by_hand(store, t, after).values():
        now = s.targets[t.id]
        assert now.kind == after["kind"] and s._stored_secret(now) is None and not s.cfg.has_password(now)


@pytest.mark.parametrize("base,line", [(SHARE, f"password={SECRET}"), (R2, f"cloudflare={SECRET}"),
                                       (BOX, f"hetzner_storagebox={OBSCURED}")], ids=["share", "r2", "box"])
def test_the_credentials_file_says_what_the_secret_is_for(store, base, line):
    t = save(store, base, password=SECRET)  # mount.cifs only knows password=
    assert store.cfg.cred_path(t.id).read_text() == f"username={base['username']}\n{line}\n"
    assert store.cfg.has_password(t)


def test_a_share_password_cannot_pose_as_a_cloud_secret(store):
    t = save(store, SHARE, password=f"x\ncloudflare={SECRET}")
    assert store.cfg.secret(target(R2, id=t.id)) is None


# --- leaks ------------------------------------------------------------------------------------
def test_no_secret_in_any_response_log_or_argv(store, client, caplog):
    store.save_settings(store.settings.model_copy(update={"log_level": "debug"}))
    caplog.set_level(logging.DEBUG, logger="homebackup")
    seen = []
    for base in (R2, BOX):
        r = client.post("/api/v1/targets", json={**base, "password": SECRET})
        assert r.status_code == 201
        ids = {"target_id": r.json()["id"], "item_id": "it1", "run_id": store.history.newest("it1", good=True).id,
               "type_id": "rsync"}
        seen.append(client.put(f"/api/v1/targets/{ids['target_id']}", json={**base, "password": SECRET}))
        gets = [r.path for r in client.app.routes if "GET" in (getattr(r, "methods", None) or ())]
        assert "/api/v1/targets" in gets and "/api/v1/config" in gets
        seen += [client.get(p.replace(":path}", "}").format(**ids)) for p in gets]
        for wrong in ({"budget_hours": 0}, {"kind": "drive"}, {"name": ""}, {"password": [SECRET]}, {"account_id": "x", "host": "x"}):
            refused = client.post("/api/v1/targets", json={**base, "password": SECRET, **wrong})
            assert refused.status_code == 422 and refused.json()["detail"]
            seen.append(refused)
    texts = [r.text for r in seen] + [store.cfg.path.read_text(encoding="utf-8"), caplog.text, str(store.exec.calls)]
    assert ["rclone", "obscure", "-"] in store.exec.calls
    assert not [t for t in texts if SECRET in t or "OBSCURED-" in t]


def test_a_422_still_names_the_field_and_the_reason(client):
    (error,) = client.post("/api/v1/targets", json={**R2, "budget_hours": 0}).json()["detail"]
    assert error["loc"] == ["body", "budget_hours"] and "greater than or equal to 1" in error["msg"]


def test_fake_exec_obscures():
    lines = []
    fake = FakeExec([])
    assert asyncio.run(fake(["rclone", "obscure", "-"], lines.append, stdin=SECRET.encode())) == 0
    assert lines == [OBSCURED] and fake.calls == [["rclone", "obscure", "-"]]


# --- real rclone ------------------------------------------------------------------------------
real = pytest.mark.skipif(os.name == "nt" or shutil.which("rclone") is None, reason="needs rclone")
PASSWORD = '-pä ss"%'


@pytest.fixture(scope="module")
def sftp(tmp_path_factory):
    """`rclone serve sftp` on loopback with an RSA, an ECDSA and an ED25519 host key -> (port, {type: public key})."""
    tmp = tmp_path_factory.mktemp("sftp")
    (tmp / "served" / "homebackup").mkdir(parents=True)
    (tmp / "served" / "homebackup" / "hello.txt").write_text("hi")
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    server = subprocess.Popen(["rclone", "serve", "sftp", str(tmp / "served"), f"--addr=127.0.0.1:{port}",
                               "--user=u1", f"--pass={PASSWORD}", f"--cache-dir={tmp}", f"--config={tmp}/none"],
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        for _ in range(100):
            with socket.socket() as s:
                if s.connect_ex(("127.0.0.1", port)) == 0:
                    break
            time.sleep(0.1)
        else:
            pytest.fail("the SFTP server did not start")
        keys = {n: (tmp / "serve-sftp" / f"id_{n}.pub").read_text().strip() for n in ("ed25519", "ecdsa", "rsa")}
        yield port, keys
    finally:
        server.terminate()
        server.wait(10)


def lsf(folder, host_key: str) -> tuple[int, list[str]]:
    async def run():
        t = target(BOX, host="127.0.0.1", username="u1", host_key=host_key)
        cloud.write_config(t, await cloud.obscure(real_exec, PASSWORD), folder)
        lines = []
        argv = ["rclone", "lsf", cloud.remote_path(t), "--config={rclone_config}", "--retries=1", "--low-level-retries=1"]
        return await real_exec(cloud.with_config(argv, folder), lines.append), lines
    return asyncio.run(asyncio.wait_for(run(), 30))


@real
@pytest.mark.parametrize("kind", ["ed25519", "ecdsa", "rsa"])
def test_real_one_pinned_key_of_each_type_connects(tmp_path, monkeypatch, sftp, kind):
    port, keys = sftp
    monkeypatch.setattr(cloud, "SFTP_PORT", port)
    assert lsf(tmp_path, keys[kind]) == (0, ["hello.txt"])


@real
@pytest.mark.parametrize("kind", ["ed25519", "ecdsa", "rsa"])
def test_real_another_key_of_the_same_type_is_refused(tmp_path, monkeypatch, sftp, kind):
    port, keys = sftp
    monkeypatch.setattr(cloud, "SFTP_PORT", port)
    subprocess.run(["ssh-keygen", "-q", "-t", kind, "-N", "", "-f", str(tmp_path / "other")], check=True)
    other = " ".join((tmp_path / "other.pub").read_text().split()[:2])
    assert other.split()[0] == keys[kind].split()[0] and other != keys[kind]
    code, lines = lsf(tmp_path, other)
    assert code != 0 and "key mismatch" in "\n".join(lines)
