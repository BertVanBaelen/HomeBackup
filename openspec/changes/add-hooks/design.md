# Design

## Context
`Hooks` (item) and `Settings.hook_*` exist, as does `ha.scripts()` that already talks to the Supervisor proxy. The runner knows when a run ends.

## Goals / Non-Goals
**Goals:** call the right HA script with the run data, safely, with no effect on the run result.
**Non-Goals:** shell hooks, waiting for the script to finish, retries, per-step hooks.

## Decisions
- **Call:** `POST http://supervisor/core/api/services/script/turn_on` with `{"entity_id": "script.x", "variables": {...}}`. `turn_on` starts the script without waiting for it, so a slow script cannot hold up the queue. `ha.call_script` returns `None` on success or a short error string, like `ha.scripts` it never raises, and needs `SUPERVISOR_TOKEN` (outside HA it reports "Home Assistant API not available").
- **Seam:** `Store` takes a `call_script(entity_id, variables)` function (default `ha.call_script`), like `scripts`. Tests pass a recorder. The runner runs it in a thread (`asyncio.to_thread`) because the HTTP call is blocking.
- **Resolution:** `item.hooks.<key>`: `None` → the Settings default, `""` → none, else the id. Key by result: success → `on_success`/`hook_success`, warning → `on_warning`/`hook_warning`, failure → `on_failure`/`hook_failure`.
- **Variables:** `item` (the item's name), `result` (`success`/`warning`/`failure`), `files`, `bytes`, `deleted` (0 when unknown), `exit_code` (rsync's, null when none) and `message` (the result's message code, empty on success).
- **No hook for:** dry runs (nothing was backed up) and a run the user cancelled (`cancelled`).
- **Safety:** `script.<lowercase letters, digits, underscore>` only, checked by the models and again before the call. A failed call is logged as WARN in the run's log (`Hook script.x failed: …`) and a successful one as INFO. It never changes the result.
- **Timing:** the hook is called after the result is saved and the runner is free (`current` is cleared), so the queue is held for at most the 5 s HTTP timeout.

## Risks / Trade-offs
- [A hook failing silently] → the warning is in the run log shown in Run details.
- [Cannot be tested without HA] → the HTTP call is isolated in `ha.py` with a unit test against a local test server; end-to-end needs a real HA.
