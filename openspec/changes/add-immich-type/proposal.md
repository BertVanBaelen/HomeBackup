# Proposal

## Why

The Immich preset shipped in 0.5.0 without an OpenSpec change: only the design document `docs/superpowers/specs/2026-12-04-immich-preset-design.md` and the code exist, so the capability is missing from the main specs. This change is written afterwards, from that design and from `types/immich/` and `tests/test_immich.py`, so the behaviour that shipped is specified and archived like the rest. It adds no code.

## What Changes

- The built-in `immich` type (`homebackup/types/immich/`): copy Immich's media folder (`UPLOAD_LOCATION`) to a target with the database dumps first, in **Full** mode (everything, thumbnails and encoded video optional) or **Recent** mode (dumps and profile pictures in full, other files only when modified within a window).
- Recent mode lists the files with a read-only `find` whose output the runner validates and hands to `rsync --files-from`.
- A read-only source gate runs before anything is mounted and again before a deleting step; no database dump is never a Success.
- `find` steps are checked in `build_plan`: start paths inside the source, no `-exec`, `-delete` or other writing options.

## Capabilities

### New Capabilities
- `immich-type`: the Immich backup type, its plans and its safety checks.

## Impact

- Already shipped in 0.5.0: backend `types/immich/`, `plans.py` and `runner.py` (capture, source gate), `exec` (`stdout_to`), the editor hint, folder list and i18n, DOCS.md and CHANGELOG.md.
- Real-data verification of the preset is task 1.7 of `release-0-6`; this change records what the unit tests prove.
- Out of scope, as in the design: stopping Immich, creating dumps, restoring, windowing by capture date, deleting in Recent mode, verifying copies.
