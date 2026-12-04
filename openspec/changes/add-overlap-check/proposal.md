# Proposal

## Why

Two items can write into the same folder of one target. Runs are queued, so they do not conflict in time, but a `--delete` run wipes the other item's files. The old check compared the item fields only, counted disabled items and its banner text was stale. Design: `docs/superpowers/specs/2026-12-04-user-types-and-overlap-design.md` section 8.

## What Changes

- Overlap is derived from the plans (rsync destinations and whether they delete), per target, enabled other items only, path-segment based, case-folded unless the target is case-sensitive.
- Codes `overlap_shared`, `overlap_duplicate`, `overlap_deleted_by` (warnings) and `overlap_delete` (error) in the editor check and the plan preview.
- A run of an item with `overlap_delete` against an enabled item fails before anything is mounted.

## Capabilities

### New Capabilities
- `overlap`: detecting and blocking destructive shared destinations.

## Impact

- Backend: `overlap.py`, `store.check_item`, `runner._gate`, `Plan.notes` gets a level. Frontend: editor banner, plan preview, i18n.
- Out of scope: Dashboard badge, detecting the same volume under two target entries.
