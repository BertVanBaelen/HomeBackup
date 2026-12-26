import asyncio
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
from helpers import drain
from test_cloud_target import R2

from homebackup.entities import entity_ids
from homebackup.models import Ack, Device, Item, RunDetail, Target, TargetIn
from homebackup.runner import Conflict
from homebackup.scheduler import Scheduler

TZ = ZoneInfo("Europe/Brussels")
SHARE, DRIVE = "tg3", "tg2"  # nas-backup (reachable) and usb-archive (label HB-ARCHIVE, unplugged)


def at(day: int, h: int = 3, m: int = 0, s: int = 0) -> datetime:
    return datetime(2026, 12, day, h, m, s, tzinfo=TZ)


def item(id="a", target=SHARE, schedule="0 3 * * *", **kw) -> Item:
    return Item(id=id, name=id, source="/media", target_id=target, target_path=id, schedule=schedule, **kw)


def add_run(store, item_id, start, status="success", trigger="scheduled"):
    store.history.save(RunDetail(id=f"{item_id}-{start:%d%H%M%S}-{trigger}", item_id=item_id, trigger=trigger,
                                 status=status, started=start, ended=start + timedelta(minutes=5)))


@pytest.fixture
def sch(store):
    """A store with no items or runs, a clock the test moves, and a scheduler on it."""
    store.cfg.config.items = []
    store.history.con.execute("delete from runs")
    store.now = at(5, 3, 0, 30)
    store.clock = lambda: store.now
    return Scheduler(store)


def queued(store):
    return list(store.runner.queue)


def test_a_passed_slot_is_submitted_once_as_scheduled(sch):
    s = sch.s
    s.cfg.config.items = [item()]
    add_run(s, "a", at(4, 3, 0, 5))
    asyncio.run(sch.tick())
    asyncio.run(sch.tick())
    assert queued(s) == [("a", "scheduled")]


def test_nothing_is_due_after_this_slots_run(sch):
    s = sch.s
    s.cfg.config.items = [item()]
    add_run(s, "a", at(5, 3, 0, 5))
    asyncio.run(sch.tick())
    assert queued(s) == []


def test_disabled_and_invalid_items_never_run(sch):
    s = sch.s
    s.cfg.config.items = [item("off", enabled=False), item("bad", schedule="not a cron")]
    add_run(s, "off", at(1)), add_run(s, "bad", at(1))
    asyncio.run(sch.tick())
    assert queued(s) == []


def test_a_new_item_waits_for_its_next_occurrence(sch):
    s = sch.s
    s.now = at(5, 10)
    s.cfg.config.items = [item()]
    asyncio.run(sch.tick())
    assert queued(s) == []
    s.now = at(6, 3, 0, 30)
    asyncio.run(sch.tick())
    assert queued(s) == [("a", "scheduled")]


def test_three_missed_days_are_caught_up_once(sch):
    s = sch.s
    s.cfg.config.items = [item()]
    add_run(s, "a", at(2, 3, 0, 5))
    s.now = at(5, 14)
    asyncio.run(sch.tick())
    assert queued(s) == [("a", "scheduled")]


def test_dry_runs_do_not_count_but_failures_do(sch):
    s = sch.s
    s.cfg.config.items = [item("dry"), item("fail")]
    add_run(s, "dry", at(2, 3, 0, 5)), add_run(s, "dry", at(5, 3, 0, 20), trigger="dry_run")
    add_run(s, "fail", at(2, 3, 0, 5)), add_run(s, "fail", at(5, 3, 0, 5), status="failure")
    asyncio.run(sch.tick())
    assert queued(s) == [("dry", "scheduled")]  # a failed run is not retried every minute


def test_a_missing_drive_waits_until_it_appears(sch):
    s = sch.s
    s.cfg.config.items = [item(target=DRIVE)]
    add_run(s, "a", at(2, 3, 0, 5))
    asyncio.run(sch.tick())
    assert queued(s) == [] and s.history.for_item("a")[0].started == at(2, 3, 0, 5)  # no failed run recorded
    s.exec.devices.append(Device(device="/dev/sdc1", label="HB-ARCHIVE", filesystem="ext4"))
    asyncio.run(sch.tick())
    assert queued(s) == [("a", "scheduled")]


def test_due_items_are_submitted_in_slot_order(sch):
    s = sch.s
    s.cfg.config.items = [item("late", schedule="30 3 * * *"), item("early", schedule="0 3 * * *")]
    add_run(s, "late", at(1)), add_run(s, "early", at(1))
    s.now = at(5, 4)
    asyncio.run(sch.tick())
    assert [i for i, _ in queued(s)] == ["early", "late"]


