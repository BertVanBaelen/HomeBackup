import asyncio

import pytest
from pydantic import ValidationError

from homebackup.models import Hooks, Settings

HA_CONFIG = "it5"


def run(store, trigger="manual"):
    return asyncio.run(store.runner.execute(HA_CONFIG, trigger))


@pytest.fixture
def calls(store):
    seen = []
    store.call_script = lambda entity, variables: seen.append((entity, variables))
    return seen


def set_hooks(store, **hooks):
    item = store.items[HA_CONFIG]
    store.save_item(item.model_copy(update={"hooks": Hooks(**hooks)}), HA_CONFIG)


def test_only_script_entities_are_accepted():
    for bad in ("light.kitchen", "rm -rf /", "script.", "script.Bad Name"):
        with pytest.raises(ValidationError):
            Hooks(on_success=bad)
        with pytest.raises(ValidationError):
            Settings(hook_failure=bad)
    assert Hooks(on_success="", on_failure="script.ok_1").on_failure == "script.ok_1"


def test_api_rejects_a_non_script_hook(client):
    body = {**client.get("/api/v1/items/it5").json(), "hooks": {"on_success": "light.kitchen"}}
    assert client.put("/api/v1/items/it5", json=body).status_code == 422
    assert client.put("/api/v1/settings", json={"hook_success": "rm -rf /"}).status_code == 422


def test_default_hook_with_the_run_data_as_variables(store, calls):
    set_hooks(store)
    r = run(store)
    assert calls == [("script.backup_ok", {"item": store.items[HA_CONFIG].name, "result": "success",
                                           "files": r.files, "bytes": r.bytes, "deleted": 0,
                                           "exit_code": 0, "message": ""})]


def test_item_hook_overrides_the_default(store, calls):
    set_hooks(store, on_success="script.notify_phone")
    run(store)
    assert [c[0] for c in calls] == ["script.notify_phone"]


def test_empty_item_hook_calls_nothing(store, calls):
    set_hooks(store, on_success="")
    run(store)
    assert calls == []


def test_warning_and_failure_hooks_carry_exit_code_and_message(store, calls):
    store.exec.exit_codes["rsync"] = 24
    run(store)
    store.exec.exit_codes["rsync"] = 11
    run(store)
    (e1, v1), (e2, v2) = calls
    assert (e1, v1["result"], v1["message"]) == ("script.backup_warn", "warning", "rsync_vanished")
    assert (e2, v2["result"], v2["exit_code"], v2["message"]) == ("script.backup_failed", "failure", 11, "rsync_failed")


def test_dry_runs_call_no_hook(store, calls):
    run(store, "dry_run")
    assert calls == []


def test_cancelled_runs_call_no_hook(tmp_path):
    from homebackup.store import Store
    store = Store.demo(tmp_path, rsync_seconds=30, start_running=False)
    seen = []
    store.call_script = lambda entity, variables: seen.append(entity)

    async def go():
        task = asyncio.create_task(store.runner.execute(HA_CONFIG, "manual"))
        store.runner._task = task
        while not (store.runner.progress and store.runner.progress.percent > 0):
            await asyncio.sleep(0.05)
        store.runner.cancel(store.runner.current.id)
        return await task

    assert asyncio.run(go()).message.code == "cancelled" and seen == []


def test_a_failing_hook_is_logged_and_keeps_the_result(store):
    store.call_script = lambda entity, variables: "Home Assistant API not available"
    r = run(store)
    log = store.history.read_log(r.id)
    assert r.status == "success" and store.history.get(r.id).status == "success"
    assert any(line.level == "WARN" and "script.backup_ok" in line.msg for line in log)


def test_a_crashing_hook_function_never_breaks_the_run(store):
    def boom(entity, variables):
        raise RuntimeError("boom")

    store.call_script = boom
    r = run(store)
    assert r.status == "success" and store.runner.current is None
