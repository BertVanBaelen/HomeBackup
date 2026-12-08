# Restoring a backup: analysis

Status: **analysis for decision, not an approved design.** No code, no plan, no OpenSpec change yet. Companions: `2026-12-07-r2-target-analysis.md`, `2026-12-07-archive-analysis.md`. Placement: its own 0.x version (0.8.0) before the 1.0 final check, per the product owner's answer of 2026-12-07 (see below and `docs/ROADMAP.md`).

Evidence labels: **[code path:line]** read in this repo on 2026-12-07; **[src: name]** from a primary page opened on 2026-12-07 (list at the end); **[UNVERIFIED]** not yet read or run; **[inference]** my reasoning from the other two.

The request, as given (Dutch): "investigate restoring a backup". Nothing more was said, so section 1 is an open question.

## Product-owner input, second answer (2026-12-07): "a simple 'copy all items back' way"

This narrows the feature a lot and settles DR1. The first cut becomes **one Restore action that copies every item's backed-up data back to where the item reads from**, with no browsing and no choices about the destination. The backup browser and "restore into a new folder" (L1, L2) move to "later".

| In the first cut (0.8.0) | Not in the first cut |
|---|---|
| A **Restore** button on a target and on a History row. The History row only names the target and the item; the action is the same | Browsing a backup, picking paths, choosing a destination, restoring one file |
| Every item that writes to that target is copied back, using the item's own definition from the config | "Make it exactly like that point" (deleting newer files) |
| Mirror items: rsync from the target into the item's source folder. Archive items (see the archive analysis): extract into a staging folder, then the same rsync into the source folder, so one writer with one set of safety rules does every live write [inference] | Restoring into a new folder (L2) |
| A dry run first: per item, files to create and replace, bytes, free space and the item's last run result. Then one hold-to-confirm for the whole restore | Per-root rules beyond the two flagged items below |

**Safety floor that stays**, because it prevents data loss and is cheap in this shape:
- Replaced files go to an undo folder (`--backup --backup-dir`), so a restore can be undone by copying that folder back. Nothing is deleted: files created after the backup stay. Files that differ are replaced, not skipped with `--update`, because a damaged file has a newer date and replacing it is the point of a restore (my call). How `--backup-dir` behaves across filesystems is **[UNVERIFIED]** (spike).
- A restore policy separate from the backup policy: the only source is below the target's item folder (read-only mount, the symlink rules of finding 7), the only destinations are the item's own mapped source root and the undo folder. The backup policy stays as it is.
- It runs through the queue as its own record kind (finding 5 and 5.1): no hooks, no source preflight, no effect on schedule slots or "last success".
- Read-write maps for the source roots (DR5): "sources are read-only" becomes "read-only except during an explicit restore". The request needs this, so it is no longer a separate choice.

**Which point?** The backup holds the latest state only, and the archive feature is latest-only too, so the button reads **Restore latest backup**. A History row that is not the newest successful run of its item shows it disabled, with the reason. Older points come later (dated archives, a versioned Hetzner bucket).

