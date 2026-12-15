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

- **Retention.** After every run HomeBackup keeps, per item, the newest **30 runs** (*Keep runs*, dry runs included) and removes runs older than **90 days** (*Keep days*); whichever limit is reached first removes a run, together with its run log. Two runs of every item that still exists are always kept, whatever the limits say (a deleted item's runs age out like the rest): its newest real run (not a dry run) and its newest good run (success or warning), so the Home Assistant entities and **Needs attention** never lose them. A run that is still running is never removed. Both limits are in Settings.
- **Log level.** *Log level* in Settings (info, warning or debug) sets what HomeBackup writes to the add-on's log (Settings › Add-ons › HomeBackup › Log). It applies as soon as you save, without a restart. At debug every run's log lines are written there too. The run log in Run details is always complete, at every level. No level writes a share password or the Supervisor token.

## Home Assistant entities

HomeBackup shows every item in Home Assistant as three sensors, for dashboards and automations. For an item with the id `it_1a2b3c4d`:

| Entity | State | Attributes |
|---|---|---|
| `sensor.homebackup_it_1a2b3c4d_last_result` | `success`, `warning` or `failure` of the last real run; `unknown` if it never ran | `message`: the reason code, for example `cancelled` |
| `sensor.homebackup_it_1a2b3c4d_last_success` | end time of the last good run (success or warning); `unknown` if there is none | |
| `sensor.homebackup_it_1a2b3c4d_next_run` | time of the next scheduled run; `unknown` if the item is disabled or its schedule is invalid | |

- **Names.** Each entity's name follows the item's name ("ha-config last result", "ha-config last good run", "ha-config next run"); renaming an item changes the names, never the entity ids. Every entity also has an `item_id` attribute.
- **Ids.** The id part is the item's hidden id from `homebackup.yaml` (search for `homebackup` under Developer tools › States to see them all). An id with other characters than lowercase letters, digits and single underscores is made safe and gets a short code of its own, so two items never share an entity: the id `Photos (Mum)` gives `sensor.homebackup_photos_mum_h4a199828_last_result`, `sensor.homebackup_photos_mum_h4a199828_last_success` and `sensor.homebackup_photos_mum_h4a199828_next_run`.
- **Dry runs** never change these sensors. A run you cancel counts as `failure` with the message `cancelled`, and leaves the last good run as it was.
- **Updates.** HomeBackup updates the sensors after every run and once a minute, so after a Home Assistant restart they are back within a minute. When an item is deleted its sensors are removed within a minute. If Home Assistant cannot be reached, HomeBackup writes one warning to the add-on log and tries again a minute later; your backups never wait for it.
- **Limits.** These sensors are set through Home Assistant's API, not by an integration: they have no entry in the entity registry, so you cannot rename them, give them an area or change their settings in Home Assistant's UI. *[This is the provisional design; it is being checked on a real Home Assistant.]*

Example automation, a notification when an item's result turns to failure (it fires on the change, not again for a second failure in a row; for a message after every run, use a hook):

```yaml
automation:
  - alias: "Backup failed"
    triggers:
      - trigger: state
        entity_id: sensor.homebackup_it_1a2b3c4d_last_result
        to: "failure"
    conditions:  # not when the sensor is only being recreated, for example after a restart
      - condition: template
        value_template: "{{ trigger.from_state is not none }}"
    actions:
      - action: notify.notify
        data:
          message: >-
            Backup {{ state_attr(trigger.entity_id, 'friendly_name') }}:
            {{ state_attr(trigger.entity_id, 'message') }}
```

Example dashboard card:

```yaml
type: entities
title: Backups
entities:
  - entity: sensor.homebackup_it_1a2b3c4d_last_result
  - entity: sensor.homebackup_it_1a2b3c4d_last_success
    format: relative
  - entity: sensor.homebackup_it_1a2b3c4d_next_run
    format: relative
```

## Compress: one archive instead of a copy (version 0.7)

An item with **Compress** on stores its source as one `tar.zst` file on the target instead of copying it file by file, to save space. The file is `<item id>.tar.zst` in the item's folder on the target (*Target path*; the plan preview shows the exact name) and holds the contents of the source folder. Switch it on in the item editor, then look at the plan preview and try a *Dry run*.

- **What it suits.** Many small, compressible files: the Home Assistant configuration, documents. Photos, videos, Immich's library and Home Assistant's own backups are already compressed and barely shrink; for a source under `/media` or `/backup` the editor and the plan preview say so (you can still save the item). Keep a normal copy for those.
- **Latest only.** There is one archive per item and every run replaces it, so there is no older version to go back to. A damaged source overwrites the only good archive on the next run. The new archive is written next to the old one under a temporary name (`<item id>.tar.zst.partial-…`), read back completely, and only then renamed over the old one. A run that fails, is cancelled or whose archive does not read back removes its temporary file and leaves the previous archive as it was. If the rename worked but the folder could not be synced afterwards (for example an I/O error on a flaky drive), the new archive is in place and checked, and the run ends as a **Warning** that says so. A leftover temporary file of an earlier run (for example when the add-on was stopped) is removed at the start of the next run; only this item's.
- **Free space.** For a moment both archives exist, so the target needs free space for about one more archive. A full target fails the run and keeps the previous archive.
- **Live files.** HomeBackup does not stop Home Assistant or dump its database. When a file changes while tar reads it, as a running database can, tar exits with 1 and the run ends as a **Warning**, not a Success, because the archive is not an exact copy. That archive still replaces the previous one once it reads back. Any other tar error is a Failure.
- **Which items.** Only the built-in *rsync* (Generic) type, and never together with *Delete on the target*: Immich and your own types cannot compress, and the editor says why the switch is unavailable. An item id may only hold letters, digits, `_` and `-`.
- **Which targets.** A drive formatted as FAT32 (`vfat`) is refused, because a file there cannot be larger than 4 GiB; the message names exFAT or ext4 instead. A drive whose filesystem is set to *auto* is checked after it is mounted. A file that is too large for a share or drive fails the run with its own message.
- **Sizes.** Run details and History show the archive's size, and "about N %" (the archive's share of the source) when tar reported the size it read. That ratio is approximate: tar counts the uncompressed stream (file bytes plus its own headers and padding). A run that did not replace the archive (a failure, a cancel, a dry run) reports no size. In a hook, `files` is `0` and `bytes` is the archive's size (`0` when there is none).
- **Dry run** mounts the target and writes nothing: no archive, no temporary file, nothing removed. Its log says which archive a real run would write and which file it would replace.
- **Overlap.** An archive counts as being in its folder, so another item that writes into the same folder is reported like two copies into one folder. A compressed item never counts as deleting.
- **A deleted item's archive stays** on the target. HomeBackup never deletes it; remove the file yourself when you no longer need it.
- **Restoring.** HomeBackup cannot restore an archive yet (restore is planned for 0.8). Any tool that reads `tar.zst` opens it.
- **In the image.** The add-on image holds GNU tar and zstd. HomeBackup checks at start-up that `tar` is GNU tar and that `zstd` exists; if not, items with Compress on are refused with a message and every other item runs as before.
- **Not in this version.** Zip, encryption, older versions (keep *N* archives) and incremental archives.

