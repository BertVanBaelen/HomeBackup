# Verification log

One row per check: when it ran, what it was, where, and what came out. A row without a result is not allowed (`release-0-6` task 1.10); a check that was not done says so and why. Real-device checks (`release-0-6` group 1) add their rows here too, with the Home Assistant version and the hardware in the environment column.

Local environment below: Windows 11, Git Bash, Python 3.14.5 venv (CI uses 3.12), Node 24.15 (CI uses 22), ruff 0.17.6, no Docker, no network downloads, no GitHub Actions.

| Date | Check | Environment | Result |
|---|---|---|---|
| 2026-12-08 | `ruff check` in `homebackup/backend` | local | Passed |
| 2026-12-08 | `pytest` in `homebackup/backend` | local, Windows, Python 3.14 | 236 passed, 4 skipped (the POSIX file-mode and symlink tests skip on Windows; Linux CI is the check for them) |
| 2026-12-08 | `npm run lint` in `homebackup/frontend` | local | Exit 0, 6 warnings (`only-export-components`, `refs`), no errors |
| 2026-12-08 | `npm test` in `homebackup/frontend` | local | 81 of 81 passed (16 files); `tsc -b` clean |
| 2026-12-08 | `npm run build` in `homebackup/frontend` | local | Built; the usual chunk size warning (one 1.0 MB chunk) |
| 2026-12-08 | `npm run a11y` (task 6.2): every page, 3 widths, 2 themes, plus the empty states and focus checks | local, Edge, demo mode | 75 of 75 passed |
| 2026-12-08 | A deliberately broken label (a `<button>` without a name added to the Dashboard, then removed) through `npm run a11y` (task 6.9, local half) | local, Edge | The Dashboard run failed with `button-name (critical): Buttons must have discernible text`. The same check in the CI job is not run yet |
| 2026-12-08 | Backend and frontend tests of the HA entities, retention, the 50-dry-run window, the config message in Settings and the Dashboard alert, and the version copies agreeing (tasks 3.3, 4.2 to 4.7, 8.1) | local | All pass; the window test was seen failing against the code before the fix |
| 2026-12-08 | Entity publication against a real Home Assistant (spike 4.1) | real HA | **Not done:** needs a Home Assistant. `docs/DECISIONS.md` marks the REST states decision provisional until it is |
| 2026-12-08 | `openspec validate --all --strict` | local | 12 of 12 valid |
| 2026-12-08 | `.github/workflows/ci.yml` syntax; `bash -n` on the image job's script | local, PyYAML | Parses; the shell script has valid syntax |
| 2026-12-08 | `.github/scripts/gen_api.py <path>` against the committed `openapi.json` | local | Output byte-identical to `homebackup/frontend/src/api/openapi.json` (`info.version` is copied from the committed file by design) |
| 2026-12-08 | `gen_api.py <path>` after `Step.role` (task 3.11) and `ConfigStatus.message` (task 8.1) were added | local | The output differed from the committed `openapi.json` (those two properties), so the stale-files check would have failed; `openapi.json` was replaced with the generated file and now `cmp` reports it identical |
| 2026-12-08 | The image job's probe (`/api/v1/status` and `/` from 127.0.0.1) | local `uvicorn` in demo mode on the built UI, not a container | Both answered 200 |
| 2026-12-08 | `npm run api:types` (the `schema.ts` half of the stale-files check, task 2.3) | local, then GitHub | **Not run locally:** it downloads `openapi-typescript`, which nothing may do here. `schema.ts` was edited by hand; the first CI run showed a two-line difference from the generator (parentheses, fixed); the second CI run is the check |
| 2026-12-08 | Add-on linter `frenck/action-app-linter@v2.21.3` (design D3, task 2.4) | GitHub Actions, first run on pull request 2 | **Failed** on `config.yaml`: `boot`, `ingress_port`, `panel_admin` and `startup` hold default values and must be removed (fixed: removed); one warning kept on purpose: `full_access` (mounting arbitrary USB drives needs it, see `DOCS.md`). Second run: pending |
| 2026-12-08 | `docker build homebackup` and the container answering on port 8099 (task 2.5) | GitHub Actions, first run on pull request 2 | Passed |
| 2026-12-08 | First GitHub Actions run of `ci.yml` (tasks 2.1 to 2.5, 6.9) | GitHub, pull request 2 | Backend (Python 3.12, so the POSIX-only tests ran), frontend, accessibility matrix in Chrome, and image build **passed**. `api-types` **failed**: the hand-edited `schema.ts` lacked the parentheses the generator puts around an inline enum in a union (`role?: ("mount" | "umount") | null`); fixed. The linter failed as above. A deliberately broken label failing the CI job is still not shown (only locally) |

## Notes

- The API only answers Home Assistant's Ingress proxy (172.30.32.2) and localhost (`ingress_only` in `main.py`), so a request from the runner to a published port would get 403. The image job asks from inside the container (`docker exec`, 127.0.0.1) and starts it with `HOMEBACKUP_DEMO=1` so it needs no `/data`, `/config` or mounts. It proves the image builds, the dependencies import, the UI is in the image and uvicorn serves it; it does not prove mounting or Supervisor behaviour.
- `gen_api.py` keeps the committed `info.version`, so a release does not make the stale-files check fail. When the version has one source (task 3.3) the copy can go.
- Found in the independent review of the 0.6.0 branch and left open on purpose (each is small and none loses data): (1) a Test target and a scheduled run of the same target that start within the same moment can both mount it; the runner does not know a probe is in progress. (2) An older HomeBackup that opens a history database stamped by a newer one still writes to it (it only prunes and marks interrupted runs; the config guard keeps it from running). (3) Sensors of an item deleted just before the add-on restarts stay in Home Assistant until Home Assistant restarts, because the list of published entities is in memory. (4) `DELETE /core/api/states/<id>` is routed by the Supervisor's current source (read on 2026-12-08), but only spike 4.1 shows it works on a real Home Assistant. (5) The `api-types` job runs `openapi-typescript@7` unpinned: pin the exact version after its first CI run.
