# Design

## Context

State on 2026-12-08 (read in this repo; evidence in `docs/superpowers/specs/2026-12-07-restore-analysis.md`):

- Sources are mapped read-only (`homeassistant_config`, `backup`, `media`, `share`; `policy.SOURCE_ROOTS`); `addon_config` is read-write and appears at `/config`. The policy refuses the target as an rsync source and requires every rsync destination to be under the mount.
- The built-in `rsync` type and the Immich type both copy `<source>/` to `<mount>/<target_path>/` (Immich also excludes generated thumbnails unless asked and, in Recent mode, copies only a time window). So the layout of a mirror item on the target is `<mount>/<target_path>/` mirroring `<source>/`.
- There is one mount point per target, shared by every run; every plan ends by unmounting it. The queue runs one job at a time.
- A run record has `trigger` in `scheduled|manual|dry_run`; `last_success`, "needs attention", the scheduler's slot logic, per-item pruning, hooks, the source preflight and the `df`/`min_free` check all read it.
- History stores counts, a log and the last 20 output lines, not a file list. A mirror holds the latest state only.

Product-owner decisions of 2026-12-07: one "copy all items back" action from a target or History row, to the latest backup; the HA config folder and Immich included but **unticked by default** (DR6). Read-write maps are implied (DR5, to confirm).

## Goals / Non-Goals

**Goals:**
- One dry run and one confirmation put every ticked item back, with an undo folder and nothing deleted.
- Backup content is untrusted; every write is confined by a policy as strict as the backup policy, in the opposite direction.
- A restore never disturbs a backup's bookkeeping or its mount.

**Non-Goals:**
- Browsing, per-path or per-file restore, restoring into a new folder, older points, deleting files to match the backup, an in-app undo button, restore from object storage (0.9.0), staging an HA backup tar for HA's restore, restoring user-type items.

## Decisions

### D1. A separate flow and record kind, not a backup trigger
A restore is not an item and not a `Trigger`. Adding `restore` to `Trigger` would leak into every place that treats "not a dry run" as "a real backup run" (`last_success`, the slot logic, pruning, hooks, the preflight, the free-space check); the analysis lists seven. A record kind column (default `backup`) and a filter in each backup-bookkeeping query is smaller and safer than seven allow-lists, and each place gets one test that a restore changes nothing.

### D2. The reverse copy is `<mount>/<target_path>/` to the item's source
For `rsync` and Immich items the restore command is one rsync from the item's folder on the read-only mounted target to the item's real source root, with `--backup --backup-dir=<undo>/<restore id>/<item id>`. Files that differ are replaced (no `--update`): the point of a restore is to replace a damaged file, which has a newer date. Nothing is deleted. Reason: it is the simplest command that matches "copy all items back" and the layout the backup writes.

### D3. Archive items extract to staging, then use the same writer
A compressed item's archive is extracted by a validated `tar -x` into `/data/tmp/restore-<id>/` (swept at start-up by `release-0-6` 3.9) and copied to the source by the same rsync as a mirror item. Reason: one writer to live data with one set of safety rules; GNU tar has no undo-folder equivalent. Cost: the dry run can only list the archive (`tar -t`), and staging needs space for the uncompressed data. [inference; confirmed by task 1.2]

### D4. The undo folder lives under `/config`
`/config/restore-undo/<restore id>/<item id>/`, kept until the user removes it, shown in the result with its size and counted in the free-space check (product-owner question DR7 not yet answered; this is the analysis's recommendation). It is outside the source roots, so the next backup does not pick it up. It lives on the HA data partition, which `backup_exclude` may keep out of HA backups (task 1.2 verifies). Undoing a restore is by hand in the first cut (DOCS).

### D5. Which items are restorable
Items of the built-in `rsync` type and the Immich type. A user type's layout on the target is whatever its own rsync argv wrote, so HomeBackup cannot reverse it; its items are listed as "restored by hand" with a pointer to the guide. This narrows "all items" and is flagged for the product owner (DR8).

### D6. Items are ticked by risk, not by type alone
`/homeassistant` sources and Immich items start unticked because a running HA Core rewrites `.storage` and its database (restoring under it is unsafe, **[UNVERIFIED]**) and Immich's files must match its database dump. Other items start ticked. The dialog explains each unticked item in plain language.

### D7. A restore policy next to the backup policy
`restore_error` accepts `-r -t` and a small allow-list (`--safe-links` or `--munge-links` instead of a bare `-l`, `--backup`, `--backup-dir=` with the undo path, `--dry-run`, `--itemize-changes`, `--info=progress2`, `--outbuf=L`, `--stats`, `--numeric-ids` only if needed). Source is only below `<mount>/<target_path>/`; destinations are only the item's real source root and the undo folder. Never `--delete*`, `--remove-source-files`, `--inplace`, `-e`, `--mkpath`. The tar extract has its own allow-list (no absolute names, no `..`, no program-running options).

### D8. Read-only mount through the queue
`_core_before` takes a mode: drive `-o ro,noatime,nosymfollow,nodev,nosuid,noexec` and share `ro` (hard-coded read-write today). A restore is a queued job; if its target is in use by a running or queued backup it waits its turn (the simplest form of "never unmount under a backup"). Holding a mount open across clicks is out of scope.

### D9. Dry run output
`rsync -rn --itemize-changes --stats` from the target to the source gives counts of files to create (`+++++++++`) and to replace; the free-space numbers come from `df` on the destination and the undo path. A parsing failure shows "unknown" and blocks the confirm, never a guess.

## Risks / Trade-offs

- **Writable source maps.** A bug or a wrong tick can overwrite live data. Mitigation: the safety floor (dry run, confirm, undo folder, no delete), the restore policy, unticked risky items, and a test that no destination outside the source root and the undo folder can be written.
- **The undo folder fills the HA data partition.** Mitigation: free-space check with margin, shown size, DOCS on cleaning it; `backup_exclude` if it works.
- **`--backup-dir` across filesystems is unverified.** Mitigation: task 1.1 verifies on a real HA before anything else is built on it.
- **A partial or Recent copy restores an incomplete set.** Mitigation: the dry run shows the item's last result and the dialog says an Immich Recent copy is incomplete by design.
- **Permissions and owners are lost on exFAT, vFAT, NTFS and SMB targets** (the presets drop them). Mitigation: the dialog derives a note from the target's `rsync_flags`; DOCS says so.
- **Restored data under a running HA.** Mitigation: unticked by default, a restart note, and the guide's HA-backup route.
- **Mount hazard.** The Test-target defect (`release-0-6` 1.8) must be fixed first; otherwise a Test target press can pull the mount from under a restore.

## Migration Plan

1. 0.8.0 changes the maps to read-write, which Supervisor applies on update; DOCS and the changelog say so.
2. Rollback: reinstall 0.7.x; the undo folders stay in `/config` until removed by the user.

## Open Questions

- DR5: accept read-write maps (implied by the product owner's answer, to confirm).
- DR7: undo folder retention and cleanup (kept until removed is the working assumption).
- DR8 (new): is leaving user-type items out of "all" acceptable for the first cut?
- Whether `backup_exclude: [restore-undo/**]` works for this add-on (task 1.2).
