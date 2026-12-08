# Spec Delta

## Purpose

Defines how HomeBackup is tested on every change, so that a defect is caught before it ships.

## ADDED Requirements

### Requirement: Checks on every pull request
Every pull request SHALL run the backend lint and tests, the frontend lint, tests and production build, a check that the committed API schema and generated types are current, the Home Assistant add-on linter, an image build, and the accessibility matrix, and SHALL report failure when any fails.

#### Scenario: Stale generated types
- **WHEN** a pull request changes an API model without regenerating the OpenAPI file and the frontend types
- **THEN** the check fails and names the stale file

#### Scenario: Invalid add-on configuration
- **WHEN** a pull request leaves `homebackup/config.yaml` with an error the add-on linter reports
- **THEN** the check fails
