# Changelog

## Unreleased (after 0.7.0)
- **Compress: clearer failures.** A target that refuses to create the archive's temporary file or folder (read-only, no permission, an I/O error), or fails while the archive is flushed, now says "Writing to the target failed: <reason>. The previous archive is untouched." (new message `archive_write_failed`, with a Dutch text that has not had a native review) instead of "step failed, exit code -1" or "tar failed with exit code 0"; the write step then shows as failed (exit -1, since tar never ran), not as not run. A full target or an exhausted quota found when the file is created now gives the "target is full" message, as it already did when the file is flushed.
- **Compress: the sync warning wins.** When tar reports changed files (exit 1) and the target folder also cannot be synced after the replace, the run's message is the sync warning (a power loss could lose the new archive); the changed files stay in the tar exit code and the run log.
- **Compress: the checks of the target's mount point before mounting** (creating it, and looking for a leftover mount from an earlier run) no longer run on the thread that serves the UI. Other calls on the target's folder (creating the archive folder, removing leftovers, the rename) still do, so a dead share can still block the UI there.

## 0.7.0
Not checked yet (rows in `docs/VERIFICATION.md`, release task 7.3 and spikes 1.1 and 1.2): a compressed item has not been run on a real Home Assistant (a USB exFAT drive, a USB ext4 drive, an SMB share); the add-on image has not been run on aarch64 or built by hand from the real base image `ghcr.io/home-assistant/base-python:3.12-alpine3.24` (that image cannot be pulled on the machine it was written on; the CI image job builds it for amd64 and checks GNU tar and zstd, and passed on this version in pull request 4, but CI builds no aarch64 image); the compression ratio of a real Home Assistant configuration folder with its database has not been measured; and the product owner has not formally confirmed the design defaults (decisions DA2, DA9, DA8: tar.zst only, built-in rsync items only, no deduplicating tool).

