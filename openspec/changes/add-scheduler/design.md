# Design

## Context
`Runner` already owns a FIFO `queue`, a single worker and `request()` that raises `Conflict` for a duplicate. `Store` already has the clock (HA time zone), item views and `status()` (queue + attention). Only the trigger is missing.

## Goals / Non-Goals
**Goals:** unattended scheduled runs with catch-up, safe with the queue, testable without sleeping.
**Non-Goals:** a scheduler library, per-run retries, running items in parallel, "run missed schedules N times", HA entities (0.6).

## Decisions
- **One class, one pure check:** `Scheduler(store)` has `async tick()` (one pass) and `async loop(interval=60)`. Tests call `tick()` with the store's injectable clock. No scheduler dependency: croniter already gives `get_prev`.
- **Due rule:** for an enabled item with a valid cron, `slot` = the latest occurrence at or before now (time zone aware, so DST is handled by croniter). The item is due when `slot` is later than its *reference*. Reference = the start of its last non-dry-run run (any result), or, for an item with no run yet, the moment the scheduler first saw the item. So a new item waits for its next occurrence and a missed run is caught up once (only the latest slot counts).
- **Why any result counts as reference:** a failed scheduled run must not be retried every minute. The failure shows in the history and, after `overdue_days`, on Needs attention.
- **Target must be there:** before submitting, the target's live status must be OK (`Store.target_status`). Otherwise the item stays due and is checked again next tick, so plugging the drive in triggers the catch-up within a minute. This covers "when the target appears".
- **Submission:** due items are submitted ordered by slot, then name, through `runner.request(id, "scheduled")`. `Conflict` (already queued or running) is ignored: that run already covers the slot.
- **Start-up:** `tick()` runs once immediately, then every 60 s. The loop never dies on an error (it logs and carries on).
- **Same target:** the runner's single worker already serialises everything. This change adds a test, not code.
- **Demo/tests:** `Store.scheduler_enabled` is false for the demo store (fixed sample clock and seeded history), so the lifespan starts the loop only for the real store.

## Risks / Trade-offs
- [A drive never plugged in never runs and never records a failure] → the Needs attention card covers an item that has had a good run before; the Targets screen already shows the missing drive.
- [A restart within a minute of a slot, with the run not yet started] → the slot is simply due at the first tick after start-up.
- [Clock jumps back] → the reference is a past start time, so nothing re-runs.
