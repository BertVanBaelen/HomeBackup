# Spec Delta

## Purpose

Lets a finished run notify or trigger Home Assistant by calling a script, never a shell command.

## ADDED Requirements

### Requirement: Hook scripts by result
When a real run ends, the system SHALL call the script chosen for its result (Success, Warning or Failed) through the Home Assistant API. An item's hook SHALL win over the Settings default; an item hook that is unset SHALL use the default; an item hook that is empty SHALL call nothing.

#### Scenario: Default hook
- **WHEN** an item has no failure hook of its own, Settings sets `script.backup_failed`, and the run fails
- **THEN** `script.backup_failed` is called

#### Scenario: Item override
- **WHEN** an item's success hook is `script.notify_phone` and Settings sets `script.backup_ok`
- **THEN** a successful run calls `script.notify_phone` only

#### Scenario: Hook switched off for an item
- **WHEN** an item's success hook is empty
- **THEN** a successful run calls no script

### Requirement: Run data as variables
The call SHALL pass the variables `item` (name), `result`, `files`, `bytes`, `deleted`, `exit_code` and `message` (message code).

#### Scenario: Failed run
- **WHEN** rsync exits with code 11
- **THEN** the call carries `result: failure`, `exit_code: 11` and `message: rsync_failed`

### Requirement: Only Home Assistant scripts
A hook SHALL be a `script.*` entity id, validated when saved and again before calling. HomeBackup SHALL NOT run shell commands for hooks.

#### Scenario: Not a script
- **WHEN** a hook value such as `rm -rf /` or `light.kitchen` is saved
- **THEN** the save is rejected

### Requirement: Hooks never change the result
A failing hook (script missing, HA unreachable) SHALL be written to the run's log as a warning and SHALL NOT change the run's result or block the queue.

#### Scenario: HA unreachable
- **WHEN** the call to Home Assistant fails after a successful run
- **THEN** the run stays Success and its log has a warning naming the script

### Requirement: No hook for dry or cancelled runs
Dry runs and runs cancelled by the user SHALL NOT call a hook.

#### Scenario: Dry run
- **WHEN** a dry run finishes
- **THEN** no script is called
