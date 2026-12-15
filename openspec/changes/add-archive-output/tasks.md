# Tasks

This change is the 0.7.0 release (roadmap phase 7). It needs `release-0-6` merged first (step roles 3.11, secure file creation 3.9, source real paths 3.8, single version source 3.3). Group 1 gates the rest.

## 1. Spikes

- [ ] 1.1 On Alpine 3.24 amd64 and aarch64 (the add-on base image): install `tar` and `zstd`; record that GNU tar is first in `PATH`, that `tar --force-local -c --zstd -f - -C <dir> .` works, the installed size added to the image, and the behaviour of the exact options the policy will allow; record it in `docs/VERIFICATION.md` (amd64 done 2026-12-14 on plain Alpine 3.24.4; still open: a run on aarch64 and on the HA base image, because `ghcr.io` and arm64 images cannot be pulled here; the CI image job (2.1, 2.2) and 7.3 cover them)
- [ ] 1.2 Measure the compression ratio of a real Home Assistant config folder including its SQLite database, and find a cheap way to know the source size without widening the allow-list (for example `rsync -rn --stats` into a path under the mount); decide whether the ratio is shown (decided 2026-12-14: show it, from `tar --totals`; still open: the ratio of a real HA config folder, which needs the owner's HA)
- [x] 1.3 Kill tar mid-write, fill the target, and change a source file while tar reads it; record the partial file left behind, the exit codes, and that the previous archive is untouched

## 2. Image and start-up check

- [ ] 2.1 Add `tar` and `zstd` to the Dockerfile `apk add` line; verify the image builds on both architectures (done 2026-12-14: `tar zstd` are on the `apk add` line and the CI image job (amd64) asserts GNU tar and zstd in the built image; still open: the image has not been built or run here (no docker, `ghcr.io` unreachable) and no aarch64 image is built anywhere in CI, so it is unticked until the CI job has passed and aarch64 is built or run)
- [x] 2.2 At start-up run `tar --version` and `zstd --version`; if tar is not GNU or zstd is missing, report the compress option as broken (reuse the `type_broken` style of message) and keep the add-on starting; verify with a fake exec that reports BusyBox

## 3. Model and validation

- [x] 3.1 Add `Item.compress: bool = False`, bump `Config.version` and update the schema snapshot (`release-0-6` task 8.2); verify a 0.6.x file loads with `compress` off
- [x] 3.2 Validate on save: built-in `rsync` type only, not with `delete`, item id characters limited to a strict set; refuse with a readable message code; verify a test per refusal
- [x] 3.3 Refuse `compress` on a `vfat` target at plan time with a message naming exFAT or ext4; verify

## 4. tar policy

- [x] 4.1 Add `tar_error` next to `rsync_error`: canonical long options only, `--force-local` required, `-f` exactly once (`-f -` with `stdout_to`, or the generated partial path for verification), `-C` only the item's real source, `--exclude=` only with a value, nothing that runs a program or writes or deletes elsewhere
- [x] 4.2 Test table of accepted argv and every refused option listed in the spec, including `--checkpoint-action` without `--checkpoint`, an abbreviation (`--checkpoint-ac=`), a bundled form (`-cf`), a colon in the name, `-T`, `-X`, `-g`, `-I`, `-F`, `-P`, `-h`, `--transform`, `--to-command`, `--remove-files`, `--one-top-level`, `--index-file`

## 5. Plan and runner

- [x] 5.1 In `build_plan`, when `item.compress` is on, replace the type's copy steps with the steps `archive`, `verify`, `replace` and `sweep` (roles from `release-0-6` 3.11); keep the core mount, `df` and `umount` steps; verify plan tests for a drive, an SMB and an NFS target
- [x] 5.2 Harden `stdout_to` to open with `O_CREAT|O_EXCL|O_NOFOLLOW`, mode 0600, relative to an opened directory descriptor; verify a test where a symlink sits at the partial name
- [x] 5.3 Implement the internal steps: check the item folder's real path lies under the mount and is not a link, create the partial `<item id>.tar.zst.partial-<hex>`, rename it over the previous archive through the directory descriptor, sweep only this item's stale partial files; verify tests for a planted symlink at the item folder and for the sweep touching nothing else
- [x] 5.4 Map exit codes by step role (tar 0, 1, 2 and up; verification failure; compressor failure); fill the archive size in the run result; verify runner tests with a recording fake for each exit code, verification failure (partial removed, old archive intact) and out of space
- [ ] 5.5 Run-time filesystem check for `auto` drives and shares, and `EFBIG` mapped to a readable failure that removes the partial; verify (drives done: an `auto` drive's filesystem is read after mounting and `vfat` fails before anything is written; the `EFBIG` mapping is tested for tar's stderr text and for a flush error. Open: shares have no pre-write check, a file too large for one is caught after writing by the `EFBIG` / "File too large" mapping as design D7 says, which is not what spec.md's scenario "auto or a share ... fails before writing" says; reconciling the two is the product owner's decision, together with 8.1)
- [x] 5.6 A dry run mounts, reports the archive it would write and the file it would replace, and writes nothing; verify the target is unchanged after a dry run
- [x] 5.7 `overlap.footprint` treats the folder holding the archive as the destination and never marks a compressed item as deleting; verify with an existing overlap test shape

## 6. UI and text

- [x] 6.1 Item editor: a Compress switch with the "latest only", "live files" and "media barely compresses" notes, unavailable (with the reason) for typed items and with delete on; English and Dutch strings
- [x] 6.2 Plan preview: show the archive name, tar, verify, replace and sweep steps with plain reasons; run summary and History show the archive size (and ratio if task 1.2 found a way); English and Dutch strings
- [ ] 6.3 Regenerate the API schema and types; run the accessibility matrix over the changed pages (`openapi.json` is regenerated with `gen_api.py`; `schema.ts` was edited by hand and `npm run api:types` was not run, so the CI api-types job decides whether it is current; the accessibility matrix over the changed pages has not been run, it needs the CI a11y job)

## 7. Docs and release

- [x] 7.1 DOCS.md: what compresses and what does not, latest only, both archives exist for a moment, live databases, `vfat` limit, an archive is never deleted when an item is deleted
- [x] 7.2 CHANGELOG 0.7.0, ROADMAP phase 7 ticked, version 0.7.0 in the single version source
- [ ] 7.3 Real-device check on a USB exFAT drive, a USB ext4 drive and an SMB share: compress a real config folder, kill a run mid-write, fill the target, press Dry run, cancel a compressed run on a real mount and check the target gets unmounted by this or the next run; record the rows in `docs/VERIFICATION.md` (open: needs the owner's real Home Assistant and hardware; not done by 0.7.0's code tasks)

## 8. Questions to settle before applying

- [ ] 8.1 Product owner: DA2 (zip too?), DA9 (eligibility narrowed to the built-in `rsync` type), DA8 (adopt a deduplicating tool instead?) (open: the work was done at the design defaults, tar.zst only, built-in `rsync` items only, no deduplicating tool; the product owner has not formally confirmed DA2, DA9 and DA8)

## 9. Size on the target (added 2026-12-15 at the owner's request)

- [x] 9.1 Backend: `RunSummary.stored_bytes` (a replaced archive: its size; a real rsync run of the built-in `rsync` type or Immich `full`: the sum of rsync's `Total file size` over its rsync steps; absent for Immich `recent`, dry runs, failed runs and unknown types); `ItemView.stored` (`bytes`, `source_bytes`, `at`) from the item's newest good real run; verify with fake rsync statistics and an archive run, and that a failed run and a dry run leave the figure unchanged
- [x] 9.2 Dashboard: a line per item in the table row and the card, "On target: 1.2 GB · about 24 % of the original · 14 Dec" for archives and "Synchronised: 5.0 GB · 14 Dec" for the others, nothing when unknown; English and Dutch strings; verify with component tests including the unknown case
- [x] 9.3 API schema and types, sample data, DOCS.md (what the figure means and its limits), CHANGELOG 0.7.0, a VERIFICATION.md row; run `openspec validate --all --strict`
