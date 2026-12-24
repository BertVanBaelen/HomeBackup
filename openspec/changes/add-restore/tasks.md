# Tasks

This change is the 0.8.0 release (roadmap phase 8). It needs `release-0-6` merged (Test target fix 1.8, step roles 3.11, source real paths 3.8, secure files and the `/data/tmp` sweep 3.9) and `add-archive-output` (0.7.0) for archive items. Group 1 gates the rest.

## 1. Spikes on a real Home Assistant

- [ ] 1.1 Verify rsync `--backup --backup-dir=/config/restore-undo/<id>` replacing files in a folder on another filesystem (the mapped source), with and without `--delete`, and record what happens to directories, symlinks and permissions
  - Open: needs a real Home Assistant. Only the container part was checked (`docs/VERIFICATION.md`)
- [ ] 1.2 Verify that `backup_exclude` keeps `restore-undo/**` out of HA backups of this add-on, and that a 1 GB undo folder is visible and sized as expected through Samba; record disk use
  - Open: needs a real Home Assistant; `backup_exclude` is therefore not in `config.yaml`
- [ ] 1.3 Verify that `homeassistant_config`, `backup`, `media` and `share` can be mapped `rw` and that Supervisor applies it on update; record what a restore of a small file into each root does
  - Open: needs a real Home Assistant; the maps are `rw` but applying them was not tried
- [ ] 1.4 Record what restoring a few config files under a running HA Core does (a changed `configuration.yaml`; a `.storage` file); the result decides the wording of the unticked-item note, not the default
  - Open: needs a real Home Assistant; the guide says it is unchecked

## 2. Maps and wording

- [x] 2.1 Change the source maps to `rw` in `homebackup/config.yaml` (and `backup_exclude` if task 1.2 shows it works); verify the backup policy still refuses a source as a destination (`rsync_target_as_source`, `destination_outside_target`)
- [x] 2.2 Reword "sources are read-only" to "read-only except during an explicit restore" in DOCS, README, the Settings text and the OpenSpec project context; English and Dutch strings

## 3. Model, record kind and bookkeeping

- [x] 3.1 Add a record kind (default `backup`, new `restore`) to runs and the history database (built without a schema stamp bump: the kind lives in the run's JSON, design D1); filter every backup-bookkeeping query to backup kinds: `last_success`, "needs attention", the scheduler slot logic and `Conflict` path, per-item pruning, entity publishing
- [x] 3.2 Prove with one test per place that a restore changes none of: last success, needs-attention state, schedule slot, pruning, hooks, the source preflight, `min_free_bytes`, entity state; verify

## 4. Policy

- [x] 4.1 Add `restore_error` next to `rsync_error` and a restore tar-extract check: sources only below `<mount>/<target_path>/`, destinations only the item's real source root and the undo folder, option allow-list from design D7, never `--delete*`, `--remove-source-files`, `--inplace`, `-e`, `--mkpath`, no absolute or `..` names for extract
- [x] 4.2 Test table of accepted and refused argv, including a destination outside the item and the undo folder, a trailing-slash shape (`src/` to `dest/`), a link as the item folder, and every forbidden option

## 5. Plans and runner

- [x] 5.1 Give `_core_before` a read-only mode (drive `ro,noatime,nosymfollow,nodev,nosuid,noexec`, share `ro,nodev,nosuid,noexec`); verify with plan tests that a restore plan never mounts read-write and always ends with the unmount step
- [x] 5.2 Build the restore plan per item (mirror: rsync with `--backup --backup-dir`; archive: validated `tar -x` into `/data/tmp/restore-<id>/`, then the same rsync, then remove staging, also on failure); skip user-type items with a readable reason
- [x] 5.3 Resolve each item's folder on the target to a real path under the real item folder, list and read without following links, refuse a link as the item folder; verify with a planted `x -> /data` test
- [x] 5.4 Dry run: `rsync -rn --itemize-changes --stats` per mirror item (counts of create and replace, bytes), `tar -t` totals per archive item, free space (`shutil.disk_usage`) for the destination, the undo folder and staging; refuse items that do not fit with a margin of the larger of 1 GiB and 10 %; verify a parse failure shows "unknown" and blocks confirm (as built: design D9)
- [x] 5.5 Queue the restore as a job of the one worker; it waits while a backup uses or has queued the same target; per-item results with the rsync exit mapping; a failing item does not stop the others; the result names the undo folder and its size
- [x] 5.6 Verify runner tests with a recording fake: never mounts read-write, always unmounts, staging removed after a failure, nothing written outside the source root and the undo folder, nothing deleted

## 6. API and UI

- [x] 6.1 Endpoints: restore dry run and restore start (the start requires a successful dry run for the same selection, newer than the dialog session; as built: design D9); History rows carry whether Restore is allowed (newest successful run of the item) and why not; regenerate the API schema and types (`schema.ts` edited by hand; CI's `api-types` job is the check, not run yet)
- [x] 6.2 Restore dialog on the Targets page and on a History row: per-item list with last result, the HA config folder and Immich items unticked with their reason, user-type items shown as restored by hand, dry-run summary, space messages, hold-to-confirm; English and Dutch strings
- [ ] 6.3 History list labels restore records; Run details shows per-item results and the undo folder with its size; run the accessibility matrix over the changed pages
  - Open: built and unit-tested; the accessibility matrix has not run (it cannot run here, and CI has not run on this branch)

## 7. Docs and release

- [x] 7.1 DOCS.md restore guide: the recovery chain through an HA backup, HA backup tars, config files, Immich, reading USB and NAS copies on a PC, permission caveats per preset, undoing a restore from the undo folder by hand
- [x] 7.2 DOCS: what the dialog restores, what it leaves alone, that a mirror holds the latest state only, and that writable maps changed
- [x] 7.3 CHANGELOG 0.8.0, ROADMAP phase 8 marked built (real-device check open), version 0.8.0 in the single version source
- [ ] 7.4 Real-device check: restore a Generic item on `/share`, an archive item, an Immich copy (a copy is fine), with the undo folder inspected and a restore queued behind a running backup; follow the DOCS guide once on a spare machine for the disaster case; record the rows in `docs/VERIFICATION.md`
  - Open: needs the owner's Home Assistant and hardware

## 8. Questions to settle before applying

- [ ] 8.1 Product owner: DR5 (read-write maps), DR7 (undo folder kept until removed), DR8 (user-type items left out of the first cut)
  - Open: built with the design defaults for all three; the owner has not formally confirmed them
