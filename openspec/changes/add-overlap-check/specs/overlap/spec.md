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

### Requirement: Run gate
A run of an item with `overlap_delete` against an enabled item SHALL fail before anything is mounted. The other item's runs SHALL NOT be blocked. Disabled items SHALL NOT count.

#### Scenario: Victim keeps running
- **WHEN** item A (delete) overlaps item B
- **THEN** A's run fails with `overlap_delete` and B's run proceeds
