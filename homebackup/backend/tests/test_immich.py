import asyncio
from datetime import datetime

import pytest

from homebackup.plans import build_plan
from homebackup.types.immich.plan import cutoff, preflight

FULL, RECENT = "it3", "it4"
LOCAL = datetime.now().astimezone()


def run(store, item_id):
    return asyncio.run(store.runner.execute(item_id, "manual"))


def argvs(store, prog):
    return [c for c in store.exec.calls if c[0] == prog]


def media(store):
    return store.sources["/media"] / "immich"


def test_full_copies_dumps_first_and_excludes_thumbs(store):
    plan = store.plan_for(store.items[FULL])
    own = [s.argv for s in plan.steps if s.origin == "immich"]
    assert own[0][-2].endswith("/backups/") and "--delete" in own[0]
    assert "--exclude=/backups/" in own[1] and "--exclude=/thumbs/" in own[1]


def test_recent_plan_lists_then_copies_from_the_list(store):
    own = [s for s in store.plan_for(store.items[RECENT]).steps if s.origin == "immich"]
    assert [s.argv[0] for s in own] == ["rsync", "rsync", "find", "rsync"]
    assert all("--delete" not in s.argv for s in own) and own[2].capture.name == "recent"
    assert "{file:recent}" in own[3].argv


@pytest.mark.parametrize("now,window,unit,expected", [
    (datetime(2026, 12, 4, 15, 0), 30, "days", "2026-11-04 00:00:00"),
    (datetime(2026, 3, 31, 9, 0), 1, "months", "2026-02-28 00:00:00"),
])
def test_window_maths(now, window, unit, expected):
    assert cutoff(now.astimezone(), window, unit).startswith(expected)


def test_delete_in_recent_is_a_plan_error(store):
    item = store.items[RECENT].model_copy(update={"delete": True})
    assert store.plan_for(item).error.code == "immich_delete_in_recent"


def test_unreadable_source_stops_before_mounting(store):
    import shutil
    shutil.rmtree(media(store))
    r = run(store, RECENT)
    assert r.status == "failure" and r.message.code in ("immich_source_unreadable", "immich_root_invalid")
    assert store.exec.calls == []


def test_recent_run_cleans_the_list_and_removes_temp_dir(store):
    r = run(store, RECENT)
    assert r.status in ("success", "warning")
    rsync = argvs(store, "rsync")[-1]
    assert rsync[rsync.index("--files-from") + 1].endswith("recent.list")
    assert any("files selected" in o for s in r.steps for o in s.output)
    assert not (store.data_dir / "tmp" / r.id).exists()
    assert "{file:recent}" in " ".join(c.msg for c in store.history.read_log(r.id) if c.level == "CMD")


def test_list_outside_the_source_is_refused(store):
    store.exec.find_output = [b"/etc/passwd"]
    r = run(store, RECENT)
    assert r.status == "failure" and r.message.code == "capture_invalid_path"
    assert len(argvs(store, "rsync")) == 2  # dumps and profile only, never the media copy
    assert store.exec.calls[-1][0] == "umount"


def test_find_exit_1_is_a_warning_and_still_copies(store):
    store.exec.on_call = lambda a: 1 if a[0] == "find" else None
    r = run(store, RECENT)
    assert r.status == "warning" and r.message.code == "list_partial"


def test_find_failure_fails_without_copying(store):
    store.exec.on_call = lambda a: 2 if a[0] == "find" else None
    r = run(store, RECENT)
    assert r.status == "failure" and r.message.code == "list_failed" and len(argvs(store, "rsync")) == 2


def test_failed_dump_copy_skips_media(store):
    store.exec.on_call = lambda a: 11 if a[0] == "rsync" else None
    r = run(store, FULL)
    assert r.status == "failure" and len(argvs(store, "rsync")) == 1


def test_no_dump_is_a_warning_never_success(store):
    for f in (media(store) / "backups").iterdir():
        f.unlink()
    r = run(store, RECENT)
    assert r.status == "warning" and r.message.code == "immich_no_dumps"


def test_no_dump_in_full_drops_delete_on_dumps(store):
    for f in (media(store) / "backups").iterdir():
        f.unlink()
    own = [s.argv for s in store.plan_for(store.items[FULL]).steps if s.origin == "immich"]
    assert "--delete" not in own[0]
    assert run(store, FULL).status == "warning"


def test_guard_rechecks_the_source_before_deleting(store):
    def vanish(argv):
        if argv[0] == "df":
            for f in (media(store) / "backups").iterdir():
                f.unlink()
    store.exec.on_call = lambda a: vanish(a)
    r = run(store, FULL)
    assert r.status == "failure" and r.message.code == "immich_no_dumps" and not argvs(store, "rsync")


def test_check_reports_folders_and_findings(store):
    c = store.check_item(store.items[RECENT])
    tags = {f.path.strip("/").split("/")[-1]: f.tag for f in c.folders}
    assert tags["backups"] == "full" and tags["library"] == "window"
    bad = store.check_item(store.items[RECENT].model_copy(update={"source": "/media/music"}))
    assert any(x.level == "error" and x.message.code == "immich_root_invalid" for x in bad.checks)


def test_delete_needs_media_evidence(store):
    ctx = {"list_dir": lambda p: [("upload", "dir"), ("backups", "dir")], "first_file": lambda p: False,
           "now": LOCAL}
    errs = preflight({"source": "/m", "immich_mode": "full", "delete": True}, ctx)["errors"]
    assert errs == [{"code": "immich_media_unverified"}]


@pytest.mark.parametrize("argv", [
    ["find", "/etc", "-print0"], ["find", "/media/immich", "-delete"],
    ["find", "/media/immich", "-exec", "rm", "{}", ";"]])
def test_find_is_hardened(store, argv):
    t = store.types["immich"]
    item = store.items[RECENT]
    t2 = type(t)(**{**t.__dict__, "steps": lambda i, c: [{"title": {"code": "x"}, "why": {"code": "x"}, "argv": argv, "capture": {"name": "recent", "root": i["source"]}}]})
    plan = build_plan(item, store.targets[item.target_id], {"immich": t2}, store.mount_root, "", False)
    assert plan.error.code in ("find_outside_source", "find_not_allowed")
