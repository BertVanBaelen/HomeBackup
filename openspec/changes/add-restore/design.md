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
A restore is not an item and not a `Trigger`. Adding `restore` to `Trigger` would leak into every place that treats "not a dry run" as "a real backup run" (`last_success`, the slot logic, pruning, hooks, the preflight, the free-space check); the analysis lists seven. A record kind (default `backup`) and a filter in each backup-bookkeeping query is smaller and safer than seven allow-lists, and each place gets one test that a restore changes nothing. The kind lives in the run's JSON only: no new column and no schema stamp bump, because 0.7.x inserts six values positionally and a seventh column would break every run after a downgrade. A restore record is keyed by its target's id.

### D2. The reverse copy is `<mount>/<target_path>/` to the item's source
For `rsync` and Immich items the restore command is one rsync from the item's folder on the read-only mounted target to the item's real source root, with `--backup --backup-dir=<undo>/<restore id>/<item>`, where `<item>` is the item id made safe for a path. Files that differ are replaced (no `--update`): the point of a restore is to replace a damaged file, which has a newer date. Nothing is deleted. Reason: it is the simplest command that matches "copy all items back" and the layout the backup writes.

### D3. Archive items extract to staging, then use the same writer
A compressed item's archive is extracted by a validated `tar -x` into `<data dir>/tmp/<restore id>/<item>/` (swept at start-up by `release-0-6` 3.9) and copied to the source by the same rsync as a mirror item. Reason: one writer to live data with one set of safety rules; GNU tar has no undo-folder equivalent. Cost: the dry run can only list the archive (`tar -t`), and staging needs space for the uncompressed data. [inference; confirmed by task 1.2]

