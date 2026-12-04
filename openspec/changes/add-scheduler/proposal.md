# Proposal

## Why

Since 0.3 a backup only runs when someone presses Run now. Items already store a cron expression and the Dashboard already shows a next run, a queue and a Needs attention card, but nothing starts a scheduled run. 0.4 makes HomeBackup run unattended (see docs/ROADMAP.md, phase 4).

## What Changes

- A scheduler checks every item's cron expression in the Home Assistant time zone at start-up and then every minute, and submits due runs to the existing runner with trigger `scheduled`.
- A schedule that was missed (add-on stopped, or the target was not there) is caught up once, however many occurrences were missed. A drive that is not plugged in or a share that is unreachable defers the catch-up until the target appears, instead of recording a failed run.
- The runner keeps its single FIFO queue and one run at a time. A request for an item that is already queued or running is refused (the scheduler ignores that refusal). Because only one run executes at a time, two items on the same target never touch it together.
- The Needs attention rule (first scheduled run after the last good run is more than `overdue_days` late) is written down as a requirement and covered by tests.
- Hooks are a separate change: `add-hooks`.

## Capabilities

### New Capabilities
- `scheduler`: due-run detection, catch-up and submission of scheduled runs.

### Modified Capabilities
- `backup-engine`: refusing duplicates and serialising same-target runs, and the overdue rule for Needs attention.

## Impact

- Backend: new `scheduler.py`, started from the app's lifespan next to the runner worker. No new dependency (croniter is already used).
- Demo mode and the test fixtures do not start the scheduler, so the frozen-clock samples stay stable.
- No API change: `/status` already carries `queue` and `attention`; runs already allow trigger `scheduled`.
