# Spec Delta

## Purpose

Lets a user add backup types as folders, runs their code only after approval, and holds every type to one build policy.

## ADDED Requirements

### Requirement: Approval before execution
The system SHALL NOT import or call a user type's `plan.py` until the admin has approved the fingerprint of its current `type.json` and `plan.py`. A changed file SHALL require approval again. The module SHALL be built from exactly the bytes that were fingerprinted.

#### Scenario: Unapproved type
- **WHEN** a valid user type folder is present and not approved
- **THEN** it is listed with state `needs_approval` and its fingerprint, its code is not executed, and an item using it fails with `type_not_approved`

#### Scenario: Edited after approval
- **WHEN** `plan.py` of an approved type changes
- **THEN** the type is `needs_approval` again

### Requirement: Built-in ids are reserved
A user type SHALL NOT replace or shadow `rsync`, `immich` or any loaded type.

#### Scenario: A user type with a built-in id
- **WHEN** a user folder declares the id `rsync` or `immich`
- **THEN** the built-in type stays loaded and keeps its code, and the user folder is listed as `user/<id>` with the error `type_id_reserved`

### Requirement: One choke point
Every call into a type (import, steps, folders, preflight) SHALL run off the event loop with a time limit; an exception SHALL give `type_failed` and a time-out `type_timeout`.

#### Scenario: A type raises or returns nonsense
- **WHEN** `steps` raises an exception, returns something that is not a list of valid steps, or `folders` or `preflight` raises or returns the wrong kind of value
- **THEN** the call fails with `type_failed`

#### Scenario: A type hangs
- **WHEN** a type's import or `steps` runs longer than the time limit
- **THEN** the call fails with `type_timeout`, the event loop keeps ticking meanwhile, and a repeat call fails at once until the types are reloaded

### Requirement: Build policy for every type
A plan SHALL be refused when `Item.source` is outside the mapped source folders, when a type step uses a program other than `rsync` or `find`, when an rsync option is not on the allow-list (including options from the target's rsync flags), or when an rsync source is not inside the item's source.

#### Scenario: Smuggled rsh
- **WHEN** a plan contains `rsync -e sh ...`
- **THEN** the plan has an `argv_not_allowed` error and nothing runs
