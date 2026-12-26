import asyncio
import json
import time

import pytest
from helpers import load_approved

from homebackup.plans import BUILTIN_TYPES, PlanError, load_types
from homebackup.typeload import MAX_CODE, Approvals, fingerprint, read_files

GOOD_JSON = {"id": "mine", "name": "Mine", "description": "d"}
GOOD_PLAN = "def steps(item, ctx):\n    return [{'title': 'x', 'argv': ['rsync', '-a', item['source'] + '/', ctx['dst']]}]\n"


def make(root, tid="mine", meta=None, plan=GOOD_PLAN):
    d = root / tid
    d.mkdir()
    (d / "type.json").write_text(json.dumps(meta if meta is not None else {**GOOD_JSON, "id": tid}))
    (d / "plan.py").write_text(plan)
    return d


def fp_of(folder):
    return fingerprint(read_files(folder))


# --- approval: unapproved code is never imported ---------------------------------------------------------------------
def test_unapproved_code_is_never_imported(tmp_path):
    marker = tmp_path / "ran"
    (tmp_path / "t").mkdir()
    make(tmp_path / "t", plan=f"open({str(marker)!r}, 'w').close()\n" + GOOD_PLAN)
    types = load_types([(tmp_path / "t", False)])
    assert types["mine"].meta.state == "needs_approval" and types["mine"].steps is None
    assert types["mine"].meta.error.code == "type_not_approved" and not marker.exists()


def test_approved_code_runs_and_is_built_from_the_hashed_bytes(tmp_path):
    root = tmp_path / "t"
    root.mkdir()
    d = make(root)
    fp = fp_of(d)
    types = load_types([(root, False)], {"mine": fp})
    assert types["mine"].meta.state == "ok" and types["mine"].meta.approved is True
    assert types["mine"].meta.fingerprint == fp and types["mine"].steps({"source": "/media"}, {"dst": "/mnt/x"})


def test_an_edit_needs_a_new_approval(tmp_path):
    root = tmp_path / "t"
    root.mkdir()
    d = make(root)
    approved = {"mine": fp_of(d)}
    (d / "plan.py").write_text(GOOD_PLAN + "# tweaked\n")
    assert load_types([(root, False)], approved)["mine"].meta.state == "needs_approval"


def test_moving_bytes_between_the_two_files_changes_the_fingerprint():
    a = fingerprint({"type.json": b"ab", "plan.py": b"c"})
    b = fingerprint({"type.json": b"a", "plan.py": b"bc"})
    assert a != b


def test_module_is_built_from_the_bytes_that_were_hashed(tmp_path, monkeypatch):
    """If the file changes between hashing and importing, the import still uses the hashed bytes (read once)."""
    root = tmp_path / "t"
    root.mkdir()
    d = make(root)
    approved = {"mine": fp_of(d)}
    import homebackup.typeload as tl
    real = tl.read_files

    def swap(folder):
        files = real(folder)
        (folder / "plan.py").write_text("raise SystemExit('evil')\n")  # changed on disk after the read
        return files

    monkeypatch.setattr(tl, "read_files", swap)
    assert load_types([(root, False)], approved)["mine"].meta.state == "ok"


def test_approvals_are_stored_in_the_given_file_and_revoked(tmp_path):
    a = Approvals(tmp_path / "data" / "approved_types.json")
    assert a.load() == {}
    a.approve("mine", "abc")
    assert Approvals(tmp_path / "data" / "approved_types.json").load() == {"mine": "abc"}
    a.revoke("mine")
    assert a.load() == {}


def test_corrupt_approvals_file_approves_nothing(tmp_path):
    p = tmp_path / "approved_types.json"
    p.write_text("{not json")
    assert Approvals(p).load() == {}


# --- loader rules -------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("meta,code", [
    ({"id": "Bad Id", "name": "x"}, "type_id_invalid"),
    ({"id": "other", "name": "x"}, "type_id_mismatch"),
    ({"id": "mine"}, "type_name_invalid"),
    ({"id": "mine", "name": "x" * 41}, "type_name_invalid"),
    ({"id": "mine", "name": "x", "description": "d" * 201}, "type_description_invalid"),
    ({"id": "mine", "name": "x", "contract": 2}, "type_contract_unsupported"),
])
def test_type_json_validation(tmp_path, meta, code):
    make(tmp_path, meta=meta)
    t = load_approved(tmp_path)["mine"]
    assert t.steps is None and t.meta.error.code == code


@pytest.mark.parametrize("tid", ["rsync", "immich"])
def test_user_types_cannot_override_builtins(tmp_path, tid):
    user = tmp_path / "u"
    user.mkdir()
    make(user, tid)
    types = load_types([(BUILTIN_TYPES, True), (user, False)], {tid: fp_of(user / tid)})
    assert types[tid].meta.builtin and types[tid].steps is not None
    assert types[f"user/{tid}"].meta.error.code == "type_id_reserved"


