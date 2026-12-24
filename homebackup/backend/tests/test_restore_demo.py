"""The demo's seeded data must let a restore be tried: no root, no drive, simulated programs."""

import asyncio
import os

import pytest

from homebackup.restore import restorable
from homebackup.store import Store


def test_every_demo_item_is_offered_for_restore(store):
    offered = [r for target in store.targets.values() for r in restorable(store, target)]
    assert [(r.item_id, r.message) for r in offered] == [(i, None) for i in ("it3", "it4", "it1", "it2", "it5")]


@pytest.mark.skipif(os.name == "nt", reason="POSIX file semantics")
def test_a_plain_demo_item_can_be_dry_run_and_restored(tmp_path):
    s = Store.demo(tmp_path, start_running=False)  # the demo's own slow backups: a restore's copy does not take that long

    async def body():
        worker = asyncio.create_task(s.runner.worker())
        try:
            async def finished(run_id):
                while s.runner.busy():
                    await asyncio.sleep(0.01)
                return s.history.get(run_id)

            dry = await finished(s.start_restore("tg3"))
            return dry, await finished(s.start_restore("tg3", dry.id, ["it2"]))
        finally:
            worker.cancel()

    dry, real = asyncio.run(asyncio.wait_for(body(), 30))
    assert (dry.status, dry.message) == ("success", None)
    assert [(r.item_id, r.create, r.replace, r.bytes) for r in dry.restore] == [("it2", 1, 0, 8), ("it5", 1, 0, 8)]
    assert (real.status, real.message, real.files, real.bytes, real.undo) == ("success", None, 1, 8, None)
