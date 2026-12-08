# Tasks

This change is the 0.6.0 release (roadmap phase 6). The 0.7.0 to 0.9.0 features and the 1.0.0 final check and image pipeline (`release-1-0`) are separate changes. Group 1 gates changes to the paths it verifies and the release itself. Groups 2 and 3 do not depend on it and may run alongside it, because CI and bookkeeping make its findings cheaper to fix.

## 1. Verify 0.3 to 0.5 on a real Home Assistant

- [ ] 1.1 Install the add-on built from this repository on a real HA OS instance and open it from the sidebar and the companion app; verify theme and language follow HA, the browser network log shows no request outside the HA host, and the result (date, HA version, hardware, architecture) is a row in `docs/VERIFICATION.md`
- [ ] 1.2 Test target and run an item on a USB exFAT drive, a USB ext4 drive, an SMB share and an NFS share; verify each run ends Success, `mount` inside the add-on shows no HomeBackup mount afterwards, and no share password appears in any log or API response
- [ ] 1.3 Scheduler: verify a schedule fires on time in the HA time zone, a restart catches up one missed slot once, and a drive plugged in later is picked up within a minute
- [ ] 1.4 Hooks: verify a real HA script receives `item`, `result`, `files`, `bytes`, `deleted`, `exit_code` and `message` for a Success, a Warning and a Failure, and that a dry run and a cancelled run call none
- [ ] 1.5 Overlap: verify `Photos` and `photos` count as the same folder on an exFAT target and as different folders on ext4, and that a deleting item is blocked with the readable message
- [ ] 1.6 User types: verify a type folder dropped in through Samba shows as needing approval after Refresh, approval through Ingress shows the code first, a one-character change asks again, and a `plan.py` that hangs leaves the UI and the scheduler responsive
- [ ] 1.7 Immich on a real `UPLOAD_LOCATION` (a copy is fine): verify Full and Recent with the dumps present and absent, that Recent selects the same files as a hand-run `find -newermt` with the same cutoff, and that a deleting Full run refuses when no photos are found (the Immich preset had no earlier real-data check)
- [ ] 1.8 Press Test target on a saved target while a run is using that same target and record what the second mount and the `umount` do to the live run. The code path is a defect whatever Linux does: `test_target` uses `temp = bool(t.password) or not t.id`, so every saved drive, saved NFS target and saved SMB target without a retyped password is probed at the real mount point, with the edited unsaved fields, and the `umount` result is ignored. Fix it: the probe always gets its own temporary mount point, and Test target is refused with 409 while a run uses or has queued that target (refuse, do not queue: the queue stays for backup runs, DECISIONS.md "Concurrency"); verify regression tests for both
- [ ] 1.9 With the product owner's Hetzner Storage Box: mount it as an SMB share target with the `seal` mount option (External Reachability switched on), run an item, and record whether port 445 works from the user's network, the speed with many small files, and that no password appears in any log; this tells whether SMB is usable from the owner's network (the cloud change adds an SFTP preset either way, for networks where port 445 is blocked)
- [ ] 1.10 Every defect found has a fix with a regression test or a roadmap entry with its reason; verify `docs/VERIFICATION.md` has no row without a result

## 2. CI

- [ ] 2.1 Add `.github/workflows/ci.yml` with a backend job (Python 3.12, install with the dev extra, `ruff check`, `pytest`); verify it passes on a pull request
- [ ] 2.2 Add a frontend job (Node 22, `npm ci --legacy-peer-deps`, `npm run lint`, `npm test`, `npm run build`); verify it passes on a pull request
- [ ] 2.3 Add a stale-files check that regenerates the OpenAPI file and the frontend types and fails on any `git diff`; verify with a branch that changes a model without regenerating
- [ ] 2.4 Add the add-on linter job; run both candidate actions locally on `homebackup/` first (design D3), pin the one that works, and verify the job passes or lists only warnings recorded in `docs/VERIFICATION.md`
- [ ] 2.5 Add an image build check (amd64) on pull requests; verify the build succeeds and the container answers on port 8099

## 3. Bookkeeping and repo hygiene