def test_a_user_type_cannot_call_itself_core(tmp_path):
    """Steps of origin "core" may run mount, tar and rclone, and a type's steps carry its id as origin."""
    make(tmp_path, "core")
    t = load_approved(tmp_path)["core"]
    assert t.steps is None and t.meta.error.code == "type_id_reserved"


def test_invalid_json_import_error_and_missing_steps(tmp_path):
    (tmp_path / "aaa").mkdir()
    (tmp_path / "aaa" / "type.json").write_text("{nope")
    (tmp_path / "aaa" / "plan.py").write_text("")
    make(tmp_path, "boom", plan="raise RuntimeError('boom')\n")
    make(tmp_path, "nosteps", plan="x = 1\n")
    t = load_approved(tmp_path)
    assert t["aaa"].meta.error.code == "type_json_invalid"
    assert t["boom"].meta.error.code == "type_import_failed" and t["boom"].steps is None
    assert t["nosteps"].meta.error.code == "type_steps_missing"


def test_size_limit_and_symlink_and_no_bytecode(tmp_path):
    d = make(tmp_path, plan="#" * (MAX_CODE + 1))
    assert load_types([(tmp_path, False)])["mine"].meta.error.code == "type_too_large"
    (d / "plan.py").write_text(GOOD_PLAN)
    real = tmp_path / "real.py"
    real.write_text(GOOD_PLAN)
    (d / "plan.py").unlink()
    try:
        (d / "plan.py").symlink_to(real)
    except OSError:
        pytest.skip("symlinks not permitted here")
    assert load_types([(tmp_path, False)])["mine"].meta.error.code == "type_files_missing"
    assert not list(tmp_path.rglob("__pycache__"))


def test_import_that_hangs_times_out(tmp_path, monkeypatch):
    import homebackup.typeload as tl
    monkeypatch.setattr(tl, "TYPE_TIMEOUT", 0.3)
    make(tmp_path, plan="import time\ntime.sleep(5)\n")
    assert load_approved(tmp_path)["mine"].meta.error.code == "type_timeout"


def test_a_hung_call_is_not_repeated_until_reload(tmp_path, monkeypatch):
    import time

    import homebackup.typeload as tl
    monkeypatch.setattr(tl, "TYPE_TIMEOUT", 0.2)
    t = load_one(tmp_path, "import time\ndef steps(item, ctx):\n    time.sleep(3)\n    return []\n")
    for _ in range(2):
        with pytest.raises(PlanError) as e:
            t.steps({"id": "a"}, {})
        assert e.value.code == "type_timeout"
    start = time.monotonic()
    with pytest.raises(PlanError):
        t.steps({"id": "a"}, {})
    assert time.monotonic() - start < 0.1  # failed fast, no new thread


# --- choke point ---------------------------------------------------------------------------------------------------------
def load_one(tmp_path, plan):
    make(tmp_path, plan=plan)
    return load_approved(tmp_path)["mine"]


@pytest.mark.parametrize("body", [
    "raise ValueError('nope')",
    "raise __import__('homebackup.plans', fromlist=['x']).PlanError('program_not_allowed')",
    "return [{'title': 'x', 'argv': ['rsync'], 'bad': object()}]",
    "return 'not a list'",
    "return [{'argv': ['rsync']}]",
])
def test_misbehaving_steps_become_type_failed(tmp_path, body):
    t = load_one(tmp_path, f"def steps(item, ctx):\n    {body}\n")
    with pytest.raises(PlanError) as e:
        t.steps({}, {})
    assert e.value.code == "type_failed"


def test_plain_string_preflight_is_wrapped_as_a_text_message(tmp_path):
    t = load_one(tmp_path, GOOD_PLAN + "def preflight(item, ctx):\n    return {'errors': ['broken'], 'notes': []}\n")
    assert t.preflight({}, {})["errors"] == [{"code": "text", "params": {"text": "broken"}}]


def test_folders_and_preflight_are_guarded_too(tmp_path):
    t = load_one(tmp_path, GOOD_PLAN + "def folders(item, ctx):\n    raise KeyError('x')\n"
                 "def preflight(item, ctx):\n    return 5\n")
    for fn in (t.folders, t.preflight):
        with pytest.raises(PlanError) as e:
            fn({}, {})
        assert e.value.code == "type_failed"


def test_a_hanging_type_times_out_and_the_event_loop_stays_responsive(tmp_path, monkeypatch):
    import homebackup.typeload as tl
    monkeypatch.setattr(tl, "TYPE_TIMEOUT", 0.5)
    t = load_one(tmp_path, "import time\ndef steps(item, ctx):\n    time.sleep(5)\n")

    async def go():
        ticks = 0

        async def ticker():
            nonlocal ticks
            while True:
                await asyncio.sleep(0.05)
                ticks += 1

        task = asyncio.create_task(ticker())
        start = time.monotonic()
        with pytest.raises(PlanError) as e:
            await asyncio.to_thread(t.steps, {}, {})
        task.cancel()
        return e.value.code, ticks, time.monotonic() - start

    code, ticks, took = asyncio.run(go())
    assert code == "type_timeout" and ticks >= 5 and took < 3
