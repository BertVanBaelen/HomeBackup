# Spec Delta

## Purpose

Tells the user when two items write to the same place on a target, and refuses the destructive combination.

## ADDED Requirements

### Requirement: Overlap by destination
Two enabled items on the same target SHALL overlap when a destination of one equals, contains or is inside a destination of the other (path segments, case-folded unless the target is case-sensitive).

#### Scenario: Siblings are unrelated
- **WHEN** one item writes `Backups/ha` and another `Backups/hass`
- **THEN** there is no overlap

### Requirement: Severity
A deleting destination related to another item's destination SHALL be an error `overlap_delete` on the deleting item and a warning `overlap_deleted_by` on the other; otherwise the overlap SHALL be a warning (`overlap_shared`, or `overlap_duplicate` for the same source, type and destinations).

#### Scenario: My cleanup reaches into another item's folder
- **WHEN** an item that deletes on the target writes to `music/classical` and another enabled item on that target writes to `music`
- **THEN** the deleting item's check has the error `overlap_delete`, and it names the other item

#### Scenario: Another item's cleanup reaches into mine
- **WHEN** an item that does not delete writes to the same folder as an enabled item that does
- **THEN** its check has the warning `overlap_deleted_by`

#### Scenario: Plain copies only warn
- **WHEN** two enabled items that do not delete write to the same folder from different sources
- **THEN** the checked item has the warning `overlap_shared`; with the same source, type and folder it is `overlap_duplicate`

### Requirement: Run gate
A run of an item with `overlap_delete` against an enabled item SHALL fail before anything is mounted. The other item's runs SHALL NOT be blocked. Disabled items SHALL NOT count.

#### Scenario: Victim keeps running
- **WHEN** item A (delete) overlaps item B
- **THEN** A's run fails with `overlap_delete` and B's run proceeds
