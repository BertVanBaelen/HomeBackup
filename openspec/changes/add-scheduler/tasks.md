# Tasks

## 1. Scheduler
- [x] 1.1 `scheduler.py`: due rule with catch-up once, first-seen baseline, dry runs ignored; verify with unit tests on the injectable clock (slot passed, nothing due, disabled/invalid, new item, three missed days)
- [x] 1.2 Wait for the target; submit in slot order; ignore `Conflict`; survive errors; verify tests (missing drive then plugged in, already queued, error in one item)
- [x] 1.3 Start the loop from the app lifespan for the real store only (`Store.scheduler_enabled`); verify an app test

## 2. Queue and attention
- [x] 2.1 Tests for duplicate refusal (API 409), same-target serialisation, and the Needs attention rule (overdue, recent failure only, dry run ignored)

## 3. Integration
- [x] 3.1 Dashboard shows the position of a queued item; verify the component test
- [x] 3.2 Documented in DOCS.md and the changelog; version 0.4.0 (archive both changes with the OpenSpec archive step after the real-HA check)

## Workflow follow-up
- Check on a real HA instance: a schedule fires, a restart catches up once, and a drive plugged in later is picked up.
