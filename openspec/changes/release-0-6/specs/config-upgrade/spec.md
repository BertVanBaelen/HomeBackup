# Spec Delta

## Purpose

Keeps a user's configuration and run history safe across versions: an older HomeBackup never damages data written by a newer one, an old file keeps loading, and users know what Home Assistant backs up.

## ADDED Requirements

### Requirement: Newer config files are refused without damage
When `homebackup.yaml` declares a schema version newer than the running version knows, HomeBackup SHALL NOT load it, SHALL run with an empty configuration (no items run, no schedule fires) because at start-up there is no earlier good configuration, SHALL refuse every save, SHALL report prominently that the file was written by a newer HomeBackup, and SHALL NOT overwrite the file.

#### Scenario: Downgrade
- **WHEN** a file with a higher `version` than the running version is present at start-up
- **THEN** the configuration status shows an invalid file with a message naming the newer version, the scheduler starts nothing, and the file on disk is unchanged after any save attempt

### Requirement: Older config files keep loading
A configuration file written by any version users ran (0.3.0 and later; 0.2.0 never shipped) SHALL load in the current version without manual edits.

#### Scenario: The oldest shipped shape
- **WHEN** a file written by version 0.3.0, by 0.3.3 or by 0.5.0 is loaded
- **THEN** its items, targets and settings are present, new fields have their defaults, and the file is not rewritten until the user saves

### Requirement: Schema changes are versioned
Every change to the configuration schema SHALL change `Config.version`, so that the newer-file guard can recognise it.

#### Scenario: Model changed without a version bump
- **WHEN** the configuration model's schema differs from the committed snapshot and `Config.version` is unchanged
- **THEN** the test suite fails and says to bump the version and update the snapshot

### Requirement: History database carries a schema version
The run history database SHALL carry a schema version, and an existing unversioned database SHALL be stamped with it without losing runs.

#### Scenario: Existing database
- **WHEN** the current version opens a history database created by an earlier version
- **THEN** all earlier runs are still listed and the database now reports a schema version

### Requirement: Documented backup scope
DOCS SHALL state what a Home Assistant backup of this add-on contains: its configuration folder and its private data folder, including share credentials and run history.

#### Scenario: Reading the documentation
- **WHEN** a user reads the upgrade and backup section of DOCS
- **THEN** it names the configuration file, the credentials and the history as part of an add-on backup
