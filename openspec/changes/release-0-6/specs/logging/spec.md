# Spec Delta

## Purpose

Lets an administrator choose how much the add-on writes to its own log, so a problem can be investigated in detail and normal operation stays quiet, without ever exposing secrets.

## ADDED Requirements

### Requirement: Log level controls the add-on log
The log level in Settings (info, warning, debug) SHALL control what the add-on process writes to its log, and a change SHALL take effect when saved, without restarting the add-on.

#### Scenario: Debug on
- **WHEN** the level is changed from info to debug and saved
- **THEN** debug messages appear in the add-on log from then on

#### Scenario: Warning
- **WHEN** the level is warning
- **THEN** informational messages are not written to the add-on log

### Requirement: Run logs stay complete
The per-run log shown in Run details SHALL contain the same lines at every log level.

#### Scenario: Warning level run
- **WHEN** a run happens with the level set to warning
- **THEN** its run log still shows the commands, exit codes and result

### Requirement: Secrets are never logged
No log level SHALL write share passwords, the Supervisor token, or any credential to the add-on log or a run log.

#### Scenario: Debug with a share target
- **WHEN** a run uses an SMB target with the level set to debug
- **THEN** neither the password nor the credentials file's content appears in any log