def test_an_item_already_queued_is_left_alone_and_others_continue(sch):
    s = sch.s
    s.cfg.config.items = [item("a"), item("b")]
    add_run(s, "a", at(1)), add_run(s, "b", at(1))
    s.runner.request("a", "manual")
    asyncio.run(sch.tick())
    assert queued(s) == [("a", "manual"), ("b", "scheduled")]


def test_an_error_in_one_item_does_not_stop_the_rest(sch):
    s = sch.s
    s.cfg.config.items = [item("a"), item("b")]
    add_run(s, "a", at(1)), add_run(s, "b", at(1))
    real = s.target_status

    async def flaky(t, devices):
        if flaky.calls == 0:
            flaky.calls += 1
            raise OSError("nope")
        return await real(t, devices)

    flaky.calls = 0
    s.target_status = flaky
    asyncio.run(sch.tick())
    assert [i for i, _ in queued(s)] == ["b"]


def test_daylight_saving_slot_in_the_ha_time_zone(sch):
    s = sch.s
    s.cfg.config.items = [item(schedule="30 2 * * *")]
    add_run(s, "a", datetime(2026, 3, 28, 2, 30, 5, tzinfo=TZ))
    s.now = datetime(2026, 3, 29, 12, tzinfo=TZ)  # 02:30 does not exist on 29 March; the day still gets a run
    asyncio.run(sch.tick())
    assert [i for i, _ in queued(s)] == ["a"]


def test_the_scheduler_loop_survives_a_failing_pass(sch):
    calls = []

    async def tick():
        calls.append(1)
        if len(calls) == 1:
            raise RuntimeError("boom")

    sch.tick = tick

    async def go():
        task = asyncio.create_task(sch.loop(interval=0.01))
        while len(calls) < 3:
            await asyncio.sleep(0.01)
        task.cancel()

    asyncio.run(go())
    assert len(calls) >= 3


# --- queue rules and Needs attention -------------------------------------------------------------
def test_a_duplicate_request_is_refused_and_leaves_the_queue_alone(store):
    store.runner.request("it5", "manual")
    with pytest.raises(Conflict):
        store.runner.request("it5", "scheduled")
    assert [i for i, _ in store.runner.queue] == ["it5"]


def test_items_on_one_target_run_one_after_the_other(store):
    async def go():
        worker = asyncio.create_task(store.runner.worker())
        store.runner.request("it2", "manual")  # music-to-nas
        store.runner.request("it5", "manual")  # ha-config, same target
        while len([c for c in store.exec.calls if c[0] == "umount"]) < umounts + 2:
            await asyncio.sleep(0.02)
        worker.cancel()

    before = len(store.exec.calls)
    umounts = len([c for c in store.exec.calls if c[0] == "umount"])
    asyncio.run(go())
    progs = [c[0] for c in store.exec.calls[before:]]
    assert progs == ["mount", "df", "rsync", "umount"] * 2


def attention(store):
    return [a.item_id for a in store.status().attention]


def test_overdue_after_overdue_days_without_a_good_run(sch):
    s = sch.s
    s.cfg.config.items = [item()]
    s.cfg.config.settings.overdue_days = 7
    add_run(s, "a", at(1, 3, 0, 5) - timedelta(days=3), status="warning")  # a warning counts as good
    s.now = at(5, 12)  # first slot after the last good run was 29 Nov 03:00: 6 days late
    assert attention(s) == []
    s.now = at(7, 12)
    assert attention(s) == ["a"] and s.status().attention[0].days_since_success == 9


def test_a_recent_failure_alone_is_not_overdue_and_dry_runs_are_ignored(sch):
    s = sch.s
    s.cfg.config.items = [item()]
    add_run(s, "a", at(4, 3, 0, 5))
    add_run(s, "a", at(5, 3, 0, 5), status="failure")
    assert attention(s) == []
    s.history.con.execute("delete from runs")
    add_run(s, "a", at(1) - timedelta(days=20), trigger="scheduled")
    add_run(s, "a", at(5, 3), trigger="dry_run")
    assert attention(s) == ["a"]


def test_many_dry_runs_never_hide_the_last_real_run(sch):
    """An item reads only its newest runs: 50 or more dry runs after the last real one must not change what it shows."""
    s = sch.s
    s.cfg.config.items = [item()]
    s.cfg.config.settings.overdue_days = 7
    add_run(s, "a", at(1) - timedelta(days=20), status="success")
    add_run(s, "a", at(1) - timedelta(days=10), status="failure")
    for i in range(60):
        add_run(s, "a", at(1) + timedelta(minutes=i), trigger="dry_run")
    s.now = at(5, 12)
    v = s.item_views()[0]
    assert v.recent == ["success", "failure"] and v.last_success == at(1) - timedelta(days=20)
    assert v.last_run.trigger == "dry_run"
    status = s.status()  # no error, and the item is overdue with its last real run as "last_run"
    assert [a.item_id for a in status.attention] == ["a"] and status.attention[0].last_run.status == "failure"
    assert sch.due_slot(s.items["a"], at(5, 3, 0, 30)) == at(5, 3)  # the failed run on 21 Nov is the last real one


