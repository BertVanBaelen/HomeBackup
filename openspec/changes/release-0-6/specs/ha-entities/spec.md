# Spec Delta

## Purpose

Makes the state of every backup item visible to Home Assistant, so dashboards and automations can show and react to the last result, the last good run and the next run without reading HomeBackup's own screens.

## ADDED Requirements

### Requirement: Per-item state in Home Assistant
HomeBackup SHALL publish to Home Assistant, for every item, the result of its last real run, the time of its last good run (success or warning), and the time of its next scheduled run.

#### Scenario: A run ends
- **WHEN** a scheduled or manual run of an item ends with a Warning
- **THEN** within one minute Home Assistant shows that item's last result as warning and its last good run as the end of that run

#### Scenario: Item that never ran
- **WHEN** an item has no real run yet
- **THEN** its last result and last good run read `unknown`, and its next run shows the next scheduled time

#### Scenario: Disabled or unscheduled item
- **WHEN** an item is disabled
- **THEN** its next run reads `unknown`

### Requirement: Dry runs and cancelled runs do not change the state
A dry run SHALL NOT change an item's published last result or last good run. A run cancelled by the user SHALL NOT change the published last good run, and SHALL be published as the last result `failure` with the message `cancelled`.

#### Scenario: Dry run after a failure
- **WHEN** an item's last real run failed and a dry run then succeeds
- **THEN** the published last result stays failure

#### Scenario: Cancelled run
- **WHEN** a user cancels a run of an item whose previous run succeeded
- **THEN** the published last result is failure with the message cancelled, and the published last good run is still the previous success

### Requirement: Entities survive Home Assistant restarts
Published state SHALL reappear within one minute after Home Assistant Core restarts, without restarting HomeBackup.

#### Scenario: HA restarts
- **WHEN** Home Assistant Core restarts while HomeBackup keeps running
- **THEN** within one minute every item's state is available again

### Requirement: Retention never erases the published state
Pruning run history SHALL keep, for every item, its newest real run and its newest good run, whatever the configured number of runs and number of days.

#### Scenario: Many dry runs
- **WHEN** an item has more dry runs than the configured number of runs kept
- **THEN** its newest real run and newest good run are still in the history and its published state is unchanged

### Requirement: Stable identity
Entity identifiers SHALL derive from the item's stable id, made safe for use in an entity id, and two items SHALL never share an entity. The displayed name SHALL follow the item's current name.

#### Scenario: Item renamed
- **WHEN** a user renames an item
- **THEN** its entity identifiers do not change and its displayed name does

#### Scenario: Ids that map to the same text
- **WHEN** two items have ids that differ only in characters that are not valid in an entity id
- **THEN** each has its own entities and neither overwrites the other

### Requirement: Deleted items disappear
HomeBackup SHALL remove the published state of a deleted item.

#### Scenario: Item deleted
- **WHEN** a user deletes an item
- **THEN** within one minute Home Assistant no longer reports that item's entities as current

### Requirement: Publishing never affects backups
A failure to reach Home Assistant, or a slow answer from it, while publishing SHALL be logged and SHALL NOT change a run's result, delay the scheduler, or delay an API request.

#### Scenario: Core API unreachable
- **WHEN** Home Assistant's API is unreachable when a run ends
- **THEN** the run keeps its result, a warning is logged, and publishing is retried at the next refresh

#### Scenario: Core API hangs
- **WHEN** Home Assistant's API accepts the connection and does not answer
- **THEN** scheduler checks and API requests continue at their normal speed while publishing waits
