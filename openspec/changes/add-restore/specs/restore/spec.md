# Spec Delta

## Purpose

Puts every item's latest backup back where the item reads from, in one guarded action, without ever deleting data, without touching the bookkeeping of normal backups, and without trusting what the backup medium contains.

## ADDED Requirements

### Requirement: Restore is one action on a target
HomeBackup SHALL offer a Restore action on each target and on each History row. Both SHALL open the same dialog for the row's target. The dialog SHALL list every item whose target is that one, disabled ones too, and the action SHALL copy the backed-up data of each ticked item to its source folder. It SHALL NOT offer browsing, choosing a path, choosing a destination or choosing an older point.

#### Scenario: From a target
- **WHEN** a user opens Restore on a target that three items back up to
- **THEN** the dialog lists those three items and offers one dry run for all of them

#### Scenario: From a History row
- **WHEN** a user opens Restore on a History row
- **THEN** the dialog is the one for that row's target, and the row's item is shown

### Requirement: Only the latest backup can be restored
Because the backup holds the latest state only, the button on a History row SHALL be enabled only when the row is the newest successful run of its item, and SHALL otherwise be disabled with a message saying that the backup now holds a later state.

#### Scenario: Older row
- **WHEN** a user looks at a History row that is not the newest successful run of its item
- **THEN** its Restore button is disabled and the reason is shown

### Requirement: A dry run comes first and writes nothing
Before any restore, a dry run SHALL cover every restorable item, ticked or not, and SHALL show per item the files it would create and replace, the bytes, the free space for the destination, the undo folder and any staging folder, and the last run result. For an archive item it SHALL show the archive's file count and uncompressed size and SHALL say that the create/replace split is not available. A dry run SHALL NOT write to any destination.

#### Scenario: Dry run of a mirror item
- **WHEN** the dry run finishes for a mirror item
- **THEN** it reports counts of files to create and to replace, and no source file has changed

#### Scenario: Last run failed
- **WHEN** an item's last run ended in Warning or Failure, or the item has never succeeded
- **THEN** the dry run shows that result next to the item, and an item that never succeeded is shown as having nothing to restore

### Requirement: The restore must be confirmed once for everything
The restore SHALL start only after the user completes the hold-to-confirm for the whole restore, shown after a dry run made in the same dialog session. It SHALL accept any non-empty subset of the items whose dry run ended in Success or Warning, and one dry run SHALL start at most one restore. Right before each item is copied, the same compare SHALL run again, so that time spent waiting cannot make the numbers stale.

#### Scenario: No dry run
- **WHEN** a restore is requested without a finished dry run, or for an item the dry run did not get through
- **THEN** the request is refused

#### Scenario: Only some items get through
- **WHEN** one item fails the dry run and two succeed
- **THEN** the two can be restored

#### Scenario: A backup in between
- **WHEN** an item was backed up after the dry run, or the commands that find, mount or unmount its target changed
- **THEN** that item is refused and a new dry run is asked for

### Requirement: An item that cannot be restored safely is refused with its reason
HomeBackup SHALL refuse, with a readable reason and without writing anything for it, an item of a user type, an item never backed up successfully, an item whose source, folder on the target or Compress changed since its last good backup, and an item copied as a mirror whose folder on the target another item of that target also writes into.

#### Scenario: Item changed
- **WHEN** an item's folder on the target was changed after its last good backup
- **THEN** the item is listed with the reason and cannot be ticked

### Requirement: The HA config folder and Immich start unticked
Items whose source is under `/homeassistant` and items of the Immich type SHALL be listed in the dry run with the reason and SHALL be unticked by default. The user MAY tick them; that is the only per-item choice.

#### Scenario: Default selection
- **WHEN** the dialog opens for a target with a Generic item on `/share/docs`, a Generic item on `/homeassistant` and an Immich item
- **THEN** only the `/share/docs` item is ticked, and the other two show why they are not

#### Scenario: Immich ticked
- **WHEN** the user ticks an Immich item
- **THEN** the dialog says the library files and the database dumps go back where they came from and that Immich's own database restore is the last step

### Requirement: Replaced files go to an undo folder, and nothing is deleted
A restore SHALL move every file it replaces into an undo folder under the add-on's config folder, grouped by restore and by item, and SHALL NOT delete any file from the destination. Files created after the backup SHALL remain. Files that differ SHALL be replaced regardless of which is newer.

#### Scenario: Replaced file
- **WHEN** a restore replaces `notes.txt` in a source folder
- **THEN** the previous `notes.txt` is in the undo folder and the restored one is in place

#### Scenario: Newer file elsewhere
- **WHEN** the source folder holds a file that the backup does not contain
- **THEN** the file is still there after the restore

