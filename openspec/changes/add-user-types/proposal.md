# Proposal

## Why

Phase 0.5 promises user-defined backup types (folders with `type.json` + `plan.py`). Today the loader imports any `plan.py` in the add-on's own process, runs it on the event loop, lets a folder replace a built-in, and `build_plan` only checks the program name. Running a user's code in a privileged add-on needs an explicit approval, one place that calls the code, and a build policy that holds for every type. Design: `docs/superpowers/specs/2026-12-04-user-types-and-overlap-design.md`.

## What Changes

- User types load from `/config/types/` (`HOMEBACKUP_TYPES`). A type is **not imported** until the admin approves its exact content (sha256 fingerprint over length-prefixed `type.json` and `plan.py`); approvals live in `/data/approved_types.json`. The module is built from the approved bytes.
- `POST /types/{id}/approve`, `DELETE /types/{id}/approve`, `GET /types/{id}/source`. Settings shows state, fingerprint, "Show code" and a hold-to-confirm Approve.
- Every call into a type goes through one choke point: off the event loop, ~10 s timeout (`type_timeout`), errors become `type_failed`, results are shape-checked. Importing counts as a call.
- Built-in ids `rsync` and `immich` cannot be overridden; load errors are coded messages; `BackupType` gains `description`, `state`, `fingerprint`, `approved`.
- Build policy for all types: `Item.source` inside the mapped roots, programs `rsync`/`find` only for types, rsync option allow-list (also for the target's rsync flags), rsync sources inside the item source.
- `TYPES_AUTHORING.md` with executable examples.

## Capabilities

### New Capabilities
- `user-types`: loading, approving, calling and constraining user backup types.

### Modified Capabilities
- `backup-engine`: the build policy applies to built-in types too.

## Impact

- Backend: new `typeload.py`, `policy.py`; changes in `plans.py`, `store.py`, `runner.py`, `main.py`, `models.py`. Frontend: Settings, editor, i18n, generated schema.
- Existing config with unusual target rsync flags or sources outside mapped roots now gives a plan error (accepted by the user).
- Out of scope: T2 worker, per-type settings (`contract: 2`), a "trust my edits" switch.
