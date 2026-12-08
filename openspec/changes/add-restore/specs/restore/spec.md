# Spec Delta

## Purpose

Puts every item's latest backup back where the item reads from, in one guarded action, without ever deleting data, without touching the bookkeeping of normal backups, and without trusting what the backup medium contains.

## ADDED Requirements

### Requirement: Restore is one action on a target
HomeBackup SHALL offer a Restore action on each target and on each History row. Both SHALL open the same dialog for the row's target. The action SHALL restore every item whose target is that one, copying the item's backed-up data to the item's source folder. It SHALL NOT offer browsing, choosing a path, choosing a destination or choosing an older point.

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
Before any restore, a dry run SHALL show, per item: the files it would create, the files it would replace, the bytes, the free space at the destination, the free space for the undo folder (and for the staging folder of an archive item), and the item's last run result. For an archive item the dry run SHALL show the archive's file count and uncompressed size and SHALL say that the create/replace split is not available. A dry run SHALL NOT write to any destination.

#### Scenario: Dry run of a mirror item
- **WHEN** the dry run finishes for a mirror item
- **THEN** it reports counts of files to create and to replace, and no source file has changed

#### Scenario: Last run failed
- **WHEN** an item's last run ended in Warning or Failure, or the item has never succeeded
- **THEN** the dry run shows that result next to the item, and an item that never succeeded is shown as having nothing to restore

### Requirement: The restore must be confirmed once for everything
The restore SHALL start only after the user completes the hold-to-confirm for the whole restore, shown after a dry run that did not fail and that is not older than the dialog session.

#### Scenario: No dry run
- **WHEN** a restore is requested without a successful dry run for the same selection
- **THEN** the request is refused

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
A restore SHALL be refused, with a message naming the folder, when the destination, the undo folder or the staging folder would not have the room needed plus a margin (the larger of 1 GiB and 10 %).

#### Scenario: Not enough room
- **WHEN** the dry run finds less free space than the restore needs
- **THEN** the dialog says so and offers no confirm button for the affected items

### Requirement: Backup content is untrusted
The restore SHALL treat everything on the target as untrusted. It SHALL resolve each item's folder on the mounted target to a real path that stays under the real item folder, SHALL list and read without following links, SHALL mount the target read-only with `ro,nosymfollow,nodev,nosuid,noexec` where the kernel supports them, and SHALL copy symlinks as safe links only (never one that leaves the copied tree).

#### Scenario: Planted symlink
- **WHEN** the backup contains a link `x -> /data`
- **THEN** nothing under `/data` is copied into a source folder or the undo folder

#### Scenario: Item folder is a link
- **WHEN** an item's folder on the target is a symlink
- **THEN** that item is refused with a readable message and nothing is written for it

### Requirement: A separate restore policy confines every write
Every restore command SHALL pass `restore_error`, which accepts only an allow-list of options, takes the target's item folder as the only source, and allows only two destinations: the item's own source root (resolved to its real path under the mapped roots) and the undo folder. It SHALL refuse `--delete*`, `--remove-source-files`, `--inplace`, `-e`, `--mkpath` and any option not on the list. The backup policy SHALL be unchanged.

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
A restore SHALL run through the same one-at-a-time queue as backups. It SHALL NOT mount or unmount a target that a running or queued backup uses; if the target is busy the request SHALL wait in the queue or be refused with a clear message.

#### Scenario: Backup running
- **WHEN** a backup to the same target is running when Restore is pressed
- **THEN** the restore does not mount the target until that backup has finished

### Requirement: A restore is its own kind of record
A restore SHALL be stored and shown as its own record kind, labelled in History, and SHALL NOT change any item's last success, "needs attention" state, schedule slot, retention pruning, hooks, source preflight, entity state or the target's `min_free_bytes` check.

#### Scenario: Bookkeeping untouched
- **WHEN** a restore succeeds for an item whose last backup was three days ago and overdue
- **THEN** the item is still shown as overdue, no hook fired, and the scheduled slot still runs

### Requirement: Results are reported per item
A restore SHALL end per item as Success, Warning or Failure, using the rsync exit-code mapping, and the whole restore SHALL be as bad as its worst item. A failing item SHALL NOT stop the others. The result SHALL name the undo folder and its size.

#### Scenario: One item fails
- **WHEN** one of three ticked items fails
- **THEN** the other two are still restored and the restore ends as Failure, listing which item failed

### Requirement: The maps are read-write only for restore, and the promise is reworded
The source maps SHALL be read-write in the add-on configuration, and backups SHALL still never write to a source: the backup policy and the unchanged `rsync_target_as_source` rule keep refusing it. DOCS, README and the Settings text SHALL say sources are read-only except during an explicit restore.

#### Scenario: Backup policy unchanged
- **WHEN** a backup plan names a source as an rsync destination
- **THEN** it is refused exactly as before

### Requirement: A written restore guide exists
DOCS.md SHALL contain a restore guide that works without HomeBackup running: the recovery chain through a Home Assistant backup (new HA, upload the HA backup with the key from the emergency kit, HomeBackup returns with its items), copying HA backup tars, config files, Immich (files back, then Immich's own database restore), reading USB and NAS copies on a PC, the permission caveats per target preset, and how to undo a restore from the undo folder by hand.

#### Scenario: Reading the guide
- **WHEN** a user whose Home Assistant is gone reads the guide
- **THEN** it tells them to restore the Home Assistant backup first and then use HomeBackup, and tells them how to read the copies without it