- [x] 3.1 Update the README status line and links to the current version; verify no stale "0.3" remains and every link resolves
- [x] 3.2 Add `.editorconfig` matching the existing code (Python 4 spaces, line length 110 as in ruff; TypeScript and JSON 2 spaces); verify with `git diff` that no existing file needs reformatting
- [x] 3.3 Make `homebackup/config.yaml` the one source of the version. Today it is in five places: `config.yaml` (0.5.0), `main.py:266` (0.5.0), `backend/pyproject.toml` (0.1.0), `frontend/package.json` (0.1.0) and the generated `frontend/src/api/openapi.json` (0.5.0). `config.yaml` is not in the image (the Dockerfile copies only `backend/`, the built UI and the types document), so the backend cannot read it at run time: pass the version in as a build argument into an `ENV` (the Supervisor's local build and the builder's `version:` input are both expected to supply `BUILD_VERSION`; confirm in this task), read it in `main.py` with a `0.0.0-dev` fallback outside the image, drop or generate the other copies, and decide whether the generated API schema carries the version (it would then change on every release) or the stale-files check ignores that field; verify with a test that fails when the remaining copies disagree
- [ ] 3.4 Add `homebackup/README.md` as the store page (what it does, the privileges and why, link to DOCS); verify the file sits next to `config.yaml` and the add-on linter accepts the folder
- [x] 3.5 Check each of the 22 unticked boxes in `add-ui-shell-mock-api` (21) and `add-real-backups` (1) against code and tests. Three outcomes: ticked with evidence; mapped to a task in this change (CI to group 2, browser tests to group 6, real install to 1.1); or **superseded with the reason written on the box's line and not ticked** (for example box 1.2 of `add-ui-shell-mock-api` asks for a `build.yaml`, which is deprecated and deliberately absent, and box 8.1 names 1280 px where `docs/DECISIONS.md` uses 1024). Verify with a mapping table at the end of this file listing all 22 boxes and their outcome (`openspec list` shows only task counts, so it cannot prove the mapping)
- [x] 3.6 Write the retroactive `add-immich-type` change (spec and tasks, all done) from `docs/superpowers/specs/2026-12-04-immich-preset-design.md` and `types/immich/`; verify `openspec validate add-immich-type` passes and the spec's scenarios match the Immich tests in `tests/test_immich.py`
- [x] 3.7 Keep `docs/ROADMAP.md` in step with this change (it already points phases 6 and 7 here, marks "Check again" and retention as built, links the three analyses, and lists the upgrade guard under the 0.6.0 milestone where group 8 puts it) and fix the stale `add-backup-engine` pointer in the follow-up of `add-ui-shell-mock-api`. That is a pointer, not a requirement: the earlier changes' requirements are not rewritten (design non-goals). Verify every link resolves and the table matches `openspec list`