- **Compress.** An item option, off by default. With it on, a run stores the item's source as one `tar.zst` archive on the target (`<item id>.tar.zst` in the item's folder) instead of mirroring it, to save space. Only the latest archive is kept. It works for the built-in rsync type only, never with *Delete on the target*, and not on a FAT32 (`vfat`) drive. `DOCS.md` explains what compresses (Home Assistant configuration, documents) and what barely does (media, Immich, Home Assistant's own backups: a source under `/media` or `/backup` gets a note), the free space needed while both archives exist, and its known limits.
- **An unreadable archive never replaces a good one.** The new archive is written under a temporary name, read back completely with `tar -t`, and only then renamed over the previous one. A failed, cancelled or unreadable run removes its temporary file and leaves the previous archive untouched; leftovers of an earlier run are swept at the start of the next one (only that item's). The folder on the target is opened without following links and the temporary file is created exclusively, so a link planted on the target is never written through.
- **Honest results.** tar exit 0 is Success. Exit 1 (a file changed while it was read, as a running database can) is a Warning, because the archive is not an exact copy. Anything else, a failed read-back, a full target and a file too large for the target's filesystem are a Failure with their own message. If the rename worked but the folder could not be synced afterwards, the run is a Warning (`archive_not_synced`): the new archive is in place. A run that did not replace the archive reports no size, and a failed read-back reports its own exit code. A dry run mounts the target, logs which archive it would write and which it would replace, and writes nothing.
- **tar is policed like rsync.** Every tar command goes through a default-deny check: only a short list of canonical long options, `--force-local` required, reading only below the item's source and writing only the one generated file. Options that run a program or delete or read elsewhere are refused, and a backup type can never run tar.
- **Sizes.** Run details and History show the archive's size and, when tar reported what it read, "about N %" of the source. The ratio is approximate (the uncompressed tar stream, including its headers and padding).
- **Size on the target.** The Dashboard shows, per item, what its newest good run left on the target: the archive's size and "about N %" of the source for a compressed item, "Synchronised: N GB" (rsync's own total file size) for the built-in rsync type and Immich full, and nothing for Immich recent, your own types or a run from before this version. The figure comes from the run, so it is as of that run and not the live size of the folder (`DOCS.md` states the limits). New API: `RunSummary.stored_bytes` and `ItemView.stored`. Checked against rsync's real output and in tests, not on a real Home Assistant.
- **The image** now holds GNU tar and zstd (on Alpine 3.24.4 amd64: GNU tar 1.35, zstd 1.6.0, 4320 KiB added). At start-up HomeBackup checks that `tar` is GNU tar and that `zstd` exists; if not, only the items with Compress on are refused.
- **Config version 2.** `compress` is stored in `homebackup.yaml`. A file written by 0.6.x loads with Compress off and is not rewritten until you save. After a save, 0.6.0 refuses the file (it reads only version 1): to go back, restore the backup made before the upgrade.
- **Known limits.** tar's error messages are matched in English (another language would give the general "tar failed" message); the `zstd` process of a cancelled tar can keep the target busy for up to about a second (the unmount is retried up to 5 times, 1 second apart; a target that stays busy longer stays mounted; the next run of any item on that target first tries to unmount it, and if it still cannot, that run fails with the mount error until the busy process ends or the add-on is restarted). Not in this version: zip, encryption, older versions of an archive, restoring an archive (planned for 0.8).
- **Dutch** texts were added for all of the above; like the earlier ones they have not had a native review.
- New API: `Item.compress`; `RunSummary.source_bytes` (and for a compressed run `bytes` is the archive's size and `files` is empty); plan steps carry the roles `fstype`, `sweep`, `archive`, `verify` and `replace` (`sweep` and `replace` run inside HomeBackup and have no command); message codes `compress_type`, `compress_delete`, `compress_item_id`, `compress_vfat`, `compress_media`, `archive_tools_missing`, `tar_shape`, `archive_folder_unsafe`, `archive_partial_exists`, `archive_inexact`, `archive_failed`, `archive_no_space`, `archive_too_large`, `archive_verify_failed`, `archive_replace_failed` and `archive_not_synced`.
- Internal: the CI image job fails unless `tar --version` in the image reports GNU tar and `zstd --version` runs.

## 0.6.0
Checks on a real Home Assistant (`docs/VERIFICATION.md`, release task group 1) are still being done; their results are added to that file as they come in.

- **Home Assistant entities.** Every item now has three sensors: `sensor.homebackup_<item id>_last_result` (`success`, `warning`, `failure` or `unknown`), `_last_success` (the end of the last good run, a timestamp) and `_next_run`. Use them in dashboards and automations; `DOCS.md` has an example automation and a dashboard card. They are refreshed after every run and every minute, so a Home Assistant restart heals itself. Dry runs never change them; a run you cancel counts as `failure` with the message `cancelled`. A deleted item's sensors are removed. Home Assistant being slow or away never delays a backup.
- **Old results are kept.** History pruning now always keeps each existing item's newest real run and newest good run, whatever the retention limits say, so Needs attention and the sensors never lose their source. Fix: 50 or more dry runs after the last real run no longer hide it (item status, Needs attention and the scheduler read only the 50 newest runs).
- **Safer upgrades.** A `homebackup.yaml` written by a newer HomeBackup is never loaded or overwritten: nothing runs, nothing is saved, and the Dashboard and Settings say why. Your history database is stamped with a schema version. `DOCS.md` explains what a Home Assistant backup of this add-on contains and how upgrades behave.
- **Settings that do what they say.** The log level setting now changes what the add-on logs, without a restart, and never writes a password or token at any level.
- **Test target** uses a mount point of its own and is refused (409 `target_busy`) while a run uses that target, so it can no longer disturb a running backup. A target whose rsync flags are not allowed now gets the readable `target_flags_not_allowed` answer instead of an error.
- **Passwords in mount options** (`password=…`, `pass=…`) are masked in the run log and the add-on log. Put a share password in the target's Password field instead: it is kept in a file only the add-on can read.
- **Source folders** are resolved to their real path before a run: a source that leads outside the folders Home Assistant shares with the add-on (through a symlink or `..`) is refused with a readable message.
- **Credentials and temporary files.** Share credential files are created with mode `0600` from the start, and `/data/tmp` is cleaned when the add-on starts.
- **Accessibility.** Every page passes an automated WCAG 2.2 check (axe) at three widths in both themes; run completion, save results and errors are announced to screen readers; tabs, sheets and hold-to-confirm work by keyboard; `docs/ACCESSIBILITY.md` lists the manual checks still to do.
- **First run.** An empty install shows a short guide (add a target, add an item, try a dry run) and every list has an empty state with the next action.
- **Dutch** texts were added for all of the above. A native review of every Dutch string is still open.
- New API: the 409 answer `target_busy`; message codes `target_busy`, `source_resolves_outside_roots` and `config_newer`; `ConfigStatus.message`; plan steps carry an optional `role` (`mount` or `umount`). The add-on version comes from the image build (`BUILD_VERSION`).
- Internal: CI (backend, frontend, API files up to date, accessibility matrix, add-on linter, image build), `.editorconfig`, plan steps have explicit roles, and a test fails when the version copies disagree.

## 0.5.0
- **Immich preset.** Pick Immich's media folder (`UPLOAD_LOCATION`) as the source. HomeBackup first copies every database dump Immich keeps in `backups/` (it makes no dump of its own and needs no Immich credentials), then the media. **Full** copies everything except `thumbs/` and `encoded-video/` (switch *Include thumbnails* on to copy those too). **Recent** copies the dumps and profile pictures in full and only files changed within the window (days or calendar months, by the file's modification time) from the other media folders.
- **Safety.** The source is checked before the drive is mounted. Deleting on the target needs proof that the source really holds photos, and is not offered in Recent mode. With no dump found, the run ends as a Warning, never Success. The check is repeated right before a deleting step.
- Recent mode lists files with a read-only `find` whose list is validated before `rsync` uses it. Plans can now include `find` steps (restricted to the source, no `-exec`/`-delete`).
- Plan preview and the item check show these findings.
- **Your own backup types.** Add a folder with `type.json` and `plan.py` to `types/` next to the config file; `TYPES_AUTHORING.md` is copied there and describes the contract. A type runs only after you approve it in Settings (hold-to-confirm, with the code shown first). Approval is tied to a fingerprint of both files; changing either asks again, and unapproved code is never imported. Calls into a type run off the main loop with a 10 second limit.
- **Policy for all types.** The source must be inside the mapped folders, rsync flags follow an allow-list, and user types may only run `rsync` and `find`. Existing items or targets with other sources or flags now show a plan error.
- **Overlap.** A deleting item is blocked (`overlap_delete`) while another enabled item on the same target copies into the same folder; other overlaps are warnings in the item check and plan preview. Disabled items do not count.
- New API: `GET /types/{id}/source`, `POST /types/{id}/approve`, `DELETE /types/{id}/approve`; `BackupType` has `description`, `state`, `error` (a message), `fingerprint`, `approved`.

## 0.4.0
- **Schedules.** Items run on their cron schedule in the Home Assistant time zone. HomeBackup checks at start-up and every minute, and catches up a missed schedule once. A new item waits for its next scheduled time. A scheduled run whose drive or share is not available waits instead of failing.
- **Queue.** One run at a time in a FIFO queue (the Dashboard shows each item's place). An item that is already queued or running is refused a second request.
- **Needs attention** shows items whose last good run is older than the overdue limit.
- **Hooks.** After a run ends, the default or per-item Home Assistant script for success, warning or failure is called through the HA API with `item`, `result`, `files`, `bytes`, `deleted`, `exit_code` and `message`. Dry runs and cancelled runs call no hook, a failing hook is only logged, and script ids are checked (`script.…`). No shell scripts.

## 0.3.3
- Fix: opening HomeBackup showed `{"detail":"Not Found"}`. Home Assistant's init system started the add-on without the image's environment, so the UI folder (and the Supervisor token) were missing. The add-on now starts through `with-contenv` and also finds the UI without the variable.
- Live progress uses polling (every 2 s during a run, 10 s otherwise) instead of a long-lived stream, which web proxies such as corporate gateways cut off (502 Bad Gateway).

## 0.3.2
- Fix: the add-on image now builds and runs on Home Assistant OS. The base image is declared in the Dockerfile (`build.yaml` is deprecated), the frontend builds on a glibc Node image, and the GNU `df`, util-linux `blkid`/`mount`/`umount` and `findutils` are installed (BusyBox's versions lack the options HomeBackup uses).
- Fix: the mount point under `/mnt/hb/` is created before mounting (runs and Test target).

## 0.3.1
- Pages slide left or right when you switch sections.
- Every tab-like choice (filters, Drive/Share, UUID/Label, SMB/NFS, language) uses the Kokonut swipe tabs.
- Dropdowns are restyled (shadcn/Radix Select in the HomeBackup look).
- New and edited targets open in a bottom sheet in the style of Kokonut's smooth drawer, with Test, Cancel and Save always visible.
- Schedules are picked with radio buttons (every hour, day, week or month, at a time); "Custom" still takes a cron expression.
- The source folder can be picked from a folder tree of the read-only folders Home Assistant shares with the add-on (/homeassistant, /backup, /media, /share). Files are shown; folders are picked.

## 0.3.0
- **Real backups for Generic rsync items.** Run now and Dry run execute a plan of allow-listed commands (find, mount, free-space check, rsync, unmount), one run at a time from a queue, with live progress and Cancel. The target is always unmounted.
- Results come from exit codes: 0 Success, rsync 23/24 Warning, anything else Failed. Each run keeps its steps, output and log; history is stored in SQLite with retention (runs per item, days).
- New screens: Item editor (checks before saving, next 5 runs), Plan preview, Run details with a searchable log, Targets (detected drives, Test target), Settings (default HA scripts, retention, language, config file status, backup types with Refresh).
- Section tabs use Kokonut's swipe tabs.

## 0.2.0
- Items, targets and settings are stored in `homebackup.yaml` (hand-editable; an invalid file keeps the last good config). Share passwords go in the add-on's private `/data` as credentials files and are never shown or logged.
- Drives are detected (`blkid`) and target status is live; Test target mounts, writes a probe file, checks free space and unmounts.
- The add-on maps `/homeassistant`, `/backup`, `/media` and `/share` read-only and gets mount privileges.

## 0.1.0
- First preview: Dashboard and History on sample data, theme and language (English/Dutch) follow Home Assistant.
- Run now and Cancel use hold-to-confirm, with one run at a time and a queue.
