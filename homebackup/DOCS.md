# HomeBackup

Back up Home Assistant, Immich and media folders to USB drives and network shares with rsync, and see every run from the HomeBackup panel in the sidebar.

## Version 0.5

- **Immich preset.** Choose the *Immich* type and select Immich's media folder (the one you set as `UPLOAD_LOCATION`) as the source.
  - Database dumps in `backups/` are copied first, all of them. HomeBackup makes no dump itself. Immich writes its dump daily at 02:00 by default, so schedule the item after that. Without a dump the run ends as a Warning.
  - **Full** copies everything except `thumbs/` and `encoded-video/` (they can be regenerated; *Include thumbnails* copies them too). **Recent** copies dumps and profile pictures in full and, from the other folders, only files **modified** within the window. The window uses the file's modification time, not the photo's capture date; Immich keeps the original file time for uploads in most setups, but an old photo that was only just uploaded can fall outside it. Use Full when in doubt.
  - Deleting on the target is only possible in Full mode, and only when photos are found in `upload/` or `library/`.
  - **Restoring:** copy the media folders back to `UPLOAD_LOCATION` and restore the newest dump with Immich's documented database-restore procedure.
- **Your own backup types.** A folder in `types/` next to the config file (`type.json` + `plan.py`) adds a type. `TYPES_AUTHORING.md` (copied into that folder) tells you or an AI how to write one. Press **Refresh** in Settings after changing a file.
  - **Approval.** A type's `plan.py` is Python that runs inside HomeBackup, so it does nothing until you approve it: Settings shows the code (*Show code*), you hold *Approve*, and HomeBackup remembers the fingerprint of exactly those two files. Any change, even one character, asks again. Without approval the code is never loaded and items of that type cannot run.
  - **What a type may do.** Only `rsync` and `find`, only on the mapped folders, with an allow-list of rsync options. This is a guard against mistakes, not a sandbox; approve only what you have read.
  - **Whoever can write to the add-on's config folder** (for example through the Samba or SSH add-on) can add types, but cannot get them run without your approval in the UI. They can still edit the config file itself.
  - A type cannot use the ids `rsync` or `immich`. User-type text is not translated. Types are loaded at start and on Refresh. A type that is removed or broken leaves its items in place; their runs fail with the reason.
- **Stricter plans for every type.** The source must be inside `/homeassistant`, `/backup`, `/media` or `/share`, and rsync flags of a target must be on the allow-list. An existing item or target that used something else now shows a plan error instead of running; change the source or flags to fix it.
- **Overlap.** An item that deletes on the target will not run while another *enabled* item on the same target writes into, or sits inside, the same folder; the run fails with a clear message (also for a dry run). Other overlaps (same folder, the other deletes, an identical copy) are warnings in the item check and plan preview. Disabled items are ignored.

## Version 0.4

- Items run on their schedule (cron, in the Home Assistant time zone). HomeBackup checks every minute and at start-up. A run that was missed while the add-on was stopped is caught up once, not once per missed slot. A new item waits for its next scheduled time.
- Runs go through one queue, one at a time. An item that is already queued or running is not queued again. If the target (drive or share) is not available, the scheduled run waits and starts when it appears. No failed run is recorded for that.
- **Needs attention** on the dashboard lists items whose last good run is older than the overdue limit (days) in Settings.
- **Hooks** call a Home Assistant script (`script.…`) after a run ends with success, warning or failure. Defaults are in Settings and each item can override or switch them off. The script gets these variables: `item`, `result`, `files`, `bytes`, `deleted`, `exit_code`, `message`. Hooks run through the Home Assistant API only, never a shell. They are skipped for dry runs and cancelled runs, and a failing hook is logged as a warning and never changes the run result.

## Version 0.3

- Items, targets and settings are kept in `homebackup.yaml` in this add-on's config folder (`/addon_configs/<slug>/`). You can edit it by hand; use **Settings › Check again** afterwards.
- Generic rsync items run for real when you start them (**Run now** or **Dry run**). See the [roadmap](https://github.com/BertVanBaelen/HomeBackup/blob/main/docs/ROADMAP.md).
- Sources are mounted read-only: `/homeassistant`, `/backup`, `/media`, `/share`.

## Run history and logs

- **Retention.** After every run HomeBackup keeps, per item, the newest **30 runs** (*Keep runs*) and removes runs older than **90 days** (*Keep days*); whichever limit is reached first removes a run, together with its run log. A run that is still running is never removed. Both limits are in Settings.
- **Log level.** *Log level* in Settings (info, warning or debug) sets what HomeBackup writes to the add-on's log (Settings › Add-ons › HomeBackup › Log). It applies as soon as you save, without a restart. At debug every run's log lines are written there too. The run log in Run details is always complete, at every level. No level writes a share password or the Supervisor token.

## Upgrades, downgrades and backups

- **What a Home Assistant backup of this add-on contains.** Both of its folders:
  - the **config folder** (`/addon_configs/<slug>/`): `homebackup.yaml` with your items, targets and settings, and your own types in `types/`;
  - the **private data folder** (`/data`): the **share credentials** (`secrets/`, the passwords of your SMB shares), the **run history** (`history.db` and the run logs in `logs/`) and your type approvals.
- **Home Assistant backups are encrypted by default.** Because a backup holds your share passwords, keep that encryption on and keep the backup's encryption key safe.
- **Upgrading** keeps all of this: a config file written by any released version (0.3.0 onward) loads unchanged and is only rewritten when you save.
- **Downgrading.** From 0.6.0 on, a version that finds a `homebackup.yaml` written by a newer HomeBackup (a higher `version` in the file) refuses it: it does not load it, runs with an empty configuration (nothing runs, no schedule fires), refuses every save and never overwrites the file. Settings shows that a newer HomeBackup wrote it, with the file's config version and the highest one this version reads. Install the newer version again, or restore the backup made before the upgrade. Versions 0.5.0 and older do not have this guard: they load a newer file, silently drop the settings they do not know and erase them on their next save.

## Why the add-on needs privileges

HomeBackup mounts your USB drives (found by UUID or label) and SMB/NFS shares itself, under `/mnt/hb/` inside the add-on. Mounting needs `SYS_ADMIN`, access to the block devices (`full_access`, `udev`), and AppArmor turned off. This lowers the add-on's security rating. HomeBackup only runs `mount`, `umount`, `blkid`, `df`, `rsync` and `find`, never through a shell, and it never writes to a source. Share passwords are stored in the add-on's private `/data` folder, never in `homebackup.yaml` or a log.

## Access

HomeBackup opens only through Home Assistant (Ingress) and is visible to administrators only. It has no login of its own and publishes no ports, and only Home Assistant's Ingress proxy can reach it.

## Privacy

HomeBackup talks to nothing outside your Home Assistant host: no telemetry, and fonts and icons are bundled.