### Known limits

- **Not yet tried on a real device.** No compressed item has been run on a real Home Assistant yet (a USB exFAT and an ext4 drive, an SMB share), the compression ratio of a real Home Assistant configuration folder with its database has not been measured, and the add-on image has not been run on aarch64 or built from the real Home Assistant base image by hand (CI builds it for amd64 and checks that GNU tar and zstd are in it; no aarch64 image is built). What was measured is in [docs/VERIFICATION.md](https://github.com/BertVanBaelen/HomeBackup/blob/main/docs/VERIFICATION.md): on Alpine 3.24.4 (amd64) `apk add tar zstd` gives GNU tar 1.35, first in `PATH`, and zstd 1.6.0, and adds 4320 KiB to the image.
- **tar's messages are matched in English.** "No space left on device" and "File too large" are recognised by their English text. If tar ever printed another language, such a run would still fail and keep the previous archive, but with the general message "tar failed with exit code N" instead of the specific one.
- **A cancelled run needs a moment.** The `zstd` process that tar starts can outlive a cancelled tar by up to about a second and keeps the target busy. HomeBackup retries the unmount up to 5 times, 1 second apart. A target that stays busy for longer stays mounted. The next run of any item on that target first tries to unmount it (its log says so); if it still cannot, that run fails with the mount error, until the busy process ends or the add-on is restarted. The real-device check (task 7.3) still has to confirm this on a real mount. The run log shows the failed unmount, and a run that was otherwise fine ends as a Failure ("Could not unmount the target").

## Size on the target (version 0.7)

Each item on the Dashboard shows, under its path, what its newest good run (Success or Warning) left on the target and on which day: **On target: 1.2 GB · about 24 % of the original · Mon 14 Dec** for an item with Compress on, **Synchronised: 5.2 GB · Mon 14 Dec** for the others.

- **As of the last good run, not live.** HomeBackup notes the figure while the run works and never reads the target again. It does not follow files you add or remove on the target yourself, and it is not the size of the folder. A failed, cancelled or dry run leaves the figure as it was.
- **Compressed items** show the size of the archive that replaced the previous one and, when tar reported the size it read, "about N %": the archive as a share of the source (approximate, see *Sizes* above). Without a source size only the size is shown.
- **Synchronised items** (the built-in *rsync* type and Immich in *full* mode) show rsync's own *Total file size*: all the files it was asked to synchronise, not only the ones it copied this time (for Immich full, the database dumps plus the media). With *Delete on the target* off the target may hold more, because files you removed from the source stay there.
- **Nothing is shown** for an Immich item in *recent* mode (it copies only a window of the library), for your own types, and for an item whose newest good run is from before this version, until its next run. HomeBackup never shows `0 B` for an unknown size.

## Upgrades, downgrades and backups

- **What a Home Assistant backup of this add-on contains.** Both of its folders:
  - the **config folder** (`/addon_configs/<slug>/`): `homebackup.yaml` with your items, targets and settings, and your own types in `types/`;
  - the **private data folder** (`/data`): the **share credentials** (`secrets/`, the passwords of your SMB shares), the **run history** (`history.db` and the run logs in `logs/`) and your type approvals.
- **Home Assistant backups are encrypted by default.** Because a backup holds your share passwords, keep that encryption on and keep the backup's encryption key safe.
- **Upgrading** keeps all of this: a config file written by any released version (0.3.0 onward) loads unchanged and is only rewritten when you save.
- **Downgrading.** From 0.6.0 on, a version that finds a `homebackup.yaml` written by a newer HomeBackup (a higher `version` in the file) refuses it: it does not load it, runs with an empty configuration (nothing runs, no schedule fires), refuses every save and never overwrites the file. Settings shows that a newer HomeBackup wrote it, with the file's config version and the highest one this version reads. Install the newer version again, or restore the backup made before the upgrade. This applies to going from 0.7.0 back to 0.6.0: 0.7.0 writes config version 2 (it has the Compress option) the first time you save, and 0.6.0 reads only version 1. Versions 0.5.0 and older do not have this guard: they load a newer file, silently drop the settings they do not know and erase them on their next save.

## Why the add-on needs privileges

HomeBackup mounts your USB drives (found by UUID or label) and SMB/NFS shares itself, under `/mnt/hb/` inside the add-on. Mounting needs `SYS_ADMIN`, access to the block devices (`full_access`, `udev`), and AppArmor turned off. This lowers the add-on's security rating. HomeBackup only runs `mount`, `umount`, `blkid`, `df`, `rsync`, `find` and, for items with Compress on, `tar` (which starts `zstd`), never through a shell, and it never writes to a source. Share passwords are stored in the add-on's private `/data` folder, never in `homebackup.yaml` or a log.

## Access

HomeBackup opens only through Home Assistant (Ingress) and is visible to administrators only. It has no login of its own and publishes no ports, and only Home Assistant's Ingress proxy can reach it.

## Privacy

HomeBackup talks to nothing outside your Home Assistant host: no telemetry, and fonts and icons are bundled.
