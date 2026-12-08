# Proposal

## Why

Roadmap phase 8 (0.8.0). The product owner asked for a way to put a backup back and, after the analysis (`docs/superpowers/specs/2026-12-07-restore-analysis.md`), narrowed it to "a simple **copy all items back** way" (2026-12-07): one Restore action, on a target and on a History row, that copies every item's backed-up data back to where the item reads from. The backup holds the latest state only, so this restores the latest backup. The HA config folder and Immich are included but start unticked.

Restore inverts two promises the add-on made so far (sources are read-only; the target is never a source), so it needs its own policy, its own record kind and a safety floor that does not depend on the user being careful.

## What Changes

- A **Restore** action on the Targets page and on a History row. It opens a dialog that runs a **dry run** (per item: files to create, files to replace, bytes, free space, last run result), then asks for one **hold-to-confirm** for the whole restore.
- **Every item that writes to the target** is copied back to its source folder, with the HA config folder and Immich items unticked by default (the only per-item choice). Mirror items copy back with rsync; archive items (from `add-archive-output`) are extracted into a staging folder and copied back by the same rsync.
- A **safety floor**: replaced files go to an undo folder (`--backup --backup-dir`), nothing is deleted, the target is mounted read-only, and every write is confined by a separate **restore policy**.
- Restore runs through the one-at-a-time queue as its **own record kind**, so it never touches last success, schedule slots, pruning, hooks, the source preflight or the `min_free` check of a backup.
- **Read-write maps** for `/homeassistant`, `/media`, `/share` and `/backup` in `config.yaml`; the promise "sources are read-only" becomes "read-only except during an explicit restore", reworded in DOCS, README and the Settings text.
- The **written restore guide** (disaster recovery without HomeBackup, and the recovery chain through a Home Assistant backup) in DOCS.md.
- The Test-target hazard (it mounts a real target's mount point) is fixed in `release-0-6` and is a prerequisite.

Not in this change: browsing a backup, restoring a path or a file, restoring into a new folder, restoring older points, deleting files to match the backup, restoring from object storage (0.9.0), staging an HA backup tar for HA's own restore, restoring user-type items (design D5), an in-app "undo restore" button.

## Capabilities

### New Capabilities
- `restore`: copying all of a target's items back to their sources, safely.

### Modified Capabilities
- None. The delta here is a new capability. `release-0-6` and `add-archive-output` define the pieces it builds on (step roles, archive items).

## Impact

- New: restore plan builder, `restore_error` policy, restore endpoints and record kind, the Restore dialog, DOCS restore guide.
- Changed: `config.yaml` (maps `rw`, `backup_exclude` if it works), `plans.py` (read-only mount mode), `runner.py` and `history.py` (record kind), `store.py`, `policy.py`, `scheduler.py` (a restore holds the queue), frontend Targets and History pages, i18n, DOCS.md, README.md, CHANGELOG.md, ROADMAP.md.
- Behaviour users see: a Restore button, a dry-run summary, an undo folder under the add-on's config folder after a restore, and writable source maps.
- Depends on `release-0-6` (Test target fix 1.8, step roles 3.11, source real paths 3.8) and on `add-archive-output` for archive items.
