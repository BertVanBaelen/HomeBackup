# Proposal

## Why

Roadmap phase 6 (0.6.0). The phases built so far (0.3 to 0.5) are verified by unit tests only: every earlier change still has an open "check on a real Home Assistant instance" follow-up, there is no CI, and the README and the OpenSpec bookkeeping are stale. The next three features (archive output 0.7.0, restore 0.8.0, cloud targets 0.9.0, each its own version) and the 1.0.0 final check need a verified, hardened base. See `docs/ROADMAP.md` phases 6 to 10.

## What Changes

- **Real-device verification** of 0.3 to 0.5, which no one has done (mounting USB and SMB/NFS, schedules and catch-up, hooks, overlap case folding, user types, Immich on real data, Test target during a run), plus one check that costs nothing: a Hetzner Storage Box as an SMB share target with `seal`. Defects found get a fix and a regression test.
- **CI** on GitHub: backend lint and tests, frontend lint, tests and build, a stale-API-types check, the Home Assistant add-on linter, an image build check and the accessibility matrix.
- **HA entities** per item (last result, last good run, next run) for dashboards and automations.
- **Log level** setting actually controls the add-on log (it is stored today and used nowhere).
- **Accessibility** to WCAG 2.2 AA with an automated check in CI plus a manual checklist; Dutch translation review; empty states and a first-run guide.
- **Upgrade path**: a config-file version guard (the add-on runs with an empty configuration and refuses saves rather than damaging a newer file) and a history-database schema stamp, so a later version can migrate and a guarded older one does not damage newer data.
- **Small hardening found while analysing the next features**: Test target never touches a real mount point and never runs during a run; item source paths are resolved to real paths; credential files are created `0600` atomically and `/data/tmp` is swept at start-up; retention keeps each item's last real and last good run; explicit step roles in plans and the runner (no behaviour change), the shared prerequisite of archive output and cloud targets; a `LICENSE`.
- **Bookkeeping**: README status, stale OpenSpec task boxes checked against the code, retroactive spec for the Immich preset, the finished changes made valid, archived and their specs synced into `openspec/specs/`.

Corrections to the earlier to-do list: "Check again" for the config already exists (`POST /config/check`), and retention pruning already runs after every run (0.3.0), so neither is new work here; retention only gets a verification test and a DOCS line.

Not in this change: the three features (analysed in `docs/superpowers/specs/2026-12-07-*-analysis.md`, planned as 0.7.0 to 0.9.0, each its own change) and the release pipeline plus final check (change `release-1-0`).

## Capabilities

### New Capabilities
- `ha-entities`: publishing per-item backup state to Home Assistant.
- `ci`: checks that run on every pull request.
- `config-upgrade`: schema versioning of the config file and history database, and what Home Assistant backs up.
- `accessibility`: WCAG 2.2 AA behaviour of every page.
- `first-run-onboarding`: first-run guidance and empty states.
- `logging`: the log level setting.

### Modified Capabilities
- None. `openspec/specs/` is empty because no change has been archived yet; the earlier changes' capabilities (scheduler, hooks, backup engine, and so on) are added to it by the archive step in this change.

## Impact

- New: `.github/workflows/`, `homebackup/README.md`, `.editorconfig`, `LICENSE`, a Playwright accessibility check (dev and CI only), `docs/VERIFICATION.md`, `docs/ACCESSIBILITY.md`.
- Changed: `Dockerfile` (a build argument for the version), backend `ha.py`, scheduler and runner hooks for entity updates, `plans.py` and `runner.py` (step roles), `store.py` (Test target), `policy.py` (source real paths), `config.py` (credential file creation), `history.py` (pruning), `main.py` (logging, version), frontend pages and i18n (accessibility fixes, onboarding, empty states), DOCS.md, CHANGELOG.md, README.md, ROADMAP.md, `docs/DECISIONS.md` (entity mechanism, log level), and the delta specs of `add-overlap-check` and `add-user-types` (missing scenarios).
- Dependencies: dev and CI only (Playwright, `@axe-core/playwright`); no new runtime dependency unless the entity spike (design D2) chooses MQTT.
- Behaviour users see: new entities, a first-run guide, a working log level, a safer Test target.
