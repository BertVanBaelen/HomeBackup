# Tasks

This change is the 0.9.0 release (roadmap phase 9). It needs `release-0-6` merged (step roles 3.11, credential files 3.9, source real paths 3.8, config versioning), `add-restore` (0.8.0) for restore from the cloud, and `add-archive-output` only for the rule that archive items are refused. Group 1 gates the rest.

## 1. Spikes against real services

- [ ] 1.1 Cloudflare R2: run the exact rclone argv (copy, lsf, touch, deletefile) against a real bucket with a bucket-scoped token; record whether `acl` is needed, HEAD and listing behaviour, the error text for a bad key, a missing bucket and clock skew, and capture real `--use-json-log` output as a test fixture; confirm the exit-code mapping in D7, including `--cutoff-mode=soft` (Open: the product owner's, with `spike_real_services.py`)
- [ ] 1.2 rclone runtime in the add-on image on amd64 and aarch64: installed size and build time, `ca-certificates` present, what SIGTERM does mid-upload and which multipart leftovers remain, whether rclone can run as a non-root user with read access to the sources, and whether `--backup-dir` works for a local destination on another filesystem (Open: aarch64 and the build time were not measured. amd64 package and SIGTERM against a stand-in are in spikes.md)
- [x] 1.3 Record whether `rclone copy --exclude` reproduces the rsync excludes of a typical Generic item (Immich is not in scope here) (Nothing to reproduce: Generic items have no exclude setting (spikes.md))
- [ ] 1.4 Hetzner Storage Box over SFTP on the owner's box: pinned host key with rclone's known-hosts file, `rclone obscure -` reading stdin, speed with many small files against the SMB result of `release-0-6` 1.9, comparison by size and modification time without hashes, a sub-account limited to one folder, long and non-ASCII names; decide SFTP, SMB or rsync over SSH (Open: the product owner's, with `spike_real_services.py`)
- [x] 1.5 Plant object names containing `..`, an absolute path and an odd Unicode name in a test bucket and restore with `rclone copy` to a local folder; record where anything lands (Against a fake S3 server, not a real bucket (spikes.md))

## 2. Exec and config groundwork

- [x] 2.1 Give `Exec` an `env` parameter (an allow-list) and a stdin and capture option; verify the existing suites are unchanged and a test shows a child with the allow-listed environment sees neither `SUPERVISOR_TOKEN` nor `RCLONE_*` (Built without an `env` parameter: `real_exec` gives every rclone child a fixed environment (D13.4))
- [ ] 2.2 Add `rclone` and `ca-certificates` to the Dockerfile; verify the image builds on both architectures (Open: the Dockerfile has both packages, but the image was not built (only CI does that, not run on this branch) and CI builds no aarch64 image)

## 3. Model and configuration

- [x] 3.1 Add the cloud kind and provider to `Target` with the fields and derived, validated endpoints of design D3; make `rsync_flags` and `min_free_bytes` optional for cloud only; verify old files load and the table of valid and invalid hosts, account ids and bucket names
- [x] 3.2 Bump `Config.version` and update the schema snapshot (`release-0-6` 8.2); verify the downgrade scenario with the newer-file guard
- [x] 3.3 Item validation: cloud targets refuse `delete`, `compress` and types other than the built-in `rsync`, each with a readable message code; verify a test per refusal
- [x] 3.4 Redaction: the secret never appears in any API response, log or preview; verify with a test that greps every response

## 4. Secrets and generated config

- [x] 4.1 Credentials file for cloud targets created with `O_CREAT|O_EXCL`, mode 0600; for the Storage Box store the obscured password obtained from `rclone obscure -` through stdin (or the key-paste fallback from spike 1.4); verify the mode from creation and that a second create fails (Built differently for the credentials file: a new one is created 0600 with `O_EXCL` under a temporary name and renamed over the old one, so a second save replaces it atomically instead of failing; the run's `rclone.conf` does fail on a second create)
- [x] 4.2 At run time write `rclone.conf` into the run's temp folder (exclusive, 0600, removed in `finally`, swept at start-up) and substitute `{rclone_config}` only as the value of `--config=`, once; verify a test with a crash that leaves nothing after the sweep

## 5. rclone policy

- [x] 5.1 Add `rclone_error` and the operand parser of design D5 (fixed remote name, validated segments, bounded numeric options, never `-L`, no connection strings, no local destinations); extend the type-program rule so a type may run `rclone` only on a cloud target (Built stricter (D12, D13): only the exact tokens the core emits, and a type can never run rclone)
- [x] 5.2 Test table of accepted and refused argv, including every option that runs a program, starts a server or writes elsewhere, `-L`, `--config` with a path other than the placeholder, `:s3:bucket`, `..` segments, an oversized `--transfers`, and an rclone argv on a drive target (For the policy as built (D12))

## 6. Plans and runner

- [x] 6.1 Cloud plan builder: no `blkid`, `mount`, `df` or `umount`; the copy step of the Generic type with `--max-duration` and `--cutoff-mode=soft`; steps carry roles so the runner ends the plan by role (`release-0-6` 3.11); verify a plan test that the copy step runs and a runner test that a plan without an unmount cannot end as success without having run its copy
- [x] 6.2 Runner rclone branch: JSON stats for progress and totals, other lines kept as text, raw stats lines hidden; exit mapping of design D7; verify with the fixture from spike 1.1 and a recording fake for each exit code (With output of the local stand-ins: there is no real R2 fixture until 1.1. Exit mapping: D13.3)
- [x] 6.3 Time budget field on a cloud target (default six hours), applied as `--max-duration`; verify exit 10 gives Warning and the next run continues

## 7. Test target, status, overlap

- [x] 7.1 Test target for cloud targets: `lsf`, `touch` on `.homebackup-probe`, `deletefile`; readable messages for bad key, missing bucket or folder, host key mismatch, signature or clock error, unreachable host; no free-space figure; verify each message with a fake
- [x] 7.2 `target_status` returns OK for cloud targets with no connection; verify no socket is opened on page load
- [x] 7.3 `overlap.footprint` reads rclone steps, compares by (endpoint or host, bucket or base folder) then prefix, case-sensitive; verify two targets on one bucket overlap

## 8. Warnings

- [x] 8.1 Classification module (local, LAN, Internet; flagged sources) as pure functions with a test table covering private addresses, `.local`, single-label names, `your-storagebox.de`, and `seal` present or absent
- [x] 8.2 Acknowledgements stored in the config keyed by (item, target, source) with a date; endpoints to read and set; verify changing the source or target asks again
- [x] 8.3 Scheduler: do not start a scheduled run of a new, unacknowledged flagged item and show why; items existing before this version keep running with the warning as needing attention; verify both
- [x] 8.4 Run log first lines state what leaves the network and where; Plan preview shows the banner and acknowledgement state; Item editor shows the warning with the remedies and a hold-to-confirm; English and Dutch strings

## 9. Restore from the cloud

- [x] 9.1 Extend `restore_error` with the rclone variant and wire the cloud restore plan into the restore flow of `add-restore`: dry run with `--dry-run --use-json-log`, copy to the item's source with `--backup-dir` to the undo folder, nothing deleted; verify the destination confinement tests for rclone and the hostile-name result of spike 1.5 (Built as D12: fetch into a staging folder, then the existing undo and copy steps; rclone never writes into a source)

## 10. UI and text

- [x] 10.1 Targets editor: a Cloud segment with an R2 preset and a Storage Box (SFTP) preset, labels per provider, the budget, a plain-language note that the secret is write-only; Item editor hides mount-only parts and free space for cloud targets; Plan preview glossary gains the rclone flags; regenerate the API schema and types; English and Dutch strings (`schema.ts` was edited by hand: `npm run api:types` cannot run here)
- [ ] 10.2 Run the accessibility matrix over the changed pages (Open: `npm run a11y` cannot run here; CI has not run on this branch)

## 11. Docs and rules

- [x] 11.1 Reword the privacy rule in DOCS, `openspec/config.yaml` and the ROADMAP rules (design D11)
- [x] 11.2 DOCS: Cloud targets (what the warnings mean, token scope for R2, sub-accounts and snapshots for the Storage Box, SMB with `seal` as the no-code alternative, lifecycle rule for incomplete multipart uploads, the budget and resumed first uploads, secrets travel in HA backups)
- [x] 11.3 CHANGELOG 0.9.0, ROADMAP phase 9 ticked, version 0.9.0 in the single version source (Roadmap phase 9 reads "built, real-device check open", not ticked)

## 12. Real-device check

- [ ] 12.1 First upload to R2 and to the Storage Box, cancel one mid-upload, resume it, restore from it, confirm an incomplete upload is harmless, check no secret in any log; record the rows, image size and build time per architecture in `docs/VERIFICATION.md` (Open: the product owner's)

## 13. Questions to settle before applying

- [ ] 13.1 Product owner: what the cloud target must protect first (HA tars, config, Immich), the default budget and parallel lane (D7), fail-safe scope (D9) (Open: unanswered; built at the defaults (D13))
