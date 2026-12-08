# Spec Delta

## Purpose

Defines how a released version reaches users as a published image, and what must have been verified before 1.0.0, so that no user is offered a version they cannot install and no shipped feature is unchecked on real hardware.

## ADDED Requirements

### Requirement: Published multi-arch image
Each released version SHALL be published as one image reference that serves both amd64 and aarch64, referenced by `image:` in the add-on configuration, with an image tag equal to the add-on `version`, pullable without credentials.

#### Scenario: Pull on each architecture
- **WHEN** a Home Assistant instance on amd64 and one on aarch64 install the released version (checked by hand and recorded in `docs/VERIFICATION.md`)
- **THEN** each pulls the image for its own architecture and starts the add-on

### Requirement: A published version always has an image
The pipeline SHALL NOT make a `version` visible to Home Assistant before the image for that version exists, and SHALL NOT overwrite an image tag that already exists.

#### Scenario: Version raised without an image
- **WHEN** `version` in the add-on configuration names a tag that does not exist in the registry
- **THEN** the release check fails and the version is not released

#### Scenario: Tag already exists
- **WHEN** the pipeline would publish a tag that already exists
- **THEN** it leaves the existing image untouched and reports it

### Requirement: Upgrade from a locally built install
A Home Assistant instance running a locally built earlier version SHALL update to the published image through the normal update action, keeping its configuration, secrets and history.

#### Scenario: Update from the last locally built version
- **WHEN** a user with the locally built 0.9.x, or with 0.6.x or 0.5.0, presses Update to 1.0.0 (checked by hand on a real Home Assistant and recorded in `docs/VERIFICATION.md`)
- **THEN** the published image is pulled, the add-on starts, and items, targets, settings, share passwords and run history are unchanged

### Requirement: Store page and changelog
Each released version SHALL have a changelog entry, and the add-on SHALL ship a store README, DOCS, an icon and a logo.

#### Scenario: Release without a changelog entry
- **WHEN** `version` is raised and `CHANGELOG.md` has no entry for it
- **THEN** the release check fails

### Requirement: Every shipped feature is verified on real hardware before 1.0.0
Before 1.0.0 is released, every feature added after 0.5.0 SHALL have a recorded verification on real Home Assistant hardware, on both architectures.

#### Scenario: A feature without a record
- **WHEN** a maintainer prepares 1.0.0 and lists the features of 0.6.0 to 0.9.0
- **THEN** `docs/VERIFICATION.md` has, for each of them, a row with date, Home Assistant version, hardware, architecture and result, and 1.0.0 is not released while one is missing (a manual gate recorded in `docs/RELEASING.md`)