### D4. The undo folder lives under `/config`
`/config/restore-undo/<restore id>/<item>/`, kept until the user removes it, shown in the result with its size and counted in the free-space check (product-owner question DR7 not yet answered; this is the analysis's recommendation). It is outside the source roots, so the next backup does not pick it up. It lives on the HA data partition, which `backup_exclude` may keep out of HA backups (task 1.2 verifies). Undoing a restore is by hand in the first cut (DOCS).

### D5. Which items are restorable
Items of the built-in `rsync` type and the Immich type. A user type's layout on the target is whatever its own rsync argv wrote, so HomeBackup cannot reverse it; its items are listed as "restored by hand" with a pointer to the guide. This narrows "all items" and is flagged for the product owner (DR8).

### D6. Items are ticked by risk, not by type alone
`/homeassistant` sources and Immich items start unticked because a running HA Core rewrites `.storage` and its database (restoring under it is unsafe, **[UNVERIFIED]**) and Immich's files must match its database dump. Other items start ticked. The dialog explains each unticked item in plain language.

### D7. A restore policy next to the backup policy
`restore_error` requires `-r -t -l --safe-links` and accepts a small allow-list: `-p -o -g --numeric-ids --chmod=ug-s` all or none (when the target's flags keep owners, and for archives), `-H` for archives, the target's `--modify-window=`, the exclude of an archive left in a mirror folder, `--backup`, `--backup-dir=` with the undo path, `--dry-run`, `--out-format=`, `--info=progress2`, `--outbuf=L` and `--stats`. Source is only below `<mount>/<target_path>/` (or the staging folder of an archive item); destinations are only the item's real source root and the undo folder. Never `--delete*`, `--remove-source-files`, `--inplace`, `-e`, `--mkpath`. The tar extract has its own allow-list (no absolute names, no `..`, no program-running options).

### D8. Read-only mount through the queue
`_core_before` takes a mode: drive `-o ro,noatime,nosymfollow,nodev,nosuid,noexec` and share `ro,nodev,nosuid,noexec` (no `nosymfollow`: the cifs and nfs mount helpers may refuse it), after the user's own mount options so ours win. A restore is a job of the one queue, so it waits its turn (the simplest form of "never unmount under a backup"). Holding a mount open across clicks is out of scope.

### D9. Dry run output
`rsync --dry-run --out-format="%i %l %n" --stats` from the target to the source, checked against the files that are there, gives the counts of files to create and to replace; the free-space numbers come from `shutil.disk_usage`, added up per filesystem. A parsing failure fails the item (`restore_unreadable`), never a guess. The dry run covers every restorable item, so ticks can change afterwards, and the start takes any non-empty subset of the items it got through. The same compare runs again right before each copy (for an archive on the staging folder, where links and undo space are checked), so queue time cannot make the numbers stale.

### D10. More refusals than the spec first named
An item changed since its last good backup (source, folder on the target or Compress), a backup after the dry run, changed commands to find, mount or unmount the target after the dry run (changed rsync flags are not refused: the compare that runs again before the copy uses them), and a mirror folder on the target that another item also writes into are refused: each would put something else back than what was shown.

### D11. Scheduled backups are held after an unfinished restore
Added while building. An incomplete source backed up on schedule would replace the only good copy (and with Delete on remove from it). So when a confirmed restore did not end in Success for an item (a Warning means files were not copied), scheduled backups of that item and of every item with the same, a parent or a child source fail with `restore_unfinished` until the restored item has its own Success or Warning backup, or a successful restore. Whether copying had started does not matter: an item that a cancelled or refused restore never reached still has the incomplete source it was to be restored for. The hold counts from the moment the restore is confirmed, so a backup that was already queued before it is held too. Manual runs are the user's own decision. An item whose restore always ends in Warning stays held until a manual backup. Deleting the restored item ends the hold, because a deleted item could never lift it. Retention keeps, per item, the newest confirmed restore record.

## Risks / Trade-offs

- **Writable source maps.** A bug or a wrong tick can overwrite live data. Mitigation: the safety floor (dry run, confirm, undo folder, no delete), the restore policy, unticked risky items, and a test that no destination outside the source root and the undo folder can be written.
- **The undo folder fills the HA data partition.** Mitigation: free-space check with margin, shown size, DOCS on cleaning it; `backup_exclude` if it works.
- **`--backup-dir` across filesystems is unverified.** Mitigation: task 1.1 verifies on a real HA before anything else is built on it.
- **Delete on the target empties the backup before the restore.** The next scheduled run of an item whose files were lost removes them from the target. Mitigation: a note in the dialog and the guide (switch the item off first); not prevented.
- **With Delete on the target off the backup still holds deleted and renamed files**, and a restore brings them back. HomeBackup cannot tell them from lost files. Mitigation: a note in the dialog and the guide.
- **A backup could write through a link on the target into a source**, now that sources are writable; `rsync --delete` would empty it. Mitigation: before every rsync step of a backup each folder below the mount point is checked and a link fails the run before any copy (`archive.refuse_links`); a compressed item already opens its folder without following links (in its real run; its dry run does not look). Backup mounts get no `nosymfollow` (untested on Home Assistant).
- **Owners and permissions of unchanged files** are reset to the backup's when the target keeps owners and for archives; the compare does not count them and the undo folder does not hold them. Mitigation: the guide says so.
- **Two targets on one drive** are not seen as the same folder by the overlap refusal (`shortcut:` comment). Mitigation: the guide says so.
- **A share swaps a folder for a link between the check and the program's open.** Not caught, in a restore or a backup, nor is a source folder swapped at that moment (`shortcut:` comments). Drives are mounted with `nosymfollow`.
- **A restored Home Assistant backup catches up missed schedules** before the user looks, over the copy on the target. Mitigation: the guide says to keep the target disconnected until the items are switched off, and to switch on only items that were restored with Success or copied back and checked.
- **Links** that are absolute or lead out of the folder are not restored (`--safe-links`), without a message.
- **No history** (reinstall): every item shows as never backed up, so nothing is offered; there is also no hold, so the scheduler would copy an empty folder over the only copy at the next slot. The guide says to switch every item off first and then copy by hand.
- **The demo on native Windows cannot restore:** the folder checks need POSIX, and no Windows path was added to the security code.
- **A partial or Recent copy restores an incomplete set.** Mitigation: the dry run shows the item's last result and the dialog says an Immich Recent copy is incomplete by design.
- **Permissions and owners are lost on exFAT, vFAT, NTFS and SMB targets** (the presets drop them). Mitigation: the dialog derives a note from the target's `rsync_flags`; DOCS says so.
- **Restored data under a running HA.** Mitigation: unticked by default, a restart note, and the guide's HA-backup route.
- **Mount hazard.** The Test-target defect (`release-0-6` 1.8) must be fixed first; otherwise a Test target press can pull the mount from under a restore.

## Migration Plan

1. 0.8.0 changes the maps to read-write, which Supervisor applies on update; DOCS and the changelog say so.
2. Rollback: reinstall 0.7.x; the undo folders stay in `/config` until removed by the user. Checked with 0.7.0's models and history code: restore records load (the new step roles are saved as none, unknown fields are ignored) and show as runs under the target's id without their per-item results. 0.7.0 has no hold, so scheduled backups of a half-restored folder run again. A restore still running at the downgrade is marked interrupted and saved without its restore details, so its hold is also gone after upgrading again.

## Open Questions

- DR5: read-write maps. Built that way; the product owner has not formally confirmed it.
- DR7: undo folder retention and cleanup. Built as kept until removed; not formally confirmed.
- DR8: user-type items left out of "all". Built that way; not formally confirmed.
- Whether `backup_exclude: [restore-undo/**]` works for this add-on (task 1.2).
