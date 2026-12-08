# Verification log

One row per check: when it ran, what it was, where, and what came out. A row without a result is not allowed (`release-0-6` task 1.10); a check that was not done says so and why. Real-device checks (`release-0-6` group 1) add their rows here too, with the Home Assistant version and the hardware in the environment column.

Local environment below: Windows 11, Git Bash, Python 3.14.5 venv (CI uses 3.12), Node 24.15 (CI uses 22), ruff 0.17.6, no Docker, no network downloads, no GitHub Actions.

| Date | Check | Environment | Result |
|---|---|---|---|
| 2026-12-08 | `ruff check` in `homebackup/backend` | local | Passed |
| 2026-12-08 | `pytest` in `homebackup/backend` | local, with the other 0.6.0 work in the same checkout | 197 passed, 4 skipped |
| 2026-12-08 | `npm run lint` in `homebackup/frontend` | local | Exit 0, 7 warnings (`only-export-components`, `refs`, one `jsx-a11y/no-autofocus`), no errors |
| 2026-12-08 | `npm test` in `homebackup/frontend` | local | 50 of 50 passed before the live-region tests of task 6.5 were added to the checkout; the last run, with those tests present and their code unfinished, had 2 failing (`RunDetail.test.tsx`, `Settings.test.tsx`) |
| 2026-12-08 | `npm run build` in `homebackup/frontend` | local | Built; the usual chunk size warning (one 1.0 MB chunk) |
| 2026-12-08 | `openspec validate --all --strict` | local | 12 of 12 valid |
| 2026-12-08 | `.github/workflows/ci.yml` syntax; `bash -n` on the image job's script | local, PyYAML | Parses; the shell script has valid syntax |
| 2026-12-08 | `.github/scripts/gen_api.py <path>` against the committed `openapi.json` | local | Output byte-identical to `homebackup/frontend/src/api/openapi.json` (`info.version` is copied from the committed file by design) |
| 2026-12-08 | `gen_api.py <path>` after another task added `role` to `Step` in `models.py` (task 3.11) without regenerating | local | Output differs from the committed `openapi.json` (the new `role` property): the stale-files check would fail until `openapi.json` and `schema.ts` are regenerated, which is the scenario task 2.3 asks to verify |
| 2026-12-08 | The image job's probe (`/api/v1/status` and `/` from 127.0.0.1) | local `uvicorn` in demo mode on the built UI, not a container | Both answered 200 |
| 2026-12-08 | `npm run api:types` (the `schema.ts` half of the stale-files check, task 2.3) | local | **Not done:** it runs `npx -y -p typescript@5.9 -p openapi-typescript@7`, which are not in the npm cache and nothing may be downloaded here. The first CI run is the check |
| 2026-12-08 | Add-on linter: both candidate actions run locally on `homebackup/` (design D3, task 2.4) | local | **Not done:** GitHub Actions cannot run here and no Docker image may be pulled. `frenck/action-app-linter@v2.21.3` is pinned: design D3 named `@v3.0.0` from the action's README, but GitHub has no such tag (checked with the GitHub API on 2026-12-08; the newest tag is v2.21.3, the same as `frenck/action-addon-linter`). `frenck/action-addon-linter` was not tried. Warnings from the first CI run go in this table |
| 2026-12-08 | `docker build homebackup` and the container answering on port 8099 (task 2.5) | local | **Not done:** needs to pull the base image. The first CI run is the check |
| 2026-12-08 | First GitHub Actions run of `ci.yml` (tasks 2.1 to 2.5) | GitHub | **Not done:** nothing is pushed yet |

## Notes

- The API only answers Home Assistant's Ingress proxy (172.30.32.2) and localhost (`ingress_only` in `main.py`), so a request from the runner to a published port would get 403. The image job asks from inside the container (`docker exec`, 127.0.0.1) and starts it with `HOMEBACKUP_DEMO=1` so it needs no `/data`, `/config` or mounts. It proves the image builds, the dependencies import, the UI is in the image and uvicorn serves it; it does not prove mounting or Supervisor behaviour.
- `gen_api.py` keeps the committed `info.version`, so a release does not make the stale-files check fail. When the version has one source (task 3.3) the copy can go.
