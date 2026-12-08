# Proposal

## Why

Roadmap phase 9 (0.9.0). The product owner asked for Cloudflare R2 as a backup target and for a Hetzner storage account, and answered on 2026-12-07 that the Hetzner product is a **Storage Box**, and that the user wants **warnings when sensitive data is about to leave**. The analysis is `docs/superpowers/specs/2026-12-07-r2-target-analysis.md`. Its main findings: this is a second transport, not a new target flavour (the engine assumes a mounted filesystem and rsync, and the runner assumes the last step is the unmount); rclone is the first program that talks to the Internet, so it needs a default-deny policy and a minimal environment; and the product rule "nothing leaves the HA host" must be reworded, not ignored.

## What Changes

- A new target kind **`cloud`** with a provider: **Cloudflare R2** (rclone `s3`, account id, bucket, access key) and a **Hetzner Storage Box over SFTP** (rclone `sftp`, host `uXXXXX.your-storagebox.de`, user, password, pinned host key, base folder). No free-text endpoints.
- **rclone** in the image and a **rclone policy**: default-deny options, a strict operand parser, a fixed remote name chosen by the core, bounded numeric options, never `-L`, a config file the core writes (0600, exclusive) and passes only as `--config=`, and an **allow-listed environment** (no `SUPERVISOR_TOKEN`, no `RCLONE_*`).
- **Copy-only** items on cloud targets (`rclone copy`; `delete` refused), for the built-in `rsync` type. Immich on a cloud target and archive items on a cloud target are not in this change.
- **Test target**, status and scheduling for cloud targets: list, write and delete a probe object; no network probe in the status check.
- A time budget per cloud target (`--max-duration`, soft cut-off) so a first upload cannot block the queue for days; exit 10 is a Warning and the next run continues.
- **Overlap** judged by (endpoint or host, bucket or base folder), then prefix.
- **Warnings when data leaves**: classification of every target as local, LAN or Internet; flagged sources (`/homeassistant` strongest); one hold-to-confirm acknowledgement per (item, target, source), stored with its date; the run log says data leaves the network. Nothing is blocked.
- **Restore from a cloud target** (the restore feature of `add-restore` working through rclone).
- **Rules reworded**: "no telemetry; outside connections only to storage endpoints you configure" in DOCS Privacy, `openspec/config.yaml` and the ROADMAP rules; `Config.version` bumped so an older add-on reports why it will not load the file.

Not in this change: Hetzner Object Storage and other S3 providers (one more preset later), free-text endpoints, mirror-delete, versions and `--backup-dir`, client-side encryption (`rclone crypt`), Immich and user types on cloud targets, archive items on cloud targets, `rclone mount`, rsync over SSH (considered, see design D2), Storage Box snapshots.

## Capabilities

### New Capabilities
- `cloud-targets`: the cloud target kind, the rclone transport, its policy and its secrets, runs, Test target, overlap and restore from the cloud.
- `data-leaving-warnings`: classifying where data goes and what is sensitive, and acknowledging it.

### Modified Capabilities
- None. `openspec/specs/` is empty until `release-0-6` archives the earlier changes; this delta adds new capabilities and refers to `restore` from `add-restore`.

## Impact

- New: rclone policy and operand parser, a cloud plan builder, an rclone config writer, a runner branch for rclone JSON stats, a Cloud segment in the Targets editor, the warnings UI and acknowledgement storage.
- Changed: `models.py` (`Target` fields, `Config.version`, acknowledgements), `plans.py`, `policy.py`, `runner.py` (rclone branch, step roles from `release-0-6`), `system.py` (an `env` parameter; stdin for `rclone obscure`), `store.py` (Test target, status), `scheduler.py` (unacknowledged combinations), `overlap.py`, `Dockerfile` (`rclone`, `ca-certificates`), frontend Targets, Item editor and Plan preview, i18n, DOCS.md (Privacy, Cloud targets, Storage Box), `openspec/config.yaml`, ROADMAP.md, CHANGELOG.md.
- Dependencies: Alpine `rclone` (about 115 MiB installed per architecture) and `ca-certificates`; no Python dependency.
- Behaviour users see: a Cloud target type, warnings and acknowledgements when data would leave the network, a heavier image.
- Depends on `release-0-6` (step roles 3.11, secure credential files and `/data/tmp` sweep 3.9, source real paths 3.8, config versioning, the Storage Box SMB check 1.9), on `add-restore` for restore, and on `add-archive-output` only for the rule that archive items are refused on cloud targets.
