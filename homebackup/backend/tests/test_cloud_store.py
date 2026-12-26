"""Test target and the status of a cloud target (add-cloud-targets 7.1, 7.2). Overlap is in test_overlap.py."""

import asyncio
import re
from pathlib import Path

import pytest
from test_cloud_secret import SECRET, on_disk, save
from test_cloud_target import BOX, R2, SHARE, item, target

from homebackup import cloud
from homebackup import store as store_module
from homebackup.models import Message, TargetIn, TargetStatus, TargetTest
from homebackup.store import InUse

TYPED = "TYPED-s3cret-value-01"  # longer than SECRET: FakeExec's obscured form tells them apart
COMMANDS = ["lsf", "touch", "deletefile"]
OPTIONS = ["--use-json-log", "--contimeout=10s", "--retries=1", "--low-level-retries=1"]


def check(store, base: dict, **fields) -> TargetTest:
    return asyncio.run(store.test_target(TargetIn(**{**base, **fields})))


def configs(store) -> list[str]:
    """What rclone.conf said at each probe, filled while the test runs."""
    seen = []

    def read(argv):
        if argv[1] != "obscure":
            seen.append(Path(argv[3].removeprefix("--config=")).read_text(encoding="utf-8"))

    store.exec.on_call = read
    return seen


def leftovers(store) -> list[Path]:
    return list((store.data_dir / "tmp").glob("test-*"))


@pytest.mark.parametrize("base,root", [(R2, "hb:my-bucket-1"), (BOX, "hb:homebackup")], ids=["r2", "box"])
def test_list_write_delete(store, base, root):
    t = save(store, base, password=SECRET)
    store.exec.calls.clear()
    mounted = sorted(store.mount_root.rglob("*"))
    seen = configs(store)
    assert check(store, base, id=t.id) == TargetTest(ok=True, device=None, free_bytes=None)
    config = store.exec.calls[0][3]
    folder = Path(config.removeprefix("--config=")).parent
    assert folder.parent == store.data_dir / "tmp" and re.fullmatch(r"test-[0-9a-f]{6}", folder.name)
    probe = f"{root}/.homebackup-probe"
    assert store.exec.calls == [["rclone", command, remote, config, *OPTIONS]
                                for command, remote in zip(COMMANDS, (root, probe, probe), strict=True)]
    assert seen == [cloud.config_text(t, store.cfg.secret(t), f"{folder.as_posix()}/known_hosts")] * 3
    assert not folder.exists() and sorted(store.mount_root.rglob("*")) == mounted


@pytest.mark.parametrize("command,line,code", [
    ("lsf", "api error SignatureDoesNotMatch", "cloud_credentials"),
    # over S3 this can be all that a wrong key or a stopped server says
    ("touch", "Failed to touch: is a file not a directory", "rclone_failed"),
    ("deletefile", "Failed to deletefile: StatusCode: 403", "cloud_credentials"),
])
def test_the_first_failure_ends_the_test(store, command, line, code):
    fake, ran = store.exec, []

    async def failing(argv, on_line, stdout_to=None, stdin=None):
        ran.append(argv[1])
        if argv[1] != command:
            return await fake(argv, on_line, stdout_to, stdin)
        on_line(line)
        return 1

    store.exec = failing
    want = cloud.problem(target(R2), [line], 1)
    assert want.code == code and check(store, R2, password=SECRET) == TargetTest(ok=False, problem=want)
    assert ran == COMMANDS[:COMMANDS.index(command) + 1] and leftovers(store) == []


@pytest.mark.parametrize("base,in_config", [(R2, TYPED), (BOX, f"OBSCURED-0000000000000000-{len(TYPED)}")],
                         ids=["r2", "box"])
def test_a_typed_password_is_used_and_saved_nowhere(store, monkeypatch, tmp_path, base, in_config):
    t = save(store, base, password=SECRET)
    before = on_disk(store)
    monkeypatch.setattr(store.cfg, "set_password", lambda *a: pytest.fail("a typed cloud secret is never written"))
    seen = configs(store)
    for target_id in (t.id, ""):  # a saved target, and one that is not saved yet
        assert check(store, base, id=target_id, password=TYPED) == TargetTest(ok=True)
    assert len(seen) == 6 and all(f" = {in_config}\n" in text for text in seen)
    assert on_disk(store) == before and leftovers(store) == []
    assert not [p for p in tmp_path.rglob("*") if p.is_file() and TYPED.encode() in p.read_bytes()]