**Two items inside "all" are risky in place** (DR6): the HA config folder (Core rewrites `.storage` and its database while running; restoring under a running Core is unsafe **[UNVERIFIED, no statement found]**) and Immich (its files must match its database dump; Immich's own restore handles that). Proposal: both are listed in the dry run with the reason and start **unticked**, the only per-item choice in the dialog. For Immich the files and the dump go back where they came from, and the dialog names Immich's own database restore as the last step.

**Still true:** HomeBackup must be running to press the button, and it needs its item list. After a lost host the route is finding 8 (restore the HA backup, HomeBackup returns with its items) plus the written guide (L0), which stays part of 0.8.0.

## Product-owner input, first answer (2026-12-07), and where it conflicts with the facts

*Partly superseded by the second answer above (new folder first, browsing, the per-root rules). The facts below still hold.*

The product owner's answer: **open a backup (also from History) and press a Restore button that sets the data back to that point.** So: two entry points (a backup, browsed from its target, and a History row) and one action. Three things must be true for that button to be honest, and today only one is.

**1. A point has to exist, and for a mirror it usually does not.** An rsync mirror holds the latest state only; a History row records a run (counts, log, last 20 lines), not a copy of the data [models.py:58-69]. Restoring "the Tuesday run" from a mirror is impossible once a later run has overwritten it. What "that point" can mean depends on how the item is stored:

| How the item is stored | What a History row can restore |
|---|---|
| rsync mirror (Generic, Immich Full or Recent) | Only the **newest successful run**; older rows say "the backup now holds a later state" |
| Compressed archive, keep N (archive feature) | Each archive still on the target is one restore point |
| Compressed archive, latest only | Only the newest |
| Hetzner Object Storage with versioning on | Any point inside the lifecycle window (rclone can read old versions, **[UNVERIFIED]**) |
| Cloudflare R2 | Latest only (no versioning); one older generation if `--backup-dir` is used |
| Hetzner Storage Box | Latest only in HomeBackup's eyes; Hetzner's own snapshots are restored in Hetzner's console |

So the Restore button on a History row is enabled only when the data for that run still exists, and otherwise says why. This is also why restore cannot ship before the archive feature (or another way of keeping versions).

**2. "Set it back" means overwriting live data, which is the L4 this document recommended against.** The product owner wants it, so this is the safest shape that gets there. It is a proposal:
- **Never one click.** The Restore dialog asks what (the whole item, or chosen paths) and where: **a new folder** (the default, L2) or **back where it came from**. For "back", a dry run lists the files that would be overwritten, created and, if asked, removed; then hold-to-confirm.
- **An undo folder.** Before rsync replaces a file, it moves the old one to an undo folder (`--backup --backup-dir`), so a restore can itself be undone. No `--delete` by default: files newer than the backup stay. "Make it exactly like that point" (delete newer files) is a second hold-to-confirm, and the deleted files go to the undo folder too. The undo folder needs a free-space check and a retention rule. How `--backup-dir` behaves across filesystems and together with `--delete` is **[UNVERIFIED]** (spike).
- **Writable maps.** `/homeassistant`, `/media`, `/share` (and `/backup` for HA tars) would have to become read-write in `config.yaml`. A map is all or nothing, always on, not per restore. The promise "sources are read-only" then becomes "read-only except during an explicit restore", a rule rewording like the privacy one. The rating is not affected (the add-on already has `full_access`, section 3), so this is a blast-radius decision (DR5).
- **A restore policy that confines the destination** to the item's own source folder (real path, and unchanged since the backup was made) plus the restore and undo roots, and nothing else. The backup policy stays exactly as it is.
- **What in-place cannot safely be, first version:** (i) the HA config folder while HA runs: Core rewrites `.storage` and the database continuously, and restoring them under a running Core is unsafe **[UNVERIFIED, no statement found]**; for HA data the right routes are HA's own backup restore (L3) or a restore into a new folder. (ii) Immich: its database and files must match, and its own restore flow handles that (finding 3). So in-place applies first to plain folders (`/media`, `/share`, documents); `/homeassistant` and Immich get "restore into a new folder" plus the written guide until a spike shows more is safe (DR6).

**3. The entry points.** A History row identifies an item and a run; browsing a backup is keyed by target and path (finding 7 and 5.1). Both end in the same Restore dialog.

Placement (DR4): answered, its own 0.x version (0.8.0) before 1.0. My ordering call: archives (0.7.0) first, restore second, cloud targets (0.9.0) third, with restore-from-cloud part of the cloud version. The written guide (L0) is documentation and may land earlier.

## 0. Read first: eight findings that change the request

1. **In the disaster that matters most, HomeBackup is not running.** If the HA host or its disk is lost, the add-on is gone with it; the backups sit on a USB drive, a NAS share or (if R2 is built) a bucket. What saves the user then is that the copies are **plain files in a documented layout** plus a written procedure, not an in-app Restore button. Today DOCS.md has one sentence on restoring Immich [code homebackup/DOCS.md, "Restoring:"] and nothing for HA data or other items. This is the cheapest and most valuable restore work.
2. **Restore inverts two safety promises, so it cannot be a backup type or an item.** Sources are mapped read-only [homebackup/config.yaml `map:`; DOCS "never writes to a source"], and the policy refuses the target as an rsync source [policy.py:98-100 `rsync_target_as_source`] and requires every rsync destination to be under the mount [plans.py:92-94]. Restore reads the target and writes toward the sources' world. It needs its own flow and its own policy.
3. **In-place restore is where data is lost.** rsync overwrites newer files by default, and `--delete` removes files created after the backup, which the man page calls "can be dangerous" [src: rsync man page]. Immich's database and files must match the state at the time of the dump [src: Immich docs]. A full HA restore stops the add-ons and uninstalls every add-on that is not in the backup, possibly HomeBackup itself [src: Supervisor `backups/manager.py`]. So the default must be: restore into a new, empty folder, overwrite nothing.
4. **Not every backup is a restorable backup.**
   - Immich **Recent** copies only a time window [code types/immich/plan.py:81-93]. A Recent copy alone cannot rebuild a library: older assets are missing while the database dump still refers to them [inference from Immich docs: files must match the dump]. (There is no `--delete`, so the Recent copy also accumulates everything modified since the first run, not one window; the incompleteness claim holds for assets older than that.)
   - The target presets for exFAT, vFAT, NTFS and SMB use `-rt --no-perms --no-owner --no-group`; only ext4 and NFS use `-a` [code frontend/src/pages/Targets.tsx:19-24; the sample targets in fixtures.py:54,58 match]. What was copied to such a target has lost owner and modes; a restore creates files with default modes, and owner only if the restoring process is root [src: rsync man page; the exact loss on exFAT/vfat/NTFS is **[UNVERIFIED]** in the sources, the man page does not say].
   - A run that ended Warning or Failure leaves a partial copy. History stores counts, per-run logs and the last 20 output lines, but no file list [models.py:58-69]; there is no manifest of what a run copied and nothing marks a target folder as complete. The restore dialog can only say "last run: Warning, 3 days ago".
5. **A restore and a backup must never touch the same mount at the same time.** The mount point is one per target [plans.py:19-20 `mountpoint`], shared by every run, and every plan ends by unmounting it. A browse or restore that unmounts when it is done would pull the filesystem from under a running backup. Restore must go through the one-at-a-time queue. A related hazard exists **today**, and it is wider than it looks. Test target decides `temp = bool(t.password) or not t.id` [store.py:327] and mounts at `mountpoint(root, probe)` [store.py:331], and the probe's id is the real target's id unless `temp`. The Targets form always sends an `id` for a saved target and sends a password only when one was typed for an SMB target [frontend Targets.tsx:160-167, per review], so **every saved drive, every saved NFS target and every saved SMB target without a retyped password is tested at the real mount point**, using the *edited, unsaved* fields (a changed UUID or host puts a different device on the live mount point). Nothing checks `runner.current` or the queue, and the `umount` result is ignored [store.py:359-363]. What this does to a live run on Linux (stacked mounts, `umount` failing with EBUSY, rsync writing to the probe's device, `df` measuring the wrong filesystem) is standard mount behaviour but **[UNVERIFIED]** here. It belongs in `release-0-6` as a verification and a fix (always a temporary mount point for the probe, and refuse with 409 while a run uses or has queued that target), independent of restore.
6. **Restore needs history that rsync mirrors do not have.** The target holds the state of the last successful run, including damage that was copied over a good file (ransomware, a bad edit). Restoring "yesterday's version" is impossible. That ties restore to the archive feature (dated archives) and to R2's `--backup-dir` idea (see those analyses). Say so in the product, or the word "restore" promises more than the data can deliver.

7. **Backup content is untrusted input.** A NAS, a PC or a planted USB stick can write to the target, so a symlink inside a backup can point anywhere: a link `x -> /data` restored as `x/` would copy `/data/secrets` (share passwords) into `/config/restore`, which Samba or SSH users can read. The `sub_path` check "like `target_path`" is not enough, because it rejects only `..` segments [models.py:50-55]; `_resolve` for the source browser does check the real path [store.py:369-378] and the restore side needs the same discipline. rsync follows a symlink given as the source root itself [src: rsync man page, `--confine-root`; the exact version in the Alpine 3.24 image **[UNVERIFIED]**]. Rules for L1 and L2: resolve `<mount>/<target_path>/<sub_path>` and require the real path to stay inside the real `<mount>/<target_path>`; list with `scandir`/`lstat` and `follow_symlinks=False`, never `stat` through a link; mount read-only with `ro,nosymfollow,nodev,nosuid,noexec` where the kernel supports them; copy links as links, safely (`--safe-links` or `--munge-links`) rather than a bare `-l`; refuse a restore root that is itself a symlink (`lstat`).
8. **There is a second recovery route, and L0 must say it.** HA backups include add-ons and their `/data`, so restoring the HA tar on a new host brings HomeBackup back **with its targets and history** [src: HA backups docs, Supervisor `apps/app.py`; see the release analysis for what is included]. After that, the in-app restore (L1, L2) works for Immich media and every other item. So the order for a lost host is: new HA, upload the HA tar (key from the emergency kit), then HomeBackup is there again. L0 gets that chain first.

## 1. Intent and the open "why"

Two different needs hide in the word:

| Need | Typical moment | What it takes |
|---|---|---|
| **Disaster recovery** | New hardware, dead disk; the add-on does not exist yet | A written procedure per kind of data; copies that are readable without HomeBackup; for R2, a way to get objects back out |
| **Oops recovery** | A file, folder or config was deleted or broken; HomeBackup is running | Browse a backup, pick a path, restore it somewhere safe, then copy it into place |

Open question for you (DR1): which of these do you mean, and what do you picture pressing? The recommendation below serves both, in two steps.

## 2. What exists today (verified in code)

- No restore code, endpoint or UI. `GET /browse` only lists the mapped source folders [main.py:178-185; store.py:369-379 `_resolve`]. Nothing lists a target's contents.
- `Trigger = scheduled | manual | dry_run` [models.py:10]. Run history is per item and has counts, not file lists.
- Mount options are hard-coded read-write: drive `rw,noatime` [plans.py:32], share `rw` [plans.py:35,37]. Note that a read-only mount is not a no-write guarantee: ext4 replays its journal on mount unless `noload` is set, NTFS and exFAT dirty-flag handling is unverified, and for cifs/nfs `ro` is enforced by the client only **[per review, UNVERIFIED]**. Say "does not write files", not "zero risk".
- Writable places inside the add-on: `/data` (history, secrets) and `/config` (the add-on's own config folder, which the user can reach through add-ons like Samba or SSH [general HA knowledge]); `homeassistant_config`, `backup`, `media` and `share` are mapped read-only [homebackup/config.yaml].
- Immich restore sentence in DOCS.md ("copy the media folders back and restore the newest dump with Immich's documented procedure").
- Hooks fire for real runs only; dry runs and cancels call none [runner.py:224].

## 3. What the research says

Home Assistant [src: HA developer docs (apps), Supervisor source, HA user docs]:
- Map types `homeassistant_config`, `app_config`, `all_app_configs`, `backup`, `share`, `media`, `data`; every map is read-only unless `read_only: false` (or the legacy `:rw` suffix). **Making a map writable changes the security rating by nothing**; the rating counts roles, privileged capabilities, AppArmor, ingress and host settings, not maps [src: Supervisor `apps/utils.py` `rating_security`]. **For this add-on the rating argument is moot anyway:** `full_access: true` [homebackup/config.yaml:26] sets the rating to its minimum in `rating_security`, and the add-on is also `privileged: SYS_ADMIN` [config.yaml:27-28]. So "costs nothing in rating" and "the rating would not warn anyone" carry no weight here, and the read-only maps are **policy, not a barrier**: an add-on with full access and SYS_ADMIN could mount the data partition read-write. Keep read-only sources as defence in depth, and decide DR2 and DR3 on blast radius (what can be overwritten if the add-on has a bug), not on the rating.
- Roles: `backup` adds the `/backups*` API; `manager` adds `/jobs/*`, `/mounts*`, add-on control and more (neither changes the rating of an add-on that already has full access, see below). Starting a restore with `background: true` returns a `job_id`, but **polling that job needs `manager`**.
- Backup API: list, `POST /backups/reload`, upload, `POST /backups/<slug>/restore/full` and `/restore/partial`. A full restore freezes the system, stops Core and the add-ons, restores, and uninstalls add-ons that are not in the backup. User docs: a restore can take about 45 minutes, needs internet and 2 GB free; backups are **encrypted by default**, the key is in the emergency kit; a key changed later does not open older backups; the documented route for a file is **Upload backup** in the UI with the .tar unmodified; a truncated copy fails with "unexpected end of data" (compare sizes).
- Whether a .tar copied into `/backup` appears by itself or needs `/backups/reload` **[UNVERIFIED]**. Whether editing files in the HA config folder while HA runs is supported **[UNVERIFIED]** (no statement found).

Immich [src: Immich administration docs; version not printed on the page; latest release then v3.4.2; the page says the restore process changed in v2.5.0]:
- Dumps are `UPLOAD_LOCATION/backups/*.sql.gz` (default: keep 14, daily 02:00; an unfinished dump ends in `.tmp`).
- Restore in the UI: Administration > Maintenance > Restore database backup (restore point, wipe, restore, migrate, health check, automatic rollback), or "Restore from backup" during onboarding. The command-line route starts with `docker compose down -v`.
- Files: `library`, `upload`, `profile` are critical; `thumbs` and `encoded-video` can be regenerated. Back up the database first and the files second, or stop the server; never modify the files except to back them up.

rsync [src: rsync man page, dated 2026-11-04]: `-a` is `-rlptgoD` (no `-H -A -X`); `--backup-dir` keeps overwritten files in one tree; `--update` skips receiver files that are newer; `--ignore-existing`, `--existing`, `--dry-run` (with `-i` the output is meant to match the real run); `--inplace` is unsafe when interrupted and must not be combined with `--update`; `--owner` only works as super-user; FAT has 2-second time resolution (`--modify-window`); a trailing slash on the source means "its contents", without it the folder itself lands inside the destination (the classic "restored into the wrong folder").

Prior art [src: each project's docs]: the Samba Backup add-on has no restore; the Google Drive Backup add-on copies a backup back into HA and the user restores in the HA UI; an rclone backup add-on is sync only; restic and borg restore into a chosen or empty folder (borg refuses a non-empty one) with a dry run first; Kopia browses a snapshot and restores to a chosen place. The common safe pattern: browse first, restore to a new place by default, dry run, explicit overwrite policy.

## 4. Goals, non-goals, anti-goals

**Goals**
- G1. A user can find out what a backup holds without any risk to it or to a running backup.
- G2. A user can get a file, a folder or a whole item copy back into a **new empty folder** with predictable result, and is told what was and was not preserved (modes, owners) and how complete the source copy is.
- G3. Disaster recovery works without HomeBackup: written steps per kind of data.
- G4. Restore code is held to a policy as strict as the backup policy, in the opposite direction.

**Non-goals**
- Restoring Immich's database, or driving HA's full restore (their own tools do that, with their own rollback).
- Overwriting live data in place, in the first versions. *(Reversed by the second answer: in place is the first cut, with the safety floor above.)*
- Point-in-time versions (needs archives or `--backup-dir`; separate analyses).
- Backup verification (checking a copy against the source) is a related idea and a separate change.

**Anti-goals**
- A button that can overwrite live HA config, Immich media or `/share` because someone picked the wrong folder. *(Second answer: the dry run, the confirmation and the undo folder are the guard; the two risky items start unticked.)*
- Starting an HA full restore from inside the add-on that it will uninstall.
- Weakening `rsync_target_as_source`, `destination_outside_target` or the read-only source maps to fit restore into the existing code.
- A restore that unmounts a target under a running backup.

## 5. Approaches (a ladder, cheapest and safest first)

| Step | What | Privileges | Risk | Verdict |
|---|---|---|---|---|
| **L0** | **Written restore guide** in DOCS.md and a pointer in the UI: the recovery chain first (new HA, upload the HA tar, HomeBackup returns with its targets and history, finding 8), HA backup tars (Upload backup in the HA UI, key from the emergency kit, onboarding on a fresh install), HA config files, Immich (files back, then Immich's own database restore), other folders; how to read USB/NAS copies on a PC; permission caveats per preset; R2 retrieval once R2 exists | none | none | **Do first.** Also a prerequisite for calling 1.0 complete. |
| **L1** | *Later, not in the first cut (second answer).* **Backup browser**: pick an item, HomeBackup mounts its target **read-only** through the queue and lists the item's folder; shows last run result and time | none (mount option `ro`) | low (mount hazard, finding 5) | Do with L2. |
| **L2** | *Later, not in the first cut (second answer).* **Restore to a new empty folder**: choose a path inside the backup, dry run first (files, bytes, destination free space), hold-to-confirm, rsync from `<mount>/<target_path>/<sub>/` into `/config/restore/<name>.partial/`, renamed to `<name>/` only when the copy succeeded (a cancelled or out-of-space restore must not leave a folder that looks complete); nothing is ever overwritten or deleted; the user then copies from there | none new: `/config` is already writable | low; main risk is filling the HA system disk [inference: `/config` lives on the HA data partition], so check free space first | Later (second answer). It was the first-round recommendation. |
| **L3** | **Stage an HA backup tar and let HA restore it**: copy the .tar into `/backup` and call `POST /backups/reload`; the user presses Restore in the HA UI | `backup:rw` map; `hassio_api: true` and `hassio_role: backup` (the rating is already minimal, so the cost is blast radius, not rating) | medium: a new privilege and a new API surface for a convenience that "Upload backup" already provides | **Only if a spike shows real value** (does HA need the reload? is the UI path painful?). |
| **L4** | Restore in place over live folders | rw maps on `/homeassistant`, `/media`, `/share` | high: a bug or a wrong click overwrites live data, and the rating would not warn anyone (it is already minimal) | **Wanted by the product owner (2026-12-07) and the first cut (second answer: "copy all items back").** In the shape described in the inputs above: dry-run summary, hold-to-confirm, undo folder, nothing deleted; the HA config folder and Immich start unticked. |

### 5.1 Shape of L1 and L2 (not a plan)

- **A restore is not an item.** A small separate flow: request = `{target_id, target_path, sub_path, destination root (from a fixed list), dry_run}`. Browsing is keyed by **target and path**, with the item only a shortcut that fills them in: a restore keyed by item fails after the item is deleted, after its `target_path` is edited, or on a freshly reinstalled add-on, which is exactly when a restore is wanted. `sub_path` gets the symlink-safe validation of finding 7, not just the `..` check of `target_path`.
- **Same queue, not the same bookkeeping.** The queue, the worker, progress, cancel and logging are reused; the item-run semantics are **not**. A new `Trigger "restore"` [models.py:10] would leak into every place that treats "not a dry run" as "a real backup run":
  - `last_success` and "needs attention" [store.py:193, 431-437]: a successful restore would hide an overdue backup.
  - The scheduler's slot logic [scheduler.py:30-32] would count a restore as covering the schedule slot, so the scheduled backup is silently skipped; the Conflict path does the same while an item is queued or running [runner.py:65-71, scheduler.py:51-52].
  - Per-item pruning [history.py:80-86]: restore runs push real backup runs out of history.
  - Hooks [runner.py:219-224]: the item's on_success script would announce "backup OK".
  - The source preflight [runner.py:113-114, `_gate`]: Immich's preflight fails with `immich_source_unreadable` [types/immich/plan.py:96-101], which would block a restore exactly when the source is gone.
  - The `df` step compares the **target's** free space with `min_free_bytes` [runner.py:168-174], so a nearly full backup target would refuse a restore that writes nowhere near it.
  So either every one of those places moves to an allow-list of backup triggers (`scheduled`, `manual`) or restore gets its own record kind and table with its own result, no hooks, no preflight and a free-space check on the restore root. My call: its own kind, shown in the History list with a label, because the allow-list touches seven places and one miss is a silent skipped backup. Browse goes through the worker, or is refused with 409 while anything runs or is queued (the simpler first cut). Holding a mount open across clicks would collide with the scheduler, and mounting per click is slow: decide between a short session with a timeout and a 409 while busy.
- **Mount read-only.** `_core_before` takes a mode: drive `-o ro,noatime`, share `ro` [plans.py:32,35,37 are hard-coded read-write today].
- **A restore policy, separate from the backup policy.** New `restore_error()` next to `rsync_error`: the only source is below `<mount>/<target_path>/`; the only destination is below the fixed restore root and must not exist or must be empty (created with an exclusive `mkdir` after an `lstat` of the restore root, which could itself be a symlink placed through Samba; refused otherwise); options default-deny with a **much** shorter list (`-r -t`, `--safe-links` or `--munge-links` instead of a bare `-l`, `--dry-run`, `--info=progress2`, `--outbuf=L`, `--stats`, `--numeric-ids` only if needed); **not `--mkpath`** (it silently creates missing parents [src: rsync man page], against the exclusive-mkdir rule); **never** `--delete*`, `--remove-source-files`, `--inplace`, `-e`, `--backup*`. The backup policy stays exactly as it is.
- **Space check before copying.** A dry-run `--stats` gives the byte total; compare with free space at the restore root minus a margin (proposal: the larger of 1 GiB and 10 % [inference, to be tuned]). Refuse with a clear message if it does not fit. This is the guard against filling the HA disk with a restored Immich library; large sets are better restored by the user to a drive of their own (L0 text).
- **Where restored files land.** `/config` is the add-on's own config folder (`addon_config:rw`) [config.yaml:19]. Whether it is part of every HA backup of this add-on is **[UNVERIFIED]** (check `backup_exclude` in the HA docs); if it is, a restored Immich library would bloat every later HA backup, and those backups land in `/backup`, which HomeBackup itself backs up. So: `backup_exclude: [restore/**]` in config.yaml if it works (spike S4), plus a decision on retention and cleanup of restore folders.
- **What the user is told, in the dialog:** the date and result of the source run; that owners and modes were not preserved when the target's flags say so (derived from `rsync_flags`), and that new files get the source's permissions masked by the umask and are owned by root [src: rsync man page `--perms`]; that the SAFE presets carry no `-l`, so symlinks were never backed up on exFAT or SMB targets; that an Immich Recent copy is incomplete by design; that HA backup tars are restored by HA, not by HomeBackup, with the steps (L0 text).
- **UI.** An entry from the item and from a History row; a tree of the backup (new endpoint, listing only below the item's folder, same style as the source folder picker); a destination line showing where the copy will appear and how to reach it; Dry run, then a hold-to-confirm Restore (the existing component). English and Dutch strings.
- **R2.** Once an object target exists, the restore (and its dry run) use `rclone copy` and `rclone lsf` in the restore policy; until then L0 text tells users how to fetch objects themselves.

## 6. Risks and open technical questions

| # | Risk | Evidence | Handling |
|---|---|---|---|
| 1 | Browse or restore unmounts a target a backup is using | [plans.py:19-20]; finding 5 | Queue it; one worker; test with a recording exec |
| 2 | Filling the HA system disk | `/config` location [inference] | Pre-check, margin, refuse; document large restores to the user's own disk |
| 3 | Restored permissions wrong | presets drop them [Targets.tsx:19-24] | Say so in the dialog; L0 text on fixing modes |
| 4 | Restoring from a partial or Recent copy | no manifest; Recent by design | Show last run status and mode; clear warning |
| 5 | Destination already exists or is non-empty | n/a | Exclusive create; refuse |
| 6 | Wrong folder level (trailing slash) | [src: rsync man] | The builder always produces `src/` to `dest/`; policy test for both shapes |
| 7 | `/config/restore` visibility and size on real HA | **[UNVERIFIED]** | Spike S4: write 1 GB there, reach it through Samba, watch disk use |
| 8 | Does HA need `/backups/reload` for a tar dropped in `/backup`? | **[UNVERIFIED]** | Spike S3, only if L3 is wanted |
| 9 | Test target mounts the real target's mount point and ignores the queue | [store.py:327-331,359-363], verified in code; effect on Linux unverified | Fix in `release-0-6`: always a temporary mount point; 409 while a run uses or queues that target; verify on real HA |
| 11 | Symlink in a backup leads outside the mount or the restore root | finding 7 | Resolve and confine paths, `follow_symlinks=False`, `ro,nosymfollow,nodev,nosuid,noexec`, safe links, `lstat` the restore root; a test with a planted `x -> /data` |
| 12 | A restore record leaks into backup bookkeeping (last success, schedule slot, prune, hooks, preflight, min free) | 5.1 | Own record kind; a test per place that a restore changes none of them |
| 13 | Partial restore folder looks complete | review | `.partial` then rename |
| 14 | Restored data bloats HA backups of this add-on | `addon_config:rw` | `backup_exclude` if it works (S4), cleanup policy |
| 10 | Restoring an HA tar needs the encryption key | [src: HA backups doc] | L0 text; HomeBackup cannot help with the key |

## 7. Phasing (if approved)

- **Now:** L0 (documentation) and a verification pass for the items above that are cheap to check (item 9).
- **Feature (0.8.0), the second-answer shape:** read-only mount mode, a restore plan builder and restore policy (mirror items: rsync back; archive items: extract to staging, then the same rsync), the undo folder, its own record kind `restore` (not a Trigger), one dry-run and one restore endpoint, read-write maps in `config.yaml`, UI (button on a target and on a History row, dry-run summary, unticked risky items, hold-to-confirm), i18n, tests: policy table tests for accepted and refused argv, plan tests per target kind, runner tests that restore never mounts read-write, always unmounts and never touches last success or the schedule slot, a test that nothing outside the item's source root and the undo folder can be written, a planted `x -> /data` symlink test.
- **Maybe:** L3 after spike S3.
- **Later:** L1 + L2 (browse a backup, restore a path into a new folder) once the simple restore has been used. **Not planned:** deleting newer files to match a point.

Test strategy beyond unit tests: spikes **S3** (HA picks up a tar in `/backup`?) and **S4** (restore folder visible and sized on a real HA), plus one manual disaster drill on a spare machine: install HA fresh, attach the USB copy, restore HA from the tar by the L0 steps, and time it. A restore guide that nobody has followed is untested documentation.

## 8. Decisions needed from the product owner

- **DR1. Answered (second answer):** one "copy all items back" action from a target or a History row, to the latest backup. Disaster recovery stays served by the written guide (L0).
- **DR2 (superseded by DR5 after the product-owner answer).** Where may a restore land? Recommendation: only `/config/restore/...` (no new privileges). Mapping `share` read-write would remove the defence-in-depth of read-only sources for `/share`, which is also a backup source (the rating is not a factor for this add-on, see section 3).
- **DR3.** Should HomeBackup ever stage an HA backup into `/backup` (L3), accepting a new map and role? Recommendation: not until a spike shows the HA UI path is genuinely painful.
- **DR4. Answered:** its own 0.x version (0.8.0) before the 1.0 final check; L0 (the written guide) is part of it and may land earlier.
- **DR5. Implied by the second answer (confirm).** Accept read-write maps for `/homeassistant`, `/media` and `/share`, and reword "sources are read-only" to "except during an explicit restore"? Without it, "set it back" cannot be built. Recommendation: yes, only together with the dry-run diff, hold-to-confirm and undo folder above.
- **DR6. Answered (2026-12-07):** "all items" includes the HA config folder and Immich; they are listed in the dry run with the reason and **unticked by default**; the user can tick them.
- **DR8 (new, from the OpenSpec change `add-restore`).** "All items" covers the built-in `rsync` and Immich items; user-type items are listed as "restored by hand", because their layout on the target is defined by the type. Acceptable?
- **DR7.** How long is the undo folder kept, and who cleans it? Recommendation: kept until the user removes it, shown in the Restore dialog with its size, and counted in the free-space check.

## Sources opened on 2026-12-07

Home Assistant: developers.home-assistant.io (redirects to contributors.home-assistant.io) app configuration and security pages, Supervisor API endpoints; github.com/home-assistant/supervisor (`apps/utils.py`, `backups/manager.py`, `api/middleware/security.py`); home-assistant.io/common-tasks/general (backups, restoring). Immich: docs.immich.app administration backup-and-restore; github.com/immich-app/immich `server/src/utils/database-backups.ts`. rsync: download.samba.org/pub/rsync/rsync.1. Prior art: github.com for thomasmauerer/hassio-addons (samba-backup), sabeechen/hassio-google-drive-backup, jcwillox/hassio-rclone-backup, restic, borgbackup, kopia.

## Review round (2026-12-07)

An independent adversarial review read this document against the code and the Supervisor source. Its code citations were checked and held (and the Test target claim was re-read in `store.py` and found correct and wider than first written). Folded in above: findings 7 and 8 (untrusted backup content and the symlink escape; the HA-tar recovery chain), the Test target hazard as a present defect, the correction that the security rating is moot for this add-on, the list of places a `restore` trigger would corrupt (last success, schedule slot, prune, hooks, preflight, min free) with the decision to give restore its own record kind, `.partial` restore folders, keying by target and path, `--mkpath` removed, safe link options, read-only mount caveats, `/config` and HA backups, and wording fixes. Still open: the browse lifecycle (session with timeout or 409 while busy), whether `backup_exclude` works, and the rsync version in the image for `--confine-root`.
