import asyncio
import uuid
from pathlib import Path

from homebackup.models import RunDetail, StepResult
from homebackup.typeload import fingerprint, load_types, read_files


def load_approved(*dirs: Path, builtin: bool = False):
    """Loads user type folders the way an approving user would have: every folder approved as it stands."""
    approved = {}
    for d in dirs:
        for f in d.iterdir():
            if f.is_dir():
                approved[f.name] = fingerprint(read_files(f))
    return load_types([(d, builtin) for d in dirs], approved)


async def drain(store):
    """Runs the queue until nothing waits or runs."""
    worker = asyncio.create_task(store.runner.worker())
    while store.runner.queue or store.runner.current_item:
        await asyncio.sleep(0.01)
    worker.cancel()


def backed_up(store, item_id: str, **fields) -> RunDetail:
    """Saves a good real run of the item as it is configured now."""
    steps = [StepResult(**s.model_dump()) for s in store.plan_for(store.items[item_id]).steps]
    run = RunDetail(**{"id": f"{item_id}-{uuid.uuid4().hex[:8]}", "item_id": item_id, "trigger": "scheduled",
                       "status": "success", "started": store.clock(), "steps": steps} | fields)
    store.history.save(run)
    return run
