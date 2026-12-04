# Spec Delta

## Purpose

Starts items on their cron schedule in the Home Assistant time zone, and catches up on missed runs once.

## ADDED Requirements

### Requirement: Scheduled runs in the HA time zone
The scheduler SHALL check every enabled item with a valid cron expression at start-up and then at least once a minute, evaluate the expression in the Home Assistant time zone, and submit an item whose latest scheduled time has passed without a run since to the runner with trigger `scheduled`.

#### Scenario: Slot passes
- **WHEN** an item is scheduled at `0 3 * * *`, its last run started at 03:00 the day before, and the time is 03:00:30 today
- **THEN** the item is submitted once with trigger `scheduled`

#### Scenario: Nothing due
- **WHEN** an item's last run started after its latest scheduled time
- **THEN** it is not submitted

#### Scenario: Disabled or invalid
- **WHEN** an item is disabled or its cron expression is invalid
- **THEN** it is never submitted

### Requirement: Missed runs are caught up once
When several scheduled times were missed, the scheduler SHALL submit the item once, not once per missed time. A new item with no run SHALL wait for its first occurrence after it was seen instead of running at once. Dry runs SHALL NOT count as a run.

#### Scenario: Add-on was off for three days
- **WHEN** a daily item last ran three days ago and the add-on starts
- **THEN** the item is submitted once

#### Scenario: New item
- **WHEN** an item is created at 10:00 with schedule `0 3 * * *`
- **THEN** it is not submitted until 03:00 the next day

### Requirement: Catch-up waits for the target
The scheduler SHALL NOT submit a due item whose target is not available (drive not found, share unreachable). The item stays due and SHALL be submitted at the first check after the target appears. No failed run is recorded for the wait.

#### Scenario: Drive plugged in later
- **WHEN** a due item's USB drive is missing at start-up and is plugged in later
- **THEN** the item is submitted within one check interval after the drive is found

### Requirement: Scheduler follows the queue rules
Scheduled submissions SHALL follow the same queue rules as manual ones: a request for an item that is already queued or running SHALL be ignored, and the scheduler SHALL keep running after any error.

#### Scenario: Already queued
- **WHEN** a due item was already queued by hand
- **THEN** it stays queued once and the scheduler continues with the other items
