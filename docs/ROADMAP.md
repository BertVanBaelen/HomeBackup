# HomeBackup roadmap

HomeBackup is a Home Assistant add-on that copies HA data, Immich and media to USB drives and network shares with rsync, and to cloud storage with rclone. It is opened from the HA sidebar via Ingress. Each phase ends in an installable add-on version and is planned as one or more OpenSpec changes (`openspec/changes/`).

| Phase | Version | Theme | OpenSpec change(s) |
|------:|---------|-------|--------------------|
| 0 | — | Project setup and tooling | (no change: repo setup) |
| 1 | 0.1.0 | UI on a fixture API ✅ | `add-ui-shell-mock-api` |
| 2 | 0.2.0 | Real config and targets ✅ | `add-real-backups` |
| 3 | 0.3.0 | Backup engine: plan and run ✅ | `add-real-backups` |
| 4 | 0.4.0 | Schedules, conflicts, hooks ✅ | `add-scheduler`, `add-hooks` |
| 5 | 0.5.0 | Immich preset, user types, overlap ✅ | `add-immich-type`, `add-user-types`, `add-overlap-check` |
| 6 | 0.6.0 | Real-device checks, hardening, HA integration and polish ✅ | `release-0-6` |
| 7 | 0.7.0 | Archive output (tar.zst): space saving (built, real-device check open) | `add-archive-output` |
| 8 | 0.8.0 | Restore: copy all items back (built, real-device check open) | `add-restore` |
| 9 | 0.9.0 | Cloud targets: Cloudflare R2, Hetzner Storage Box (built, real-device check open) | `add-cloud-targets` |
| 10 | 1.0.0 | Final check and release | `release-1-0` |

Product-owner decision, 2026-12-07: each of the three new features is its own 0.x version, and 1.0.0 is one last check after all of them. The order of 0.7 to 0.9 is my call (archives are the smallest step and restore must handle them, cloud is the most security-sensitive and benefits from the rules the others set); the analyses explain it.

## Phase 0: Project setup ✅
- Empty GitHub repo cloned, OpenSpec initialised, graphify, superpowers and ponytail installed.
- UI design canvas reviewed. The first change is proposed and validated.

## Phase 1: UI on a fixture API (0.1.0) ✅
Goal: every screen of the design running inside HA, on realistic in-memory data.
- Add-on scaffold (config, Dockerfile, icon/logo), FastAPI backend with versioned API and fixtures, React app shell (header, sections, theme and language from HA).
- Screens: Dashboard, Item editor, Plan preview, Run details, History, Targets, Settings.
- Hold-to-confirm for destructive and consequential actions.
- Exit: installs on a test HA, all pages pass the screenshot review at 3 widths × 2 themes.

Milestone 1a, **base version**: scaffold, API, app shell, Dashboard and History. Milestone 1b: the remaining screens.

## Phase 2: Real config and targets (0.2.0) ✅
Goal: what the user edits is stored and real drives and shares are seen.
- `ConfigStore`: items, targets and settings in `/addon_config/homebackup.yaml` (hand-editable, validated, atomic writes, schema version).
- Secrets (share passwords) kept out of the YAML file, in the add-on's private `/data`.
- Target detection: list block devices (UUID, label, filesystem) via `blkid`/Supervisor hardware info. Mount/unmount helpers with a shared mount per target.
- Test target for real: find → mount rw → write probe → free space → unmount.
- Add-on privileges: `SYS_ADMIN` and device access for mounting (decided), documented in DOCS.md with the reason.

