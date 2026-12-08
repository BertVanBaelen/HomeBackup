"""Each item's state as three Home Assistant sensors, set through Core's REST states API (docs/DECISIONS.md)."""

import asyncio
import hashlib
import logging
import re
import urllib.error
from collections.abc import Callable
from datetime import datetime
from http.client import HTTPException
from typing import TYPE_CHECKING

from .models import Item, RunSummary

if TYPE_CHECKING:
    from .store import Store

log = logging.getLogger(__name__)
SUFFIXES = ("last_result", "last_success", "next_run")
SAFE = r"[a-z0-9]+(_[a-z0-9]+)*"  # what HA accepts in an object id: no leading, trailing or double "_"
HASHED = r"_h[0-9a-f]{8}$"


def slug(item_id: str) -> str:
    """A safe id is used as it is. Any other id is made safe and gets "_h" and 8 hex of its own hash, so two ids never
    share a slug (a safe id that looks hashed is hashed too) and no item's slug depends on another's."""
    if re.fullmatch(SAFE, item_id) and not re.search(HASHED, item_id):
        return item_id
    base = re.sub(r"[^a-z0-9]+", "_", item_id.lower()).strip("_") or "item"
    return f"{base}_h{hashlib.sha256(item_id.encode()).hexdigest()[:8]}"


def entity_ids(item_id: str) -> list[str]:
    return [f"sensor.homebackup_{slug(item_id)}_{s}" for s in SUFFIXES]


def item_states(item: Item, last: RunSummary | None, good: RunSummary | None,
                next_run: datetime | None) -> dict[str, dict]:
    """last: newest finished real run; good: newest success or warning. A cancelled run is a failure `cancelled`."""
    result, success, nxt = entity_ids(item.id)
    stamp = {"device_class": "timestamp"}
    return {
        result: {"state": last.status if last else "unknown",
                 "attributes": {"friendly_name": f"{item.name} last result", "item_id": item.id,
                                "message": last.message.code if last and last.message else ""}},
        success: {"state": (good.ended or good.started).isoformat() if good else "unknown",
                  "attributes": {"friendly_name": f"{item.name} last good run", "item_id": item.id, **stamp}},
        nxt: {"state": next_run.isoformat() if next_run else "unknown",
              "attributes": {"friendly_name": f"{item.name} next run", "item_id": item.id, **stamp}},
    }


class Publisher:
    """Sends every state, and removes those of deleted items, in a worker thread: Home Assistant being slow or away
    never holds up a run, the scheduler or the API. One pass at a time; a refresh during a pass is skipped (the
    scheduler refreshes every minute)."""

    def __init__(self, store: "Store", send: Callable[[str, dict | None], None]):
        self.s, self.send = store, send
        self.known: set[str] = set()  # entity ids set by this process
        self.task: asyncio.Task | None = None
        self.failing: str | None = None  # kind of the outage already warned about: refused or unreachable

    def refresh(self):
        if self.task and not self.task.done():
            return
        try:
            states = self.s.entity_states()
        except Exception:  # publishing is a view: it must never break its caller
            log.exception("Could not compute Home Assistant states")
            return
        self.task = asyncio.get_running_loop().create_task(asyncio.to_thread(self._pass, states))

    def _pass(self, states: dict[str, dict]):
        problem: tuple[str, str] | None = None  # (kind, text); an unreachable Core wins over a refused entity
        try:
            for entity_id, state in [*((e, None) for e in sorted(self.known - states.keys())), *states.items()]:
                try:
                    self.send(entity_id, state)
                except urllib.error.HTTPError as e:  # Core answered: one refused entity does not block the others
                    problem = problem or ("refused", f"{entity_id}: HTTP {e.code}")
                    continue
                if state is None:
                    self.known.discard(entity_id)
                else:
                    self.known.add(entity_id)
        except (OSError, ValueError, HTTPException) as e:  # Core unreachable or hanging, or a proxy answering badly: the rest waits
            problem = ("unreachable", str(e) or type(e).__name__)
        kind = problem[0] if problem else None
        if kind and kind != self.failing:  # once per kind of outage, not every minute, and a refused entity never hides an outage
            log.warning("Could not update Home Assistant entities: %s", problem[1])
        self.failing = kind
