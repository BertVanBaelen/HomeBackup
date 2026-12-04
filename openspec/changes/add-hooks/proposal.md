# Proposal

## Why

Items and Settings already store hook script names (`on_success`, `on_warning`, `on_failure` per item, `hook_*` defaults in Settings), the editor and Settings screens pick them from HA's script list, and Plan preview shows which script a result would call. Nothing calls them yet. 0.4 makes the hooks fire, so a finished backup can notify the user (see docs/ROADMAP.md, phase 4, and DECISIONS.md "Hooks").

## What Changes

- When a real run ends, HomeBackup calls the matching Home Assistant script through the HA API (`script.turn_on` on the Supervisor proxy, which `homeassistant_api: true` already allows) with the variables `item`, `result`, `files`, `bytes`, `deleted`, `exit_code` and `message`.
- The script comes from the item's hook, or from the Settings default when the item's hook is unset; an empty item hook means no hook. Only `script.*` entity ids are accepted (validated on save and again before calling). There are no shell hooks.
- A hook that fails never changes the run's result: the error is written to the run's log as a warning.
- Dry runs and user-cancelled runs call no hook.

## Capabilities

### New Capabilities
- `hooks`: choosing and calling HA scripts when a run ends.

### Modified Capabilities
- None.

## Impact

- Backend: `ha.call_script`, hook resolution and calling in the runner, `script.*` validation in the `Hooks` and `Settings` models. No new dependency and no API change.
- Demo mode calls a no-op script function.
- Out of scope: script results feeding back into the run, retries, and HA entities (0.6).