# --- cloud targets -------------------------------------------------------------------------------
def test_a_due_cloud_item_is_queued_without_a_connection(sch):
    s = sch.s

    async def connect(host, port):
        raise AssertionError(f"a connection to {host}:{port}")

    s.port_check = connect
    s.cfg.config.targets.append(Target(id="tg_r2", **R2))
    s.cfg.config.items = [item(target="tg_r2")]
    add_run(s, "a", at(2, 3, 0, 5))
    asyncio.run(sch.tick())
    assert queued(s) == [("a", "scheduled")]


# --- data leaving: nobody agreed yet -------------------------------------------------------------
NET = Target(id="tg_net", name="box", kind="share", protocol="smb", host="u123456.your-storagebox.de", share="backup",
             username="u123456", rsync_flags="-rt", min_free_bytes=0)
PLAIN = "not encrypted: smb://u123456.your-storagebox.de/backup"


def trigger_of_runs(store, item_id):
    return [r.trigger for r in store.history.for_item(item_id)]


def test_an_unacknowledged_item_waits_and_catches_up_once(sch):
    s = sch.s
    s.cfg.config.targets.append(NET)
    s.cfg.config.items = [item(target=NET.id)]
    add_run(s, "a", at(1, 3, 0, 5))
    for day in (5, 6, 7):
        s.now = at(day, 3, 0, 30)
        asyncio.run(sch.tick())
        assert queued(s) == []
    next_run = entity_ids("a")[2]
    assert s.item_views()[0].next_run is None and s.entity_states()[next_run]["state"] == "unknown"
    s.acknowledge("a", "/media", PLAIN)
    assert s.item_views()[0].next_run and s.entity_states()[next_run]["state"] != "unknown"
    asyncio.run(sch.tick())
    asyncio.run(sch.tick())
    assert queued(s) == [("a", "scheduled")]


def test_only_an_item_that_needs_an_answer_waits(sch):
    s = sch.s
    s.cfg.config.targets += [NET, NET.model_copy(update={"id": "tg_sealed", "mount_options": "seal"})]
    pending = Ack(target_id=NET.id, source="/media", where=PLAIN)
    s.cfg.config.items = [item("pending", target=NET.id, ack=pending), item("note", target="tg_sealed"), item("lan")]
    for i in s.items:
        add_run(s, i, at(1))
    asyncio.run(sch.tick())
    assert sorted(i for i, _ in queued(s)) == ["lan", "note", "pending"]


def test_the_user_may_save_and_run_an_unacknowledged_item(sch):
    s = sch.s
    s.cfg.config.targets.append(NET)
    saved = s.save_item(item(target=NET.id))
    for trigger in ("manual", "dry_run"):
        s.runner.request(saved.id, trigger)
        asyncio.run(drain(s))
        s.now += timedelta(minutes=1)
    assert sorted(trigger_of_runs(s, saved.id)) == ["dry_run", "manual"]


def test_a_queued_schedule_does_not_start_after_an_edit_that_needs_an_answer(sch):
    s = sch.s
    lan = NET.model_copy(update={"id": "tg_lan", "host": "nas2.local"})
    s.cfg.config.targets += [NET, lan]
    s.cfg.config.items = [item("moved"), item("retargeted", target=lan.id)]
    for i in s.items:
        add_run(s, i, at(1))
    asyncio.run(sch.tick())
    assert len(queued(s)) == 2
    s.save_item(item("moved", target=NET.id), "moved")
    asyncio.run(s.save_target(TargetIn(**lan.model_dump() | {"host": "nas.example.com"}), lan.id))
    calls = len(s.exec.calls)
    asyncio.run(drain(s))
    assert len(s.exec.calls) == calls  # nothing was mounted or copied
    assert trigger_of_runs(s, "moved") == trigger_of_runs(s, "retargeted") == ["scheduled"]  # the old ones
    asyncio.run(sch.tick())
    assert queued(s) == []
    s.acknowledge("moved", "/media", PLAIN)  # still due: it runs on the next tick
    asyncio.run(sch.tick())
    assert queued(s) == [("moved", "scheduled")]