## Phase 3: Backup engine (0.3.0) ✅
Goal: a Generic rsync item runs for real, by hand.
- Plan builder: core steps (find, mount, free-space check, … unmount) around type steps. Every command is an argv list from the allow-list (mount, umount, blkid, df, rsync, find).
- Runner: one process at a time per target, live progress from `rsync --info=progress2`, exit code → Success/Warning/Failed, unmount always runs, cancel = SIGTERM then SIGKILL.
- Dry run (`rsync --dry-run`), run log files under `/data/logs`, run history in SQLite under `/data`.
- The dashboard, run details and history use real data. The sample data lives on as demo mode (`HOMEBACKUP_DEMO=1`) for development, screenshots and tests.
- Phases 2 and 3 were built together in one change (`add-real-backups`), and the remaining screens (milestone 1b) landed with them.

## Phase 4: Schedules, conflicts, hooks (0.4.0) ✅
Goal: unattended operation.
- Cron scheduler in the HA time zone. Missed runs are caught up once, on start-up or when the target appears.
- One run at a time: a FIFO queue shown on the Dashboard. A duplicate request for an item already queued or running is refused.
- Overdue detection → the "Needs attention" card.
- Hooks: call HA scripts (`script.*`) through the HA API, with the run data as variables. Defaults come from Settings and items can override them. No shell scripts.

## Phase 5: Immich preset (0.5.0) ✅
Goal: the Immich type as designed.
- Type folder `types/immich/` (`type.json` + `plan.py`) loaded through the same type interface as Generic rsync.
- User types: folders dropped into `/addon_configs/<slug>/types/` load next to the built-in ones. A Refresh button reloads them, and errors are shown per type. `TYPES_AUTHORING.md` tells an AI or a person how to write `type.json` and `plan.py` (contract, allowed programs, examples).
- Recent mode (window in months/days, per-user library folders with `-R`), Full mode, ordering (DB dumps first), thumbnails and encoded video optional.
- Overlap check between items that share a destination.

## Phase 6: Real-device checks, hardening, HA integration and polish (0.6.0) ✅
Planned as one OpenSpec change, `release-0-6` (see its `tasks.md`).
- First, verify phases 3 to 5 on a real Home Assistant. Every earlier change still lists "check on a real HA instance" as an open follow-up; results go in `docs/VERIFICATION.md`. Includes trying a Hetzner Storage Box as an SMB share target with `seal`.
- HA entities per item (last result, last good run, next run) for automations and dashboards. REST states or MQTT is decided by a spike.
- Log level setting that actually does something. Retention pruning and the config "Check again" button already exist (0.3.0); only a verification test and a DOCS line remain.
- Accessibility audit (WCAG 2.2 AA) with an automated check in CI, Dutch translation review, empty states and a first-run guide.
- CI, bookkeeping (README, stale task boxes, archiving the finished changes), and the upgrade path: a config version guard (a newer file is refused, not damaged) and a history database schema stamp. Migrations are written when the first one is needed.
- Small hardening found while analysing the next features (Test target mount point, source real paths, credential file modes, retention keeping the last good run), and the shared prerequisite for 0.7 and 0.9: explicit step roles in plans and the runner, with no behaviour change.

## Phase 7: Archive output (0.7.0): built, real-device check open
Goal: a built-in rsync item can store its data as a compressed archive, for space saving. Analysis: [archives](superpowers/specs/2026-12-07-archive-analysis.md).
- An option on any item: store its data as one compressed archive (tar.zst first, zip only if wanted), latest only; written as `.partial`, verified, renamed over the previous archive. Dated versions (keep N) are a later option.
- Honest about what it saves: compressible data only (HA config, documents), not media, Immich or HA's own tars.
- Decided (2026-12-07): latest only, available on any item. Built as `add-archive-output`: tar.zst only, for the built-in rsync items (not Immich or user types, not with delete), verified by a full read-back before it replaces the previous archive. The format (DA2), the narrowed eligibility (DA9) and not adopting a dedup tool (DA8) are taken at the design defaults; the product owner has not formally confirmed them.
- CI passed on 0.7.0 (pull request 4, 2026-12-15: backend, frontend, accessibility matrix, generated API files, add-on linter, amd64 image build with the GNU tar and zstd check).
- Still open for 0.7.0: the real-device check (USB exFAT and ext4, SMB share; `add-archive-output` task 7.3), a run on aarch64 and on the real HA base image (CI builds amd64 only), the compression ratio of a real HA config folder, the shares' pre-write filesystem check (task 5.5), and the owner's decisions DA2, DA9, DA8 (task 8.1). See `docs/VERIFICATION.md`.