### Requirement: Space is checked before anything is copied
A restore SHALL be refused, with a message naming a folder, when the destination, the undo folder or the staging folder would not have the room needed plus a margin (the larger of 1 GiB and 10 %). The needs of folders on one filesystem SHALL be added up, so that the same free bytes are not counted twice. Of the staging folders only the largest SHALL count, because each is removed before the next is made.

#### Scenario: Not enough room
- **WHEN** the dry run finds less free space than the restore needs
- **THEN** the dialog says so and offers no confirm button for the affected items

### Requirement: Backup content is untrusted
The restore SHALL treat everything on the target as untrusted. It SHALL open each item's folder on the mounted target without following links, SHALL list and read without following links, and SHALL copy symlinks as safe links only (never one that leaves the copied tree).

#### Scenario: Planted symlink
- **WHEN** the backup contains a link `x -> /data`
- **THEN** nothing under `/data` is copied into a source folder or the undo folder

#### Scenario: Item folder is a link
- **WHEN** an item's folder on the target is a symlink
- **THEN** that item is refused with a readable message and nothing is written for it

Known limit: a share that swaps a folder for a link between HomeBackup's check and the program opening it is not caught, and neither is a source folder that something else swaps for a link at that moment.

### Requirement: The target is mounted read-only
A restore and its dry run SHALL mount the target read-only, with these options after the target's own: a drive with `ro,noatime,nosymfollow,nodev,nosuid,noexec`, a share with `ro,nodev,nosuid,noexec` (its mount helper may refuse `nosymfollow`).

#### Scenario: The target asks for read-write
- **WHEN** a target's own mount options hold `rw`
- **THEN** the restore still mounts it read-only

### Requirement: A separate restore policy confines every write
Every restore command SHALL pass `restore_error`, which accepts only an allow-list of options, takes as the only source the item's folder on the target (for an archive item its staging folder), and allows only two destinations: the item's own source root (resolved to its real path under the mapped roots) and the undo folder. It SHALL refuse `--delete*`, `--remove-source-files`, `--inplace`, `-e`, `--mkpath` and any option not on the list. The backup policy SHALL be unchanged.

#### Scenario: Destination outside the item
- **WHEN** a restore argv names a destination outside the item's source root and the undo folder
- **THEN** the plan is refused

#### Scenario: Deleting option
- **WHEN** a restore argv contains `--delete`
- **THEN** the plan is refused

### Requirement: Archive items are extracted to staging and copied by the same writer
A restore of a compressed item (from `add-archive-output`) SHALL extract the archive into a staging folder under `/data/tmp` with a validated tar command (no absolute or `..` names, no program-running options), SHALL then copy the staging folder to the source with the same rsync and undo folder as a mirror item, and SHALL remove the staging folder afterwards, also on failure.

#### Scenario: Archive item
- **WHEN** a compressed item is restored
- **THEN** its files are extracted to staging, copied to the source with replaced files going to the undo folder, and the staging folder is gone at the end

#### Scenario: Hostile archive
- **WHEN** the archive contains an absolute path or a `..` name
- **THEN** extraction does not write outside the staging folder and the item fails with a readable message

### Requirement: Restore runs through the queue and never disturbs a backup
A restore and its dry run SHALL run through the same one-at-a-time queue as backups, so that neither mounts or unmounts a target while a backup uses it. A second restore of a target that already has one waiting or running SHALL be refused with a clear message.

#### Scenario: Backup running
- **WHEN** a backup to the same target is running when Restore is pressed
- **THEN** the restore does not mount the target until that backup has finished

### Requirement: A restore is its own kind of record
A restore SHALL be stored and shown as its own record kind, labelled in History, and SHALL NOT change any item's last success, "needs attention" state, schedule slot, hooks, source preflight, entity state or the target's `min_free_bytes` check. Retention SHALL count backup and restore records apart. The one effect on later backups is the pause described below.

#### Scenario: Bookkeeping untouched
- **WHEN** a restore succeeds for an item whose last backup was three days ago and overdue
- **THEN** the item is still shown as overdue, no hook fired, and the scheduled slot still runs

### Requirement: Scheduled backups are held after an unfinished restore
After a confirmed restore that did not end in Success for an item (failure, cancel, warning or restart), whether or not copying into it had started, a scheduled backup of that item, and of every item whose source equals, contains or lies inside its folder, SHALL fail with `restore_unfinished` before anything is mounted. Manual runs SHALL still run.

#### Scenario: Cancelled halfway
- **WHEN** a restore is cancelled while it copies an item and that item's schedule comes due
- **THEN** the scheduled run fails with `restore_unfinished` and the target is not touched

#### Scenario: Item not reached
- **WHEN** a restore is cancelled, or fails, before it starts copying an item (also while the restore still waits in the queue)
- **THEN** that item's scheduled backups are held in the same way

#### Scenario: Restore ends in Warning
- **WHEN** an item's restore ends in Warning
- **THEN** its scheduled backups are held until a manual backup run of it ends in Success or Warning, or a restore of it in Success

