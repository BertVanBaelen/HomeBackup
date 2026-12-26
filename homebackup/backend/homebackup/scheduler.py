"""Starts items on their cron schedule in the HA time zone, and catches up on a missed schedule once."""

import asyncio
import logging
from datetime import datetime, timedelta
from typing import TYPE_CHECKING

from croniter import croniter

from .models import Item
from .runner import Conflict

if TYPE_CHECKING:
    from .store import Store

log = logging.getLogger(__name__)


class Scheduler:
    def __init__(self, store: "Store"):
        self.s = store
        self.seen: dict[str, datetime] = {}  # first sighting of an item that never ran: nothing is missed before it

    def due_slot(self, item: Item, now: datetime) -> datetime | None:
        """The latest scheduled time at or before now, if no real run has started since (any result counts:
        a failed run is not retried every minute). Older missed times collapse into this one."""
        if not item.enabled or not croniter.is_valid(item.schedule):
            return None
        slot = croniter(item.schedule, now + timedelta(seconds=1)).get_prev(datetime)
        last = next(iter(self.s.history.for_item(item.id, 1, real=True)), None)
        since = last.started if last else self.seen.setdefault(item.id, now)
        return slot if slot > since else None

    async def tick(self):
        s = self.s
        s.publisher.refresh()  # every minute, so states lost in a Core restart come back; never waits for HA
        now = s.clock()
        due = sorted(((slot, item) for item in s.items.values() if (slot := self.due_slot(item, now))),
                     key=lambda d: (d[0], d[1].name))
        if not due:
            return
        try:
            devices = await s.devices()
        except Exception:
            log.exception("Could not list devices")
            devices = []
        for _, item in due:
            try:
                if s.held(item):  # stays due, so it runs on the first tick after the user agrees
                    continue
                # a missing drive or share keeps the item due, so it runs once the target appears
                if (await s.target_status(s.targets[item.target_id], devices)).ok:
                    s.runner.request(item.id, "scheduled")
            except Conflict:
                pass  # already queued or running: that run covers this slot
            except Exception:
                log.exception("Could not schedule %s", item.name)

    async def loop(self, interval: float = 60):
        while True:
            try:
                await self.tick()
            except Exception:
                log.exception("Scheduler pass failed")
            await asyncio.sleep(interval)
