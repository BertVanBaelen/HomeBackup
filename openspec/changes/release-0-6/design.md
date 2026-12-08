# Design

## Context

State on 2026-12-07 (read in this repo; see proposal.md for motivation):

- Version is 0.5.0 in `homebackup/config.yaml` and again hard-coded in `backend/homebackup/main.py:266`; `backend/pyproject.toml` and `frontend/package.json` say 0.1.0 and the generated `frontend/src/api/openapi.json` says 0.5.0. Five places, no single source, and `config.yaml` is not copied into the image (the Dockerfile copies only `backend/`, the built UI and the types document).
- The add-on has no `image:` key, so every user's Supervisor builds the Dockerfile (0.3.2 and 0.3.3 were both fixes that only a real HA OS install revealed: the build, then "Not Found", then a 502 behind proxies). The base image is already declared with `ARG BUILD_FROM=<default>` in the Dockerfile and there is no `build.yaml`.
- No `.github/`, no `.editorconfig`. The frontend has Vitest, no browser test runner. `oxlint` runs with the react, typescript and oxc plugins. The page code already uses `aria-*` attributes, and the hold-to-confirm button already handles Enter and Space and the page language is already set, so the accessibility work is mostly checking and fixing, not building.
- `Config.version = 1` exists (`config.py:18`) and is never read; there is no migration code. `history.py` creates its table without a schema version.
- `Settings.log_level` exists (`models.py:217`) and nothing reads it.
- Retention already runs after every run (`runner.py:217` calls `history.prune`).
- Every earlier change ends with a "Workflow follow-up" asking for a check on a real HA instance (hooks, scheduler, overlap, real-backups, user types); the Immich preset has no OpenSpec change at all, only `docs/superpowers/specs/2026-12-04-immich-preset-design.md`.
- Facts about publishing, entities and accessibility below come from primary pages opened on 2026-12-07 (HA developer docs, now under contributors.home-assistant.io where add-ons are called "apps"; the Supervisor source; WCAG 2.2 pages; the apps-example repository). Items the docs do not settle are marked **[UNVERIFIED]** and have a spike task.

## Goals / Non-Goals

**Goals:**
- Every claim of "works" for 0.3 to 0.5 backed by a recorded check on real hardware.
- Per-item state visible in Home Assistant, accessibility checked automatically and by hand, a first-run guide.
- A config and history upgrade story that is honest about what exists today.

**Non-Goals:**
- Archive output, restore and cloud targets: planned as 0.7.0 to 0.9.0 (`docs/ROADMAP.md`), each its own change after the product owner's open questions in the analyses are answered. The release pipeline and the final check are the change `release-1-0`.
- Languages beyond English and Dutch; an in-app updater; telemetry of any kind.
- A custom Home Assistant integration.
- Changing the requirements of the earlier OpenSpec changes (ticking boxes, marking boxes superseded, fixing stale pointers and adding the scenarios archive needs are bookkeeping, tasks 3.5, 3.7 and 10.1).

## Decisions

### D1. Verify on real hardware first, and gate the rest on it
Group 1 of the tasks comes first and records results in `docs/VERIFICATION.md` (one row per check: date, HA version, hardware, result). Defects become fixes with regression tests inside this change. Reason: every real-device run so far found problems unit tests could not (0.3.2, 0.3.3); the phases since have had none. Alternative considered: verify during release only. Rejected: a defect found at the end reshapes the work already done.

This change is the **0.6.0** release (roadmap phase 6): groups 1 to 6 and 8, and tasks 9.1 and 10.1 to 10.4. Group 1 gates changes to the paths it verifies and the release itself, not CI (group 2) or bookkeeping (group 3), which help it. The 1.0.0 final check and the image pipeline are the change `release-1-0`; archive output, restore and cloud targets are separate changes in between.

### D2. HA entities: start with the Core REST states endpoint, decided by a spike
Options, from the HA docs:

| Option | Registry entity, rename, area | Needs | Lives across HA restart | Effort |
|---|---|---|---|---|
| `POST /core/api/states/<id>` through the Supervisor proxy | No `unique_id` field in the documented body, so by the FAQ rules no UI settings or registry (inference) | `homeassistant_api: true` (already set) | The primary docs say nothing; forum reports say states are lost on restart **[UNVERIFIED]** | Small |
| MQTT discovery with `unique_id` | Yes | An MQTT broker; `services: mqtt:want` and `GET /services/mqtt` (needs no role) | Discovered entities stay unavailable until rediscovered unless config is retained (ghost-entity risk) | Medium, new runtime dependency |
| Fire events (`POST /api/events/<type>`) | No entity at all | `homeassistant_api` | n/a; events are written to the database | Small, but not what the roadmap asks for |
| Custom integration | Yes | A separate integration to build and install | Yes | Largest |

Decision (my call, to be confirmed by spike task 4.1): REST states, republished after every run and on each scheduler check (one minute), so a restart is healed within a minute. Entity ids use the item's stable id (`sensor.homebackup_<item id>_last_result`, `_last_success`, `_next_run`) with `friendly_name` set to the item's name, so a rename does not break automations. If the spike shows that states are unusable (not selectable in the UI, lost in ways republishing cannot fix), switch to MQTT with a broker check, and the tasks in group 4 are re-cut before apply. Deleting an item removes its states (the REST API's `DELETE /api/states/<id>` is **[UNVERIFIED]** here; the spike checks it).

Further rules found in review: publishing runs off the event loop (`ha._request` is synchronous `urllib`, 5 second timeout; three entities per item every minute would otherwise stall the scheduler and the API whenever Core is slow); entity ids are the item id made safe for an entity id with a collision rule (item ids are hand-editable); the retention pruning must keep each item's newest real and newest good run, otherwise 30 dry runs or a long quiet period turn the entities to `unknown`; a cancelled run is recorded as a failure with the message `cancelled` and that is what is published, with the message as an attribute. If MQTT is chosen, only the broker the Supervisor's services API reports may be used, because the privacy rule is that the add-on talks to no host the user did not configure, and the decision is written into `docs/DECISIONS.md` before any code ("change them here first").

Hooks (0.4) already let automations react to a run's end; entities add the dashboard view, not a second notification path.

### D3. CI uses the official add-on linter
Lint in CI with the official add-on linter. Its README now points to `frenck/action-app-linter` (usage `@v3.0.0`) while the apps-example workflow still pins `frenck/action-addon-linter@v2.21`: run both locally on `homebackup/` once, pick the one that works, pin it. The image pipeline (published multi-arch images, tags, ordering of "image" and "version") is decided in `release-1-0`, because the add-on is built on each user's device until then.

### D4. Upgrade guard now, migrations when first needed
Add the minimum that makes later change safe: refuse a config file whose `version` is newer than the code knows, keep it untouched, test that files written by 0.3.0, 0.3.3 and 0.5.0 load (generated by those versions' own code; 0.2.0 never shipped), and stamp the history database with `PRAGMA user_version`. No migration framework yet: with a single schema version there is nothing to migrate, and any code written now would be untested speculation.

Two corrections found in review. First, the existing "invalid file keeps the last good config" path only helps after a successful load: at start-up `ConfigFile` begins with an empty `Config()`, so a newer file means the add-on **runs with an empty configuration** (scheduler idle, saves refused, file untouched) and must say so prominently, not quietly keep running. Second, `Config` does not forbid extra fields, so an older add-on silently drops a field it does not know and its next save erases it; the guard protects only releases that contain it (0.6.0 onward), and the rule that makes it work is that **every schema addition bumps `Config.version`**, enforced by a test that compares the model's schema with a committed snapshot.

### D5. Accessibility: automated matrix in CI plus a short manual checklist
- Playwright with `@axe-core/playwright` over every page at 1024, 820 and 390 pixels (the widths in `docs/DECISIONS.md`) in both themes, in demo mode (`HOMEBACKUP_DEMO=1`), tags `wcag2a wcag2aa wcag21a wcag21aa wcag22aa`.
- Automated checks find about 57 % of issues on average (axe-core's own figure) and the W3C says human judgement is required, so the checklist covers what axe cannot: keyboard operation of hold-to-confirm and the swipe tabs (Kokonut components, behaviour **[UNVERIFIED]**), focus return from sheets, the WCAG 2.2 additions (2.4.11 focus not obscured, 2.5.7 dragging, 2.5.8 target size 24 px, 3.2.6 consistent help, 3.3.7 redundant entry, 3.3.8 accessible authentication, the last not applicable: there is no login), status announcements, and the Ingress iframe.
- Add the `jsx-a11y` lint rules if the installed `oxlint` supports them **[UNVERIFIED]**.
- Dutch: the existing parity test guarantees every English key has a Dutch key; correctness needs a native reader, which the product owner provides. That review is a task, not a spec behaviour.

### D6. Log level controls the add-on log only
`Settings.log_level` sets the Python logging level for the add-on process, applied on save. The per-run log (Run details) stays complete at every level: it is the user's evidence and filtering it would hide the very lines support needs. No level may print credentials (a test greps the log of a debug-level SMB run).

### D7. Bookkeeping is per box, not bulk
Each unticked box in `add-ui-shell-mock-api` (21) and `add-real-backups` (1) is checked against code and tests; a box is ticked only with evidence, and what is really missing (CI, browser tests, a real install) is covered by this change's groups. `openspec/specs/` is empty until the changes are archived; archiving comes last, after group 1, because the earlier changes' open follow-ups are exactly group 1. A short retroactive `add-immich-type` change is written from the Immich design document and the shipped code so the capability is not missing from the main specs.

## Risks / Trade-offs

- **Retention pruning can erase what the entities and Needs attention show** (dry runs count toward `keep_runs`; old good runs expire by age). Mitigation: task 4.3.
- **The upgrade guard protects only the versions that contain it.** 0.5.0 and older add-ons ignore `version` and silently drop unknown fields. Mitigation: DOCS says so, and 0.6.0 is the first release with the guard.
- **Real-device checks find defects and grow the scope.** Mitigation: time-box fixes, record every finding in `docs/VERIFICATION.md`, and fix only what blocks 0.6.0 or 1.0.0; move the rest to the roadmap.
- **Entities via REST are second-class** (no registry, may vanish at restart). Mitigation: spike first; republish every minute; MQTT as the fallback decision.
- **Accessibility fixes touch every page and the Kokonut components.** Mitigation: CI matrix first (it lists the work), fix by component.
- **No hardware in CI.** The mount, USB and Supervisor paths can only be checked by hand; the verification log is the record, and it must be repeated before each release that touches those paths.
- **A secret in HA backups.** `/data/secrets` is part of every HA backup of this add-on [HA environment docs; Supervisor `apps/app.py`]. Excluding it would lose credentials on restore, including it relies on HA's backup encryption (on by default). DOCS states this (see the `config-upgrade` spec).

## Migration Plan

1. Merge groups 1 to 6 and 8 as 0.6.0 through the existing local-build path (no `image:` yet).
2. Rollback: a user can go back to 0.5.0 only by reinstalling it; the config guard protects 0.6.0 onward, so a downgrade from 0.6.0 to 0.5.0 is safe only while no newer-schema field has been written (DOCS says so).

## Open Questions

- REST versus MQTT for entities (D2), settled by task 4.1.
- Whether `jsx-a11y` rules are available in the pinned `oxlint` (D5), settled by task 6.1.
- Whether the Immich retroactive change should also gain real-data verification results (task 1.7) in its spec; this does not alter any task here.
- **Scope.** This change was split on 2026-12-07 after the product owner decided that each new feature is its own 0.x version and 1.0.0 is a final check: the pipeline and the final check moved to `release-1-0`. If the entity spike picks MQTT, group 4 is re-cut and may become its own change (`add-ha-entities`).
- Which licence the repository gets (task 3.10).