#### Scenario: Nested source
- **WHEN** the held folder lies inside another item's source
- **THEN** that item's scheduled backups are held too, and its own manual run does not lift the hold

### Requirement: Only a good result of the restored item ends the hold
The hold SHALL end only when the restored item has a backup run of its own that ended in Success or Warning, or a restore that ended in Success. A manual run of an overlapping item SHALL NOT end it. Deleting the restored item SHALL end it for the items around it. Retention SHALL keep the record that decides it.

#### Scenario: Restored item backed up by hand
- **WHEN** a manual backup of the held item ends in Success or Warning
- **THEN** its scheduled backups and those of the items around it run again

### Requirement: Delete on the target is warned about, not prevented
For an item with Delete on the target that can be restored, the dialog SHALL warn that a backup which runs before the restore removes from the target what is missing in the source. HomeBackup does not prevent it: the next scheduled run can already have emptied the backup before the user restores.

#### Scenario: Delete is on
- **WHEN** the dialog lists an item with Delete on the target that is not refused
- **THEN** it shows the warning

### Requirement: Files that can come back are named
For an item copied as a mirror with Delete on the target off that can be restored, the dialog SHALL say, before the confirm, that files deleted, moved or renamed in the source since earlier backups can come back. The restore itself SHALL NOT treat those files differently.

#### Scenario: Delete is off
- **WHEN** the dialog lists such an item
- **THEN** it shows the note, and it does not show it for a compressed item or an item with Delete on the target

### Requirement: Results are reported per item
A restore SHALL end per item as Success, Warning or Failure, using the rsync exit-code mapping, and the whole restore SHALL be as bad as its worst item. A failing item SHALL NOT stop the others. The result SHALL name the undo folder and its size.

#### Scenario: One item fails
- **WHEN** one of three ticked items fails
- **THEN** the other two are still restored and the restore ends as Failure, listing which item failed

### Requirement: The maps are read-write only for restore, and the promise is reworded
The source maps SHALL be read-write in the add-on configuration, and a backup SHALL NOT write to a source: the backup policy and the unchanged `rsync_target_as_source` rule keep refusing it. DOCS, README and the texts of the item editor, the folder picker and the plan preview SHALL say that HomeBackup only writes to a source during a restore that the user confirms.

#### Scenario: Backup policy unchanged
- **WHEN** a backup plan names a source as an rsync destination
- **THEN** it is refused exactly as before

### Requirement: A backup never writes through a link on the target
Before every backup step that writes below the mount point, HomeBackup SHALL refuse when a folder of its destination below the mount point is a symbolic link. The run SHALL then fail with a readable message before anything is copied or deleted, a mirror dry run too, and the check SHALL create nothing. The Test-target probe file SHALL be created without following a link. A network share that swaps a folder for a link between the check and the program is a known limit, and the guide SHALL name it.

#### Scenario: Compressed item
- **WHEN** the folder of a compressed item on the target is a link
- **THEN** its real run refuses it, and its dry run, which writes nothing, does not look

#### Scenario: Planted link with Delete on
- **WHEN** the item's folder on the target, or a folder above it, is a link into a source folder and the item has Delete on the target
- **THEN** the run fails, rsync does not run and the source folder keeps all its files

### Requirement: A written restore guide exists
DOCS.md SHALL contain a restore guide that works without HomeBackup running: the recovery chain through a Home Assistant backup (new HA, upload the HA backup with the key from the emergency kit, HomeBackup returns with its items), copying HA backup tars, config files, Immich (files back, then Immich's own database restore), reading USB and NAS copies on a PC, the permission caveats per target preset, and how to undo a restore from the undo folder by hand.

#### Scenario: Reading the guide
- **WHEN** a user whose Home Assistant is gone reads the guide
- **THEN** it tells them to restore the Home Assistant backup first and then use HomeBackup, and tells them how to read the copies without it

### Requirement: The guide says what can lose data or is left out
The guide SHALL say to switch an item off first when files are missing or damaged. It SHALL say that owners and permissions of unchanged files can change without an undo copy, which links are not restored, that the undo folder stays until removed, that items of user types are copied by hand and that after a reinstall without history nothing is offered.

#### Scenario: Files are missing
- **WHEN** a user with missing files reads the guide
- **THEN** its first advice is to switch the item off before the next backup runs

### Requirement: The guide keeps the scheduler away from the only copy
The guide SHALL say to switch every item off before the target is connected after a Home Assistant backup was restored, and first of all after a reinstall without history. It SHALL say to switch on again only items restored with Success, or copied back by hand and checked.

#### Scenario: Reinstall without history
- **WHEN** a user whose items show as never backed up reads the guide
- **THEN** its first advice is to switch every item off, because the scheduler would copy an empty folder over the backup
