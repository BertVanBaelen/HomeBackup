# Spec Delta

## Purpose

Helps a new user get from an empty install to a first verified backup, and makes every empty list explain what to do next instead of showing nothing.

## ADDED Requirements

### Requirement: First-run guide
When no target and no item exist, the Dashboard SHALL show a short guided sequence: add a target, add an item, run a dry run. Each step SHALL link to the screen where it is done and show whether it is complete.

#### Scenario: Fresh install
- **WHEN** a user opens HomeBackup with no targets and no items
- **THEN** the Dashboard shows the three steps, with the first one active

#### Scenario: Target added
- **WHEN** the user has a target but no item
- **THEN** the first step shows as done and the second as active

### Requirement: The guide never blocks
The guide SHALL disappear once at least one item has had a real or dry run, SHALL NOT appear on an install where an item has already run, and SHALL NOT prevent use of any other screen. A target and an item that has not run yet still show the guide, because its last step (the dry run) is the way to finish it.

#### Scenario: Existing install after upgrade
- **WHEN** a user upgrades an install whose items have already run
- **THEN** no guide is shown

#### Scenario: Item not run yet
- **WHEN** the user has a target and an item that has not run
- **THEN** the first two steps show as done and the dry run as active

### Requirement: Empty states
Every list (items, run history, targets, backup types, source folder tree) SHALL show a message that says why it is empty and offers the next action, in English and Dutch.

#### Scenario: No runs yet
- **WHEN** History has no runs for the chosen filter
- **THEN** it shows that nothing matches or nothing ran yet, and the way to clear the filter or start a run
