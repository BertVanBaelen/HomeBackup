# Spec Delta

## Purpose

Defines the built-in Immich backup type: how Immich's media folder is copied to a target, in what order, and which checks stop a wrong source or a missing database dump from passing as a good backup.

## ADDED Requirements

### Requirement: Database dumps first
A plan of an Immich item SHALL copy the folder `backups/` of the source before any media. In Full mode the next step SHALL copy everything else except `backups/`, and except `thumbs/` and `encoded-video/` unless the item includes thumbnails.

#### Scenario: Full plan
- **WHEN** a Full Immich item with cleanup on is planned
- **THEN** the first Immich step copies `backups/` with `--delete`, and the second copies the rest of the source with `--exclude=/backups/` and `--exclude=/thumbs/`

### Requirement: Recent copies a list of recent files
In Recent mode the plan SHALL copy the dumps and the profile pictures in full and, of the other folders, only files modified since local midnight `window` days or calendar months before today (a month window clamps the day), by listing them with a read-only `find` and copying that list with `rsync --files-from`. Recent mode SHALL NOT delete on the target.

#### Scenario: Recent plan
- **WHEN** a Recent Immich item is planned
- **THEN** the Immich steps are, in order, an rsync of the dumps, an rsync of `profile/`, a `find` that captures the list `recent`, and an rsync that reads `{file:recent}`, and none has `--delete`

#### Scenario: Window in days
- **WHEN** the window is 30 days and today is 4 December 2026
- **THEN** the cutoff is 4 November 2026 at 00:00:00

#### Scenario: Window in months clamps the day
- **WHEN** the window is 1 month and today is 31 March 2026
- **THEN** the cutoff is 28 February 2026 at 00:00:00

#### Scenario: Cleanup in Recent is refused
- **WHEN** a Recent Immich item has cleanup on
- **THEN** its plan has the error `immich_delete_in_recent`

### Requirement: The list is validated and cleaned up
The runner SHALL write the output of the capturing `find` to a per-run file, SHALL fail the run with `capture_invalid_path` when an entry is outside the item's source, SHALL log how many files were selected, SHALL show the command with the placeholder `{file:recent}`, and SHALL remove the per-run directory when the run ends.

#### Scenario: Recent run
- **WHEN** a Recent run finishes
- **THEN** the media rsync reads a file named `recent.list`, a step reports "files selected", the log shows `{file:recent}` in the command, and `/data/tmp/<run id>` no longer exists

#### Scenario: Entry outside the source
- **WHEN** `find` prints `/etc/passwd`
- **THEN** the run fails with `capture_invalid_path`, only the dumps and profile rsync ran, and the target is unmounted

### Requirement: A failing list is graded
A `find` that exits with code 1 SHALL end the run as a Warning `list_partial` and the copy SHALL still run. Any other failure of `find` SHALL fail the run as `list_failed` without copying the media.

#### Scenario: find exits 1
- **WHEN** `find` exits with code 1
- **THEN** the run ends as a Warning with `list_partial` and the media is still copied

#### Scenario: find fails
- **WHEN** `find` exits with code 2
- **THEN** the run fails with `list_failed` and only the dumps and profile rsync ran

### Requirement: The source is checked before mounting
Before anything is mounted, the type SHALL read the source and fail the run when it cannot be listed (`immich_source_unreadable`) or holds none of Immich's folders `backups`, `encoded-video`, `library`, `profile`, `thumbs` and `upload` (`immich_root_invalid`). The same findings SHALL be shown as errors in the item check.

#### Scenario: Source is gone
- **WHEN** the source folder does not exist at run time
- **THEN** the run fails with `immich_source_unreadable` or `immich_root_invalid` and no command was run

#### Scenario: Wrong folder
- **WHEN** an Immich item's source is `/media/music`
- **THEN** its item check has the error `immich_root_invalid`

### Requirement: Deleting needs proof of media
A Full item with cleanup on SHALL be refused with `immich_media_unverified` unless `upload/` or `library/` holds at least one file; hidden files SHALL NOT count.

#### Scenario: No media found
- **WHEN** the source check runs for a Full item with cleanup on and `upload/` holds no file
- **THEN** it returns the single error `immich_media_unverified`

### Requirement: No dump is never Success
When the source holds no database dump, the run SHALL end as a Warning `immich_no_dumps` at best. In Full mode the dump step SHALL then drop `--delete`, and the source SHALL be checked again right before a deleting step, which SHALL fail the run with `immich_no_dumps` when the dumps have vanished.

#### Scenario: Recent run without a dump
- **WHEN** `backups/` is empty and a Recent run finishes
- **THEN** the result is Warning with `immich_no_dumps`

#### Scenario: Full plan without a dump
- **WHEN** `backups/` is empty and a Full item with cleanup on is planned and run
- **THEN** the dump step has no `--delete` and the run ends as a Warning

#### Scenario: Dumps vanish before the deleting step
- **WHEN** the dumps disappear from the source after the run started but before the deleting step
- **THEN** the run fails with `immich_no_dumps` and no rsync ran

### Requirement: A failed dump copy stops the media
When the rsync of the dumps fails, no later step SHALL run.

#### Scenario: Dump copy fails
- **WHEN** the dump rsync exits with code 11 in a Full run
- **THEN** the run fails and no media rsync ran

### Requirement: Folders are shown before the run
The item check SHALL list the top-level folders of the source with a tag: `backups` and `profile` full, `thumbs` and `encoded-video` skipped unless the item includes thumbnails, and every other folder `window` in Recent mode and `full` in Full mode.

#### Scenario: Recent item
- **WHEN** a Recent Immich item is checked
- **THEN** `backups` is tagged full and `library` is tagged window

### Requirement: find is read-only and confined
A step of any type that runs `find` SHALL be refused at plan time unless its start paths are inside the item's source and it uses none of `-exec`, `-execdir`, `-ok`, `-okdir`, `-delete`, `-fprint`, `-fprint0`, `-fprintf` or `-fls`.

#### Scenario: Unsafe find
- **WHEN** a type step runs `find /etc -print0`, or `find` on the source with `-delete` or with `-exec`
- **THEN** the plan has the error `find_outside_source` or `find_not_allowed` and nothing runs
