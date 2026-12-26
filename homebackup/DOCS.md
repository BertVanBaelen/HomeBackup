# HomeBackup

Back up Home Assistant, Immich and media folders to USB drives and network shares with rsync, or to [cloud storage](#cloud-targets-version-09) with rclone, and see every run from the HomeBackup panel in the sidebar.

## Restore guide (version 0.8)

How to get files back: with HomeBackup, or without it. This guide is also [on GitHub](https://github.com/BertVanBaelen/HomeBackup/blob/main/homebackup/DOCS.md), for when Home Assistant itself is gone. Nothing in it has been tried on a real Home Assistant yet.

**Files missing or damaged? Switch the item off first** (item editor, *Enabled*). The target holds the latest state only, so the next backup run puts what is in the source now over the good copy. With *Delete on the target* on, it also removes the missing files from the backup, possibly before you get to them; the Restore screen warns about this but cannot prevent it. A switched-off item can still be restored. **Switch it on again only when** its restore ended in *Success*, or you copied its files back by hand and checked them: a switched-on item with a missed schedule runs within a minute and copies the source over the backup as it is.

### Restoring with HomeBackup

Press **Restore** on a target, or on the newest good run of an item in **History**. Only the latest backup can be restored: there are no older versions and you cannot pick single files.

1. The screen lists every item of the target, switched-off ones too. Items under `/homeassistant` and Immich items start unticked.
2. Press **Dry run**. It writes nothing to your folders and shows per item the new files, the replaced files, the size and the free space. For a compressed item it cannot tell new from replaced: it shows the number and size of the files in the archive. If another run is busy, it waits.
3. Tick the items and hold **Restore**. One dry run starts one restore.

The restore shows in History, and its page has the result per item (the Dashboard does not show a running restore). One item that fails does not stop the others. A restore is not a backup: it does not change an item's last success, schedule, sensors or hooks.

**What it does to your folders**

- Files that differ are **replaced**, also files that are newer than the backup.
- Files and folders that the backup does not have **stay**. Nothing is deleted.
- **Deleted, moved and renamed files can come back.** With *Delete on the target* off, a backup keeps the files that you removed from the source since earlier backups, under their old names, and the restore copies those back too. The Restore screen says so for these items. A compressed item holds only what was there at its last backup.
- A missing source folder is created.
- Files are compared by size and date, not by content. The content of a file with the same size and date is left alone, even if it is damaged.
- **Owner, group and permissions are also put back on files and folders that did not change**, for targets whose rsync flags keep owners (`-a`) and for compressed items (see the table below). A file you made private after the backup becomes as open as it was then. The dry run does not count these, and there is no undo copy: note the owners and permissions you need before you restore.
- Links that are absolute or lead out of the folder are not restored, and you get no message about them. The item still ends in *Success*, so its scheduled backups are not paused, and with *Delete on the target* on, a later backup also removes those links from the target if they are gone from the source.
- A compressed item is first unpacked into HomeBackup's private folder, so that folder needs room for it too. The same holds for what is downloaded from a [cloud target](#cloud-targets-version-09).
- Space: each disk needs what the restore writes plus 1 GiB or 10 %, whichever is larger. Folders on one disk are added up.
- The target is never changed: a drive or share is mounted read-only, and from a cloud target files are only downloaded.

**Owners and permissions** depend on the target's rsync flags:

| Target | What comes back |
|---|---|
| ext4 drive, NFS share (preset `-a`) | content, dates, owners, groups, permissions (without setuid and setgid) and links |
| exFAT, FAT32 and NTFS drives, SMB share (preset without owners) | content and dates. Owners and permissions are not on the target, so restored files may get different ones. These backups hold no links |
| a compressed item, on a drive or share | what the archive holds: owners, groups, permissions and links |
| a cloud target | content and dates. Owners and permissions are not stored in the cloud, so restored files may get different ones. These backups hold no links and no empty folders |

**The undo folder.** Every replaced file is first moved to `/addon_configs/<slug>/restore-undo/<restore>/<item>/` (the screen calls it `/config/restore-undo/...`: that is this add-on's config folder, not Home Assistant's). You reach it with, for example, the Samba or SSH add-on.

- `<item>` is the item's hidden id, not its name (characters that do not fit a folder name are replaced). You find the id in `/addon_configs/<slug>/homebackup.yaml`: the `id:` of the item with that `name:`.
- It stays until **you** remove it, and it takes disk space.
- For now it is also part of Home Assistant's backups of this add-on. It can hold private files, such as `secrets.yaml`.
- **Undo by hand:** copy what is in `<item>/` back over the item's source folder. If you restored several items, do them in reverse order of the restore's copy steps (last one first). Files that the restore added as new are not removed by this, and HomeBackup does not list their names. Owners and permissions that changed on otherwise unchanged files do not come back either.

**After a cancel or a restart of the add-on**, files that were already restored stay. A hidden file named `.<name>.<6 characters>` may be left in the source folder; you can delete it.

**Scheduled backups are paused after an unfinished restore.** If a restore that you confirmed did not end in *Success* for an item (failed, cancelled, warning or restart), scheduled backups of that item fail with *The last restore to … was not complete* (a failed run like any other: your failure script is called). The same goes for every item whose source is that folder, holds it or lies inside it. This also holds for an item that the restore had not started on yet, for example when you cancel while it waits: its folder is still incomplete. So an incomplete folder does not overwrite the good copy.

- It ends when the restored item itself has a backup run with Success or Warning, or a restore with Success. Another item that restores the same folder from a second target does not end it.
- **Run now** still works. **Check the folder first:** the run copies it over the backup as it is (and with *Delete on the target* removes what is missing). A manual run of an overlapping item does not end the pause.
- An item whose restore always ends in Warning stays paused until a manual backup succeeds or warns.
- Deleting the restored item ends the pause for the items around it.

**Why an item cannot be restored, and what to do**

| The screen says | What to do |
|---|---|
| Restored by hand (your own type) | See *Items of your own types* below |
| Never backed up successfully | There is nothing HomeBackup knows of. See *A reinstalled add-on without its history* |
| The item changed since its last good backup | Put its source, folder on the target and *Compress* back as they were, or copy by hand. For a cloud target, also the account, jurisdiction, bucket, host or base folder |
| Another item also writes into that folder | Copy by hand, and take only this item's files |
| The source leads outside the shared folders | Fix the link or the item's source |
| The folder or archive is not on the target | Check that this is the right drive, share or cloud storage |
| A name is a file in one place and a folder in another (cloud target) | Delete or move the one you do not need, in the cloud storage or in your folder, then do a new dry run |
| Downloading from the cloud failed, or the key, password or host key is refused | Read the run log and press *Test target* |
| The archive cannot be unpacked, or reading it failed | Open it on a PC (below) and look at what is in it |
| A link would be lost without a copy | Move or remove that link in your folder, then do a new dry run |
| Not enough free space | Free space in the folder the message names, or untick items |
| Files could not be read, or a folder could not be created | Read the run log, check the drive or share and the folder, try again |
| Something changed since the dry run, or do a new dry run | Do a new dry run |

A **Warning** means that some files could not be copied, for example because a non-empty folder stands where the backup has a file. The run log names them.

**Known limits.** A network share that swaps a folder for a link between HomeBackup's check and the copy is not caught (drives are mounted so that links on them are not followed); the same holds for a source folder that something else swaps for a link at that moment. Two targets that point at the same drive or share are not recognised as one: if an item of the other target writes into the same folder, its files are restored into your source too. Use one target per drive or share. The developers' demo mode cannot restore on native Windows.

**Links on the target and backups.** Since the source folders are writable, a backup run (and its dry run, except for a compressed item: only its real run stops) stops before it copies anything when the item's folder on the target, or a folder above it, is a symbolic link: writing through it could change or delete files in a source. Replace the link by a real folder, or change the item's *Target path*. A network share that swaps the folder for a link between this check and the copy is not caught here either, so back up only to shares you trust.

### Restoring without HomeBackup

**Home Assistant is gone.** You need a Home Assistant backup (a `.tar` file) and its encryption key from your *emergency kit*. If HomeBackup copied `/backup`, those `.tar` files are on your drive, share or cloud storage (see below how to read it; inside the `.tar.zst` if that item has *Compress* on).

1. **Leave the backup drive unplugged, or the NAS off or disconnected,** until step 4 is done. A cloud target cannot be unplugged, and its items catch up as soon as HomeBackup starts: **first block it at the provider** (R2: delete the API token; Storage Box: change the password). After step 4, make a new token or password and enter it in the target.
2. Install Home Assistant and choose to restore from a backup: upload the `.tar` file and enter the key. The backup must include the HomeBackup add-on.
3. HomeBackup returns with its items, targets, share passwords, cloud secrets and run history, as they were when that backup was made.
4. Open HomeBackup and **switch off every item**. HomeBackup catches up missed schedules as soon as the target is reachable, and a run from empty or older folders would overwrite your good copy.
5. Connect the drive or NAS, restore from the target as above and check the result.
6. **Switch on only** the items whose restore ended in *Success*, and those you copied back by hand and checked. Leave every other item off (not ticked, failed, never backed up, your own types): a switched-on item with a missed schedule runs within a minute and overwrites its good copy.

An item that had never succeeded at the time of that backup shows as *never backed up*, and an item added later is not there: copy those by hand. The backup date on the Restore screen comes from the old history; the copy on the target can be newer.

**Home Assistant's own backups.** They are ordinary `.tar` files. Copy the newest one from the target to your PC and upload it in Home Assistant (during the first start, or under *Settings › System › Backups*).

**Configuration files.** Copy the files you need from the copy back to `/homeassistant` (with the Samba or File editor add-on) and restart Home Assistant. Restoring `.storage` or the database under a running Home Assistant has not been checked and may go wrong: use a Home Assistant backup for those.

**Immich.** Copy the folders in the item's folder on the target back to your `UPLOAD_LOCATION`, then restore the newest dump from `backups/` with Immich's documented database-restore procedure. A *Recent* item may not hold your whole library. Thumbnails and encoded video are not copied unless *Include thumbnails* was on; Immich can generate them again.

**Reading a USB drive, share or cloud storage on a PC.** An item's folder on the target (*Folder on the target*) is a plain copy of its source.

- exFAT, FAT32 and NTFS drives open on Windows and macOS (macOS only reads NTFS). ext4 needs Linux.
- An SMB share opens from any PC; an NFS share from Linux or from the NAS's own file manager.
- A compressed item is one file, `<item id>.tar.zst`. Unpack it into an **empty** folder, on Linux with `tar --zstd -xf <file> -C <folder>`; on Windows or macOS with an archive tool that reads `.zst` (not tried for this guide).
- A cloud target holds the plain files under the bucket or base folder, in the item's *Folder on the target*. Download them with rclone, or from a Storage Box with any SFTP program (port 23).

**Items of your own types.** The type decides what goes where: open the item's plan preview (or the type's `plan.py`) and copy the other way round.

**A reinstalled add-on without its history.** Items show *Never backed up successfully* and nothing is offered. **First switch every item off**, with the drive or NAS still disconnected if you can. Not running a backup yourself is not enough: every switched-on item runs by itself at its next scheduled time, and a backup of an empty or new folder overwrites the only copy (with *Delete on the target* on, it empties it). Then copy the files back by hand, check them, and switch on only the items you did this for.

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
  - A type cannot use the ids `rsync`, `immich` or `core`. User-type text is not translated. Types are loaded at start and on Refresh. A type that is removed or broken leaves its items in place; their runs fail with the reason.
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
- The source folders are `/homeassistant`, `/backup`, `/media`, `/share`. HomeBackup only writes to a source during a restore that you confirm.

## Run history and logs

- **Retention.** After every run HomeBackup keeps, per item, the newest **30 runs** (*Keep runs*, dry runs included) and removes runs older than **90 days** (*Keep days*); whichever limit is reached first removes a run, together with its run log. Two runs of every item that still exists are always kept, whatever the limits say (a deleted item's runs age out like the rest): its newest real run (not a dry run) and its newest good run (success or warning), so the Home Assistant entities and **Needs attention** never lose them. A run that is still running is never removed. Both limits are in Settings.
- **Log level.** *Log level* in Settings (info, warning or debug) sets what HomeBackup writes to the add-on's log (Settings › Add-ons › HomeBackup › Log). It applies as soon as you save, without a restart. At debug every run's log lines are written there too. The run log in Run details is always complete, at every level. No level writes a share password, a cloud secret or the Supervisor token.

## Home Assistant entities

HomeBackup shows every item in Home Assistant as three sensors, for dashboards and automations. For an item with the id `it_1a2b3c4d`:

| Entity | State | Attributes |
|---|---|---|
| `sensor.homebackup_it_1a2b3c4d_last_result` | `success`, `warning` or `failure` of the last real run; `unknown` if it never ran | `message`: the reason code, for example `cancelled` |
| `sensor.homebackup_it_1a2b3c4d_last_success` | end time of the last good run (success or warning); `unknown` if there is none | |
| `sensor.homebackup_it_1a2b3c4d_next_run` | time of the next scheduled run; `unknown` if the item is disabled, its schedule is invalid, or it waits for you to accept that its data leaves your network | |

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
- **Which items.** Only the built-in *rsync* (Generic) type, never together with *Delete on the target*, and not on a cloud target: Immich and your own types cannot compress, and the editor says why the switch is unavailable. An item id may only hold letters, digits, `_` and `-`.
- **Which targets.** A drive formatted as FAT32 (`vfat`) is refused, because a file there cannot be larger than 4 GiB; the message names exFAT or ext4 instead. A drive whose filesystem is set to *auto* is checked after it is mounted. A file that is too large for a share or drive fails the run with its own message.
- **Sizes.** Run details and History show the archive's size, and "about N %" (the archive's share of the source) when tar reported the size it read. That ratio is approximate: tar counts the uncompressed stream (file bytes plus its own headers and padding). A run that did not replace the archive (a failure, a cancel, a dry run) reports no size. In a hook, `files` is `0` and `bytes` is the archive's size (`0` when there is none).
- **Dry run** mounts the target and writes nothing: no archive, no temporary file, nothing removed. Its log says which archive a real run would write and which file it would replace.
- **Overlap.** An archive counts as being in its folder, so another item that writes into the same folder is reported like two copies into one folder. A compressed item never counts as deleting.
- **A deleted item's archive stays** on the target. HomeBackup never deletes it; remove the file yourself when you no longer need it.
- **Restoring.** See the *Restore guide* above: HomeBackup unpacks the archive and copies it back (version 0.8), or any tool that reads `tar.zst` opens it.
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
- **Nothing is shown** for an item on a cloud target (HomeBackup does not know what the cloud holds in total), for an Immich item in *recent* mode (it copies only a window of the library), for your own types, and for an item whose newest good run is from before this version, until its next run. HomeBackup never shows `0 B` for an unknown size.

## Cloud targets (version 0.9)

A cloud target is **Cloudflare R2** or a **Hetzner Storage Box** over SFTP, reached over the Internet with rclone. Add one under *Targets › New target › Cloud*, press *Test target* (it lists the folder, writes a test file and deletes it), then *Save*. **Not yet tried on a real R2 bucket or Storage Box**, only against stand-ins on a test machine ([docs/VERIFICATION.md](https://github.com/BertVanBaelen/HomeBackup/blob/main/docs/VERIFICATION.md)).

### Cloudflare R2

1. Create a bucket.
2. Create an R2 API token with the permission **Object Read & Write**, for that one bucket only. Note the access key ID and the secret access key.
3. In HomeBackup choose *Cloudflare R2* and fill in *Account ID*, *Jurisdiction* (the one of the bucket), *Bucket*, *Access key ID* and *Secret access key*.

Whoever has this token can also **overwrite and delete** what is in the bucket, and R2 keeps no older versions.

In the bucket's settings, check that a **lifecycle rule** removes incomplete multipart uploads. A cancelled upload can leave parts behind that cost storage.

### Hetzner Storage Box

1. Switch on **SSH support** for the box.
2. Make a **sub-account** that is limited to one folder, and use that (host `u123456-sub1.your-storagebox.de`, user `u123456-sub1`).
3. Create the **base folder** (for example `homebackup`) in that account: `sftp -P 23 u123456-sub1@u123456-sub1.your-storagebox.de`, then `mkdir homebackup`. *Test target* fails when it does not exist.
4. Get the **host key** on a PC: `ssh-keyscan -p 23 u123456-sub1.your-storagebox.de`. Compare its fingerprint (add `| ssh-keygen -lf -` to the command) with the ones Hetzner publishes. Paste the key type and the key, without the host name (`ssh-ed25519 AAAA…`). HomeBackup connects on port 23, and only when the box shows this key.
5. In HomeBackup choose *Hetzner Storage Box* and fill in *Host*, *User*, *Password*, *Host key* and *Base folder*.
6. Switch on **snapshots** of the box. They let you go back when a bad file has overwritten a good one.

**Without rclone:** a Storage Box also works as an ordinary *Network share* target (SMB; switch on SMB support for the box). Add `seal` to the *Extra mount options*, so that the data is encrypted on the way. Not tried either.

### What runs on a cloud target

- Only **Generic rsync** items. Immich and your own types cannot use a cloud target.
- **Copy only.** New and changed files are uploaded; nothing is ever deleted there. A file that differs **replaces the copy in the cloud, also when yours is the older one**; R2 keeps no old version. *Delete on the target* and *Compress* are refused. So the target only grows: files you delete or rename stay until you remove them yourself.
- The item needs its own *Folder on the target*, for example `ha-backups`, and its source must be a folder.
- Links inside the source are not followed and not copied. Empty folders are not copied.
- A file that grows while it is uploaded, like Home Assistant's database, does not fail the run, and that copy may not be usable. Home Assistant's own backups (`/backup`) are the safer thing to copy.
- A file that shrinks during every attempt to upload it fails the run.

### Time budget and long uploads

- Each cloud target has a **time budget** per run, 6 hours unless you change it (1 to 168). When it is used up, the files being uploaded are finished and the run ends as a **Warning**. The next run skips what is already there and goes on. A file that was only partly uploaded starts again.
- On a Storage Box an interrupted upload can leave a file whose name ends in `.hb-partial`. A restore skips those, and nothing removes them: you may delete them by hand when no run is busy. Do not give files of your own that ending: they are uploaded, but not restored.
- Runs go one at a time, so a long upload makes the others wait. A run with failing files can take up to about 3 times the budget.
- A Warning counts as a good run, so *Restore* is offered even when the **first upload is not complete yet**.
- Run details and History show the bytes that were **sent**, retries included.

### Restoring from a cloud target

The same button and steps as in the *Restore guide*. The dry run downloads nothing. The restore downloads what differs from your folder into HomeBackup's private folder first, then copies it back, with the undo folder as usual. So that private folder needs room for everything that is downloaded, besides the source folder and the undo folder. There is no time budget for a restore.

If a name is a file on one side and a folder on the other (also an old file that is still in the cloud), nothing of that item is restored, and the message names the path. Delete or move the one you do not need.

### Limits

- No size on the target and no free space is shown.
- The Targets page shows *OK* without connecting: *Test target* is the real check. A provider that accepts the connection and then says nothing fails the run, and other runs wait meanwhile: about 3 minutes for a Storage Box; for R2 about 12 minutes for a backup and 30 minutes **per item** for a restore (measured against a silent stand-in, not the real services).
- Two targets on one Storage Box, one with the main account and one with a sub-account, are not recognised as the same place by the overlap checks.
- Not tried on aarch64: CI builds the add-on image for amd64 only.

## When data leaves your network

A cloud target, and a network share whose host is on the Internet, take your data out of your home. A share counts as **local** when its host is a private IP address, a name ending in `.local` or a name without dots. Everything else counts as Internet, also `nas.lan` or `nas.fritz.box`: use the IP address or `.local`. USB drives are local.

For an item that goes to the Internet, the item editor and the plan preview show **This data leaves your network**:

| The warning | When | Do you have to accept? |
|---|---|---|
| The folder holds Home Assistant's secrets in plain text | the source is in `/homeassistant` | yes. Safer: copy `/backup` instead. On a share you can also exclude files with `--exclude=` in the target's rsync flags, but **not for an item with *Compress* on**: its archive holds every file. A cloud target has no such option |
| The data travels without encryption | an SMB share without `seal`, or any NFS share | yes. Add `seal` (SMB) |
| Home Assistant backups are only encrypted when backup encryption is on | the source is in `/backup` | no, check the encryption |
| These files may be private | any other source | no |

**Nothing is blocked**: *Run now* and *Dry run* always work. But where you have to accept, **scheduled runs wait** until you do: *Hold to save and accept* in the item editor, or *Hold to accept* in the plan preview. The Dashboard says which items wait.

- **Items you already had before 0.9.0 keep running**; the Dashboard asks you to confirm.
- In a `homebackup.yaml` that you write by hand without a `version:` line, every item counts as new: those that need your yes wait for it.
- HomeBackup **asks again** when the item gets another target or source folder, when the target points somewhere else (account, jurisdiction, bucket, host, base folder, share or protocol), or when you remove `seal`.
- Known limit: in a config file from before 0.9.0 that 0.9.0 has not saved yet, an item or share that you add or change by hand, so that data goes to an Internet share, counts as one you already had: it keeps running without your yes. This never happens with a cloud target.
- The log of every backup run to the Internet says that the source leaves your network, and where to.

## Upgrades, downgrades and backups

- **What a Home Assistant backup of this add-on contains.** Both of its folders:
  - the **config folder** (`/addon_configs/<slug>/`): `homebackup.yaml` with your items, targets and settings, your own types in `types/`, and the undo folders of restores in `restore-undo/`;
  - the **private data folder** (`/data`): the **credentials** (`secrets/`, the passwords of your SMB shares and the secrets of your cloud targets), the **run history** (`history.db` and the run logs in `logs/`) and your type approvals.
- **Home Assistant backups are encrypted by default.** Because a backup holds your passwords and cloud secrets, keep that encryption on and keep the backup's encryption key safe. A Storage Box password is stored *obscured*, which is not encryption.
- **Upgrading** keeps all of this: a config file written by any released version (0.3.0 onward) loads unchanged and is only rewritten when you save.
- **Downgrading.** From 0.6.0 on, a version that finds a `homebackup.yaml` written by a newer HomeBackup (a higher `version` in the file) refuses it: it does not load it, runs with an empty configuration (nothing runs, no schedule fires), refuses every save and never overwrites the file. Settings shows that a newer HomeBackup wrote it, with the file's config version and the highest one this version reads. Install the newer version again, or restore the backup made before the upgrade. This applies to going from 0.7.0 back to 0.6.0: 0.7.0 writes config version 2 (it has the Compress option) the first time you save, and 0.6.0 reads only version 1. Versions 0.5.0 and older do not have this guard: they load a newer file, silently drop the settings they do not know and erase them on their next save.
- **Downgrading from 0.8.0 to 0.7.0.** The config and the history load. Restores show in History as runs under the target's id, without their results per item. 0.7.0 **does not pause** scheduled backups after an unfinished restore, so first check those folders or switch their items off. Undo folders stay.
- **Downgrading from 0.9.0 to 0.8.0.** Once 0.9.0 has saved `homebackup.yaml`, it is config version 3, which 0.8.0 refuses, **also when you have no cloud target**. To go back: first remove your items on cloud targets and then those targets (this also deletes their saved secrets; what is in the cloud stays), then restore the backup, or the `homebackup.yaml`, from before the upgrade.

## Why the add-on needs privileges

HomeBackup mounts your USB drives (found by UUID or label) and SMB/NFS shares itself, under `/mnt/hb/` inside the add-on. Mounting needs `SYS_ADMIN`, access to the block devices (`full_access`, `udev`), and AppArmor turned off. This lowers the add-on's security rating. HomeBackup only runs `mount`, `umount`, `blkid`, `df`, `rsync`, `find`, for items with Compress on `tar` (which starts `zstd`), and for cloud targets `rclone`, never through a shell. `rclone` does not get the add-on's Supervisor token. The source folders (`/homeassistant`, `/backup`, `/media`, `/share`) are mapped writable for Restore: HomeBackup only writes to a source during a restore that you confirm. A backup refuses to write through a link on the target; the one known gap, a network share that swaps a folder at the wrong moment, is under *Known limits* in the Restore guide. Share passwords and cloud secrets are stored in the add-on's private `/data` folder, never in `homebackup.yaml` or a log.

## Access

HomeBackup opens only through Home Assistant (Ingress) and is visible to administrators only. It has no login of its own and publishes no ports, and only Home Assistant's Ingress proxy can reach it.

## Privacy

**No telemetry; outside connections only to storage endpoints you configure.** Those are your cloud targets (Cloudflare R2, Hetzner Storage Box) and a network share whose host is on the Internet. HomeBackup itself sends nothing else, and fonts and icons are bundled. What your own hook scripts do is up to Home Assistant.