## Phase 8: Restore (0.8.0): built, real-device check open
Goal: one Restore button, on a target or a History row, that copies all items back to where they came from (the latest backup). Analysis: [restore](superpowers/specs/2026-12-07-restore-analysis.md).
- The backup holds the latest state only, so a History row is restorable only if it is the newest successful run of its item; the button says so.
- In place, for every item: dry-run summary, hold-to-confirm, undo folder, nothing deleted; needs read-write maps (DR5). The HA config folder and Immich are listed but start unticked (DR6). Browsing and per-path restore come later.
- The written disaster-recovery guide (L0) is part of this version and may land earlier.
- Built as `add-restore`, with the design defaults for DR5 (read-write maps), DR7 (the undo folder is kept until removed) and DR8 (items of user types are restored by hand); the product owner has not formally confirmed them.
- Added while building: scheduled backups are paused after a confirmed restore that did not end in success, so an incomplete folder does not overwrite the good copy.
- Still open for 0.8.0: everything on a real Home Assistant (`add-restore` 1.1 to 1.4 and 7.4: the undo folder across filesystems, `backup_exclude`, the `rw` maps on update, restoring under a running Core, the read-only mounts on real drives and shares), a CI run on this branch and the accessibility matrix over the changed pages. See `docs/VERIFICATION.md`.

## Phase 9: Cloud targets (0.9.0): built, real-device check open
Goal: Cloudflare R2 and a Hetzner Storage Box as backup targets, through one transport (rclone: S3 for R2, SFTP for the Storage Box). Analysis: [cloud targets](superpowers/specs/2026-12-07-r2-target-analysis.md).
- Presets for R2 and a Hetzner Storage Box over SFTP (the owner's Hetzner product); the Storage Box over SMB with `seal` is checked in 0.6.0 and needs no new code. Generic items first; Immich on a cloud target later.
- Warnings when sensitive data is about to leave (hold-to-confirm per item, target and source; scheduled runs fail safe).
- Restore from the cloud is part of this version, and the privacy rule is reworded with it.
- Built as `add-cloud-targets`: Generic items, copy only, a time budget per target (default 6 hours). Items that existed before 0.9.0 keep running and ask to be confirmed. The rulings are design D13; the product owner has not confirmed them (task 13.1).
- Still open for 0.9.0: a real R2 bucket and Storage Box (tasks 1.1, 1.4, 12.1, the owner's), the image on aarch64 (1.2, 2.2), everything on a real Home Assistant, a CI run on this branch and the accessibility matrix over the changed pages (10.2). See `docs/VERIFICATION.md`.

## Phase 10: Final check and release (1.0.0)
Nothing new is built. One last pass over everything, as the OpenSpec change `release-1-0`:
- Real-device verification of 0.7 to 0.9 on amd64 and aarch64, the accessibility matrix and Dutch review over the new pages, and a security review that includes tar, rclone and restore.
- Multi-arch images (amd64, aarch64) built in CI and published to GHCR, with versioned add-on releases. The tag comes from `config.yaml`, never overwritten.
- DOCS.md, troubleshooting, a store README and screenshots for the add-on store page.

Decisions behind these phases: [DECISIONS.md](DECISIONS.md).

## Cross-cutting rules (every phase)
- Specs first (OpenSpec), tests with every task group (superpowers TDD), and the smallest change that fully works (ponytail).
- No telemetry; outside connections only to storage endpoints you configure (fonts bundled). HomeBackup only writes to a source during a restore that you confirm.