@pytest.mark.parametrize("saved,password,tested", [
    (None, None, R2),  # a new target
    (R2, None, R2),  # saved without a secret
    (R2, SECRET, BOX),  # the provider changed
    (BOX, SECRET, R2),
    (SHARE, SECRET, R2),  # a share's password never goes to a provider
], ids=["new", "none-saved", "r2-to-box", "box-to-r2", "share-to-r2"])
def test_without_a_secret_for_this_provider_nothing_runs(store, saved, password, tested):
    target_id = save(store, saved, password=password).id if saved else ""
    store.exec.calls.clear()
    assert check(store, tested, id=target_id) == TargetTest(ok=False, problem=Message(code="cloud_secret_missing"))
    assert store.exec.calls == [] and leftovers(store) == []


@pytest.mark.parametrize("base,fields,code", [
    (R2, {"bucket": "a/b"}, "cloud_bucket"),
    (BOX, {"host": "192.168.1.2"}, "cloud_host"),
    (R2, {"password": "two\nlines"}, "cloud_secret"),
    (BOX, {"password": "two\nlines"}, "cloud_secret"),
])
def test_an_invalid_target_or_secret_runs_nothing(store, base, fields, code):
    result = check(store, base, **{"password": SECRET, **fields})
    assert result == TargetTest(ok=False, problem=Message(code=code))
    assert store.exec.calls == [] and leftovers(store) == []


def test_a_password_that_cannot_be_obscured(store):
    store.exec.exit_codes = {"rclone": 1}
    assert check(store, BOX, password=SECRET) == TargetTest(ok=False, problem=Message(code="cloud_secret_failed"))
    assert store.exec.calls == [["rclone", "obscure", "-"]] and leftovers(store) == []


def test_a_secret_file_edited_by_hand_is_a_readable_failure(store):
    t = save(store, R2, password=SECRET)
    store.cfg.cred_path(t.id).write_text("username=x\ncloudflare=bad\x01value\n", encoding="utf-8")
    assert check(store, R2, id=t.id) == TargetTest(ok=False, problem=Message(code="cloud_secret"))
    assert store.exec.calls == [] and leftovers(store) == []


def test_the_folder_goes_also_when_rclone_cannot_start(store):
    def missing(argv):
        assert leftovers(store)
        raise FileNotFoundError("rclone")

    store.exec.on_call = missing
    with pytest.raises(FileNotFoundError):
        check(store, R2, password=SECRET)
    assert leftovers(store) == []


def test_a_provider_that_never_answers_ends_the_test(store, monkeypatch):
    async def silent(argv, on_line, stdout_to=None, stdin=None):
        await asyncio.sleep(30)
        return 0

    assert store_module.PROBE_SECONDS < 60
    monkeypatch.setattr(store_module, "PROBE_SECONDS", 0.1)
    store.exec = silent
    problem = Message(code="host_unreachable", params={"host": cloud.address(target(R2))})
    assert check(store, R2, password=SECRET) == TargetTest(ok=False, problem=problem)
    assert leftovers(store) == []


def test_refused_while_a_run_has_queued_the_target(store):
    t = save(store, R2, password=SECRET)
    store.cfg.config.items.append(item(t.id, id="it_cloud"))
    store.runner.request("it_cloud", "manual")
    with pytest.raises(InUse):
        check(store, R2, id=t.id)


def test_the_api_tests_a_cloud_target(client):
    r = client.post("/api/v1/targets/test", json={**R2, "password": SECRET})
    assert r.status_code == 200 and r.json() == {"ok": True, "problem": None, "device": None, "free_bytes": None}


# --- status -----------------------------------------------------------------------------------
@pytest.mark.parametrize("base", [R2, BOX], ids=["r2", "box"])
def test_status_opens_no_connection(store, base):
    async def connect(host, port):
        raise AssertionError(f"a connection to {host}:{port}")

    t = target(base, id="tg_cloud")
    store.cfg.config.targets, store.cfg.config.items = [t], [item(t.id, id="it_cloud")]
    store.port_check = connect
    store.last_free[t.id] = 5  # it was a share before
    assert asyncio.run(store.target_status(t, [])) == TargetStatus(ok=True)
    (view,) = asyncio.run(store.target_views())
    assert view.status == TargetStatus(ok=True) and view.used_by == ["it_cloud"]
