# Phase 0.4: Scheduling, queue and hooks: implementation plan

**Goal:** HomeBackup runs items on their cron schedule, catches up missed runs once, keeps the single FIFO queue and Needs attention rules, and calls Home Assistant scripts when runs end.

**Specs:** `openspec/changes/add-scheduler/` and `openspec/changes/add-hooks/`. **Roadmap:** `docs/ROADMAP.md` phase 4. **Decisions:** `docs/DECISIONS.md` (Hooks, Concurrency, Needs attention, Missed runs).

**Stack:** Python 3.12, FastAPI, croniter (already a dependency), pytest + ruff; React/Vite, vitest + oxlint. No new dependency. No shell hooks.

## What already exists (0.3.3)
- `Runner`: FIFO `queue`, one worker, `request()` refuses duplicates with `Conflict`, trigger `scheduled` allowed.
- `Store.status()`: `queue`, `running`, `attention` (overdue rule). Dashboard shows the queue count, "Queued" per item and the Needs attention card.
- `Hooks` on items, `hook_*` in Settings, script pickers in the editor and Settings, `ha.scripts()`.
- Missing: nothing starts scheduled runs, nothing calls hooks.

## Files
| File | Change |
|---|---|
| `backend/homebackup/scheduler.py` | new: `Scheduler.tick()` / `loop()` |
| `backend/homebackup/ha.py` | `call_script()` |
| `backend/homebackup/models.py` | `script.*` validation |
| `backend/homebackup/runner.py` | call hooks after a run |
| `backend/homebackup/store.py` | `call_script`, `scheduler_enabled`, hook resolution |
| `backend/homebackup/main.py` | start the scheduler in the lifespan |
| `backend/tests/test_scheduler.py`, `test_hooks.py`, `test_ha.py`, additions to `test_runner.py` / `test_api.py` | tests |
| `frontend/src/pages/Dashboard.tsx` + i18n + test | queue position |
| `DOCS.md`, `CHANGELOG.md`, `config.yaml`, `main.py` version, `docs/ROADMAP.md` | 0.4.0 |

## Tasks (each: failing test first, then code, then the suite)

1. **Hook models.** Tests: `Hooks(on_success="light.x")` and `Settings(hook_failure="rm -rf /")` raise; `""`, `None`, `script.ok_1` pass; the API answers 422. Code: a shared validator in `models.py`.
2. **`ha.call_script`.** Test against a local `http.server` (the base URL is a module constant patched in the test): POST path, bearer token, JSON body; returns `None` on 200, an error string on 404/connection error, and one when there is no token. Code in `ha.py`.
3. **Hook resolution and calling.** Tests with a recording `store.call_script`: default from Settings, item override, empty = none, variables for success/warning/failure, no call for dry run and `cancelled`, a failing call logs WARN and keeps the result. Code: `Store.hook_for(item, result)`, `Runner._hook(run, item)` after the run is saved and `current` cleared, via `asyncio.to_thread`.
4. **Scheduler due rule.** Tests on the store clock: slot passed, nothing due, disabled/invalid cron, new item waits, three missed days → one submission, dry run ignored as reference. Code: `Scheduler.due()` with `croniter.get_prev`.
5. **Scheduler submission.** Tests: waits for a missing target and submits once it appears; ignores `Conflict`; submits in slot order; one failing item does not stop the others. Code: `Scheduler.tick()`, `loop()`.
6. **Lifespan.** `Store.scheduler_enabled` (false in demo); the lifespan starts and cancels the loop. App test: the real-store lifespan starts it, the demo store does not.
7. **Queue and attention tests.** API 409 on a duplicate; two items on one target run serially (exec call order mount/umount/mount/umount); attention: overdue, recent failure only, dry run ignored.
8. **Dashboard queue position.** Component test then code: a queued item reads "Queued · 2".
9. **Docs and release.** DOCS.md (schedules, catch-up, hooks and variables), changelog 0.4.0, `config.yaml` and API version to 0.4.0, roadmap phase 4 ✅, OpenSpec tasks ticked.
10. **Validation.** `pytest`, `ruff check`, `npm test`, `npm run lint`, `npm run build`.

## Out of scope
HA entities and next-run sensors (0.6), retries, parallel runs, shell hooks, a real-hardware or real-HA test (not possible here: the HA call is tested against a local server only).