- [x] 3.8 Resolve each item's source to its real path at run start and require it to stay under the read-only source roots (`policy.source_ok` compares normalised paths only, so a symlink inside `/share` or `/media` that points at `/data` passes today); verify a test with a planted symlink source that is refused with a readable message
- [x] 3.9 Create credential files atomically with mode `0600` (`ConfigFile.set_password` writes and then chmods, which leaves a window at the default umask) and sweep `/data/tmp` at start-up (a crash or SIGKILL mid-run leaves the run's temp directory, because it is removed only in `finally`); verify tests for the file mode at creation and for the sweep
- [ ] 3.10 Add a `LICENSE` file once the product owner has chosen the licence (the repository has none, and the add-on store page and the apps-example repository both expect one); verify the repository page shows it and the store README names it
- [x] 3.11 Give plan steps explicit roles instead of the runner inferring that the last step is the unmount (`runner.py:121`), with no behaviour change: the shared prerequisite of the archive and cloud features, whose plans need internal and non-mount steps; verify the existing suites pass unchanged and a test builds and runs a plan that has no unmount step

## 4. HA entities

- [ ] 4.1 Spike on a real HA (design D2): POST a state through the Supervisor proxy, restart Core, observe whether it persists, check how it appears in entity pickers and dashboards, set `friendly_name`, and try `DELETE`; record in `docs/VERIFICATION.md`; write the decision into `docs/DECISIONS.md` first ("change them here first"); if REST is unusable choose MQTT (only the broker the Supervisor's services API reports, never a host from user input) and re-cut 4.2 to 4.7 before continuing, and consider moving group 4 into its own change (design Open Questions)
- [x] 4.2 Compute per-item state in the backend (last real result excluding dry runs, last good run, next run); verify unit tests for never-ran, disabled, dry run after failure, cancelled run
- [x] 4.3 Make history pruning keep, per item, the newest real run and the newest good run whatever `keep_runs` and `keep_days` say (`History.prune` deletes per item by count and age, dry runs count toward `keep_runs`, so thirty dry runs push out the last real result and an old last-good run vanishes, which would flip the entities and the Needs attention card to unknown); verify tests for both cases
- [x] 4.4 Publish after every run and on each scheduler check, **off the event loop** (`ha._request` is synchronous `urllib` with a 5 second timeout; run it with `asyncio.to_thread`, as hooks do); verify a test with a fake Core that hangs (not only one that fails fast) shows the run result, the scheduler tick and an API request all unaffected and a warning logged
- [x] 4.5 Entity ids from the item's stable id made safe for an entity id (lowercase letters, digits and underscores; item ids are hand-editable and only checked for uniqueness) with a collision rule that never lets two items share an entity, `friendly_name` from its name, states removed when an item is deleted; verify tests for rename, delete, an id with unusual characters and two ids that slug to the same text
- [x] 4.6 Demo mode uses a no-op publisher; verify the demo and test suites pass with no network
- [x] 4.7 Document the entities, with an example automation and a dashboard card, in DOCS.md and CHANGELOG.md; verify a test builds the documented ids from sample items and matches the DOCS text

## 5. Settings that must do what they say

- [x] 5.1 Apply `settings.log_level` to the add-on's Python logging at start-up and on save (design D6); verify tests that switching info, warning and debug changes what is emitted without a restart
- [x] 5.2 Verify with a test that a debug-level run on an SMB target writes the password, the credentials file content and the Supervisor token to no log
- [x] 5.3 Verify that the run log is identical at every log level
- [x] 5.4 Check that the existing history tests cover `keep_runs` and `keep_days` pruning after a run; add what is missing; add a retention paragraph to DOCS.md and verify it matches the tests' numbers

## 6. Accessibility, Dutch and first run

- [x] 6.1 Add Playwright and `@axe-core/playwright` as dev dependencies and a script that opens every page in demo mode at 1024, 820 and 390 px in both themes with the tags `wcag2a wcag2aa wcag21a wcag21aa wcag22aa`; check whether the pinned `oxlint` offers `jsx-a11y` rules and enable them if so; verify the script runs locally and lists violations
- [x] 6.2 Fix every reported violation; verify the matrix reports zero
- [x] 6.3 Confirm hold-to-confirm works by holding Enter or Space with early release cancelling (the Kokonut button already handles both keys, `hold-button.tsx` lines 141 and 295-312); verify component tests for pointer and keyboard and fix only what fails
- [x] 6.4 Confirm sheets trap focus and return it to their trigger on close (they are vaul/Radix drawers, which are expected to); verify tests for Escape and for Tab at the last control and fix only what fails
- [x] 6.5 Announce run completion, save results and errors through live regions; verify tests that the live region text changes when a run ends
- [x] 6.6 Confirm the document language follows the chosen or HA language (`App.tsx` already sets `documentElement.lang`); verify a test for Dutch and Automatic
- [x] 6.7 Check target size (24 px) and focus not obscured by the sticky header; verify with axe where it can and with the manual checklist where it cannot
- [ ] 6.8 Write `docs/ACCESSIBILITY.md` with the manual checklist (hold-to-confirm and swipe tabs by keyboard, focus return, WCAG 2.2 additions, one screen-reader pass inside the Ingress frame) and record the results; verify every checklist line has a result and a date
- [ ] 6.9 Run the accessibility matrix in CI; verify a deliberately broken label fails the job
- [ ] 6.10 The product owner reads every Dutch string in context; findings are fixed; verify `i18n/parity.test.ts` still passes and the review is noted in `docs/VERIFICATION.md`
- [x] 6.11 Add empty states with the next action for items, History, backup types and the folder tree (Targets has one); verify component tests in English and Dutch
- [x] 6.12 Add the first-run guide (design in the `first-run-onboarding` spec); verify tests for fresh install, target only, existing install after upgrade, and after the first dry run

## 7. Release pipeline

Moved to the change `release-1-0` (the pipeline is part of the 1.0.0 release, after the three features).

## 8. Config and history upgrade guard

- [x] 8.1 Refuse a `homebackup.yaml` whose `version` is newer than the code knows. At start-up there is no last good configuration to keep (`ConfigFile` begins with an empty `Config()`), so the add-on then runs with an empty configuration: scheduler idle, saves refused, the file never overwritten, and an error naming the newer version shown on the Dashboard and in Settings; verify tests for load, the status API, a save attempt and the scheduler staying idle
- [x] 8.2 Make every schema addition bump `Config.version` (the model does not forbid extra fields, so an older add-on silently drops a field it does not know and its next save erases it; the guard only protects releases that contain it, 0.6.0 onward) and add a test that fails when the `Config` model's schema changes without `Config.version` changing; verify by changing the model on a branch
- [x] 8.3 Add fixtures of config files written by the versions users actually ran (0.3.0 at commit `d986f9e`, tag `v0.3.3`, and 0.5.0), generated by saving a config through that version's code rather than written by hand (version 0.2.0 never shipped and commit `79b9b50` holds no sample file); verify all load with defaults for new fields and are not rewritten until a save
- [x] 8.4 Stamp the history database with `PRAGMA user_version`; verify a database created before the stamp keeps all its runs and reports the version afterwards
- [x] 8.5 Add an upgrade and backup section to DOCS.md (what an HA backup of this add-on contains: the config folder, share credentials and history; that HA backups are encrypted by default); verify the text names each of the three

## 9. Documentation

- [ ] 9.1 Write the 0.6.0 CHANGELOG entry; verify it lists the verification results and every user-visible change of groups 1 to 6 and 8

The troubleshooting section, store screenshots, the 1.0.0 CHANGELOG entry and the security review moved to `release-1-0`.

## 10. Close out

- [x] 10.1 Make the earlier changes valid so they can be archived: `openspec validate --all --strict` fails today for `add-overlap-check` (requirement "Severity" has no scenario) and `add-user-types` ("Built-in ids are reserved" and "One choke point" have no scenario), and archive refuses a change that does not validate; add the scenarios from the shipped behaviour and its tests; verify `openspec validate --all --strict` passes
- [ ] 10.2 After group 1 passes, archive the earlier changes in dependency order (`add-ui-shell-mock-api`, `add-real-backups`, `add-scheduler`, `add-hooks`, `add-immich-type`, `add-user-types`, `add-overlap-check`) and sync their specs (the CLI already notes that `add-scheduler`'s delta needs the `backup-engine` spec that `add-real-backups` creates, hence the order); verify `openspec/specs/` lists their capabilities and `openspec validate --all --strict` passes
- [ ] 10.3 Release 0.6.0 through the local-build path; verify its CI run and the update on a real HA
- [ ] 10.4 Archive this change after 0.6.0 is installed on a real HA

## Workflow follow-up

- The three features are planned as 0.7.0 (archive output), 0.8.0 (restore) and 0.9.0 (cloud targets), each its own OpenSpec change, written only after the product owner has answered the questions that the analyses (`docs/superpowers/specs/2026-12-07-*-analysis.md`) still list as open.
- The restore analysis found that Test target's shared mount point is a defect today (task 1.8); the cloud and archive analyses list hardening that overlaps tasks 3.8 and 3.9, so those tasks belong to this change.
- Scenarios that cannot run in CI (Home Assistant restart, a screen-reader pass) are verified by hand and recorded as rows in `docs/VERIFICATION.md`; the spec scenarios that name them are manual checks.

## Mapping of the 22 unticked boxes (task 3.5)

Checked on 2026-12-08 against the code and tests at `HEAD`. "Ticked" means the box is now `[x]` in its own change; "mapped" means it stays open and the named task of this change closes it; "superseded" means the reason is on the box's line and it stays unticked. Where the evidence is code only (no test), the table says so.

| Change | Box | Outcome | Evidence or target |
|---|---|---|---|
| add-ui-shell-mock-api | 1.1 | Mapped | `repository.yaml`, root `README.md` and `.gitignore` exist; `.editorconfig` is 3.2; adding the repository to a real HA is 1.1 and the linter is 2.4 |
| add-ui-shell-mock-api | 1.2 | Superseded | `build.yaml` is deprecated and deliberately absent (`ARG BUILD_FROM` in the Dockerfile); `config.yaml`, `DOCS.md`, `CHANGELOG.md` and `translations/{en,nl}.yaml` exist; the linter run is 2.4 |
| add-ui-shell-mock-api | 1.3 | Mapped | `icon.png` is 128x128 and `logo.png` 250x100; that the store shows them is checked in 1.1 |
| add-ui-shell-mock-api | 1.4 | Mapped | The multi-stage `Dockerfile` exists and 0.3.2 and 0.3.3 were built and run on HA OS (CHANGELOG); the repeatable build and the answer on port 8099 are 2.5 |
| add-ui-shell-mock-api | 1.5 | Mapped | There was no workflow; 2.1 and 2.2 add the backend and frontend jobs |
| add-ui-shell-mock-api | 2.2 | Ticked | `frontend/src/api/openapi.json` contains `Item`, `Target`, `TargetIn`, `RunSummary`, `RunDetail`, `Step`, `StepResult`, `LogLine`, `Plan`, `Settings` and `Status` (a run is `RunSummary` and `RunDetail`) |
| add-ui-shell-mock-api | 2.4 | Superseded | The routers and their tests exist, but a bad cron is not a 422: `POST items/check` returns `cron_invalid` as an error (`test_api.py::test_item_crud_and_check`) and the scheduler skips the item (`scheduler.py`); 422 is tested for a relative source, settings, a bad query value and hooks. Open question for the product owner: should saving an invalid cron be refused with 422? |
| add-ui-shell-mock-api | 2.7 | Mapped | The snapshot is committed (`openapi.json`) but no test fails when it is stale; 2.3 adds the check in CI |
| add-ui-shell-mock-api | 3.2 | Mapped | Tokens for light and dark are CSS variables mapped to shadcn in `index.css` and the fonts are imported from `@fontsource` (bundled); no test renders both palettes or watches requests: no outside request is 1.1, both themes are 6.1 |
| add-ui-shell-mock-api | 3.5 | Ticked | `api/schema.ts` is generated from `openapi.json` (`npm run api:types`); `api/client.ts` calls relative `api/v1/...` through TanStack Query; every page test runs against a mocked `fetch` (`test/render.tsx` `mockApi`) |
| add-ui-shell-mock-api | 3.6 | Ticked | `AppHeader.test.tsx` (tabs mark the section and navigate); `HashRouter` in `App.tsx`; the wordmark is hidden below 600 px by `hidden ... min-[600px]:flex` in `AppHeader.tsx` (code only, no test) |
| add-ui-shell-mock-api | 3.7 | Ticked | `StatusPill`, `RunStrip` and `HoldConfirm` are components; the step list and the log are sections of `PlanPreview.tsx` and `RunDetail.tsx`, not separate components; a short click on hold-to-confirm does nothing in `Dashboard.test.tsx`, `ItemEditor.test.tsx` and `PlanPreview.test.tsx` |
| add-ui-shell-mock-api | 5.1 | Ticked | `ItemEditor.test.tsx`: load, save, cron, browse, delete hold, new item, Immich mode, and the 422 field error |
| add-ui-shell-mock-api | 5.2 | Ticked | `ItemEditor.test.tsx` "shows each overlap finding and says when the run is blocked", and the checks list and "Folders that will sync" in "loads an existing item" |
| add-ui-shell-mock-api | 5.3 | Ticked | Tests for create (`POST items`), save (`PUT`), delete by hold; Cancel is a link to `/` (code only); every write invalidates all queries (`useInvalidating` in `client.ts`), which is how the dashboard reflects a save (code only) |
| add-ui-shell-mock-api | 5.4 | Ticked | `PlanPreview.test.tsx`: steps, flag glossary, result rules, Dry run, hold for Run now, and the phone default (only the copy step open); the skipped-step style (`s.skipped` in `PlanPreview.tsx`) is code only |
| add-ui-shell-mock-api | 6.2 | Ticked | `RunDetail.test.tsx`: result, steps, command, log, "log search filters lines and the level filters count them", a seeded failure, running run, unknown run |
| add-ui-shell-mock-api | 7.1 | Ticked | `Targets.test.tsx`: list with status and used-by, editing a used exFAT drive with its preset and no delete, Test target, a new SMB target saved with its password, Cancel |
| add-ui-shell-mock-api | 7.2 | Mapped | `Settings.test.tsx` covers the saved values and "cancel resets the form"; no test shows that the language switch applies (the PUT body only carries `language`): 6.6 adds it |
| add-ui-shell-mock-api | 8.1 | Superseded | 1280 px is not a width of this project (`docs/DECISIONS.md`: 1024, 820 and 390); the browser runs are 6.1 |
| add-ui-shell-mock-api | 8.2 | Mapped | Real install: 1.1 |
| add-real-backups | 2.3 | Mapped | `config.yaml` has `map`, `privileged`, `full_access` and `homeassistant_api`, and the Dockerfile installs rsync, util-linux, cifs-utils and nfs-utils; only the linter run is missing: 2.4 |

Totals: 10 ticked, 9 mapped, 3 superseded.
