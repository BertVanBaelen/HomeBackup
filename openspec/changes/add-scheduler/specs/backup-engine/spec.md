# Spec Delta

## MODIFIED Requirements

### Requirement: Queue, cancel and dry run
Runs SHALL execute one at a time add-on wide, in request order (FIFO), whether requested by hand or by the scheduler. A request for an item that is already queued or running SHALL be refused. Because runs never overlap, two items on the same target SHALL never use it at the same time. Cancel SHALL stop the running process and unmount. A dry run SHALL run the same plan with rsync in dry-run mode and SHALL be shown as a Dry run in history.

#### Scenario: Cancel a copy
- **WHEN** the user cancels a run during the rsync step
- **THEN** rsync is stopped, the target is unmounted, and the run is Failed with message `cancelled`

#### Scenario: Duplicate request
- **WHEN** an item is queued or running and another run of it is requested
- **THEN** the request is refused with a conflict and the queue is unchanged

#### Scenario: Two items on one target
- **WHEN** two items on the same target are requested together
- **THEN** the second starts only after the first has finished and unmounted

## ADDED Requirements

### Requirement: Needs attention
The status SHALL list an enabled item as needing attention when the first scheduled time after its last good run (Success or Warning, dry runs excluded) is more than `overdue_days` days in the past, with the days since that last good run and its latest run.

#### Scenario: Overdue
- **WHEN** a daily item last succeeded 9 days ago and `overdue_days` is 7
- **THEN** it is listed as needing attention with 9 days since success

#### Scenario: Recent failure only
- **WHEN** a daily item succeeded yesterday and failed today
- **THEN** it is not listed
