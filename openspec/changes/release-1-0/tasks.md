# Tasks

This change is the 1.0.0 final check and release (roadmap phase 10). It starts after 0.9.0 ships. The 0.6.0 work is `release-0-6`.

## 1. Final real-device verification

- [ ] 1.1 Repeat the verification matrix of `release-0-6` (its group 1) on the final build, on amd64 and aarch64 hardware; every regression gets a fix with a test
- [ ] 1.2 Archive output (0.7.0): on an exFAT and an ext4 target, run, kill `tar` mid-write, and fill the target; verify no partial file is ever taken for a backup, retention deletes only archives this install wrote, and an archive extracted on a PC reproduces the files
- [ ] 1.3 Restore (0.8.0): copy all items back from a mirror and from an archive, from a target and from a History row (newest run only); undo a restore from the undo folder; the HA config folder and Immich start unticked; restore a backup that contains a planted symlink pointing at `/data`; run Test target while a restore is queued; verify nothing outside the chosen folders changes
- [ ] 1.4 Cloud targets (0.9.0): on Cloudflare R2 and on the Hetzner Storage Box (SFTP), do a first upload, cancel one mid-upload, resume it, restore from it, and confirm the incomplete upload is harmless; record image size and build time per architecture
- [ ] 1.5 Warnings: for each source and target combination in the warnings table, verify the warning appears, that a scheduled run of an unacknowledged combination does not start, and that no secret appears in any log or API response
- [ ] 1.6 Every row recorded in `docs/VERIFICATION.md` has a date, Home Assistant version, hardware, architecture and result; verify no feature of 0.6.0 to 0.9.0 lacks a row

## 2. Accessibility and Dutch for the pages the features added

- [ ] 2.1 Extend the accessibility matrix over every page and sheet added since 0.6.0; verify zero violations at the three widths in both themes, and update the manual checklist (keyboard operation of the new hold-to-confirm dialogs, focus return, announcements) with results
- [ ] 2.2 The product owner reads every Dutch string added since 0.6.0 in context; findings are fixed; verify `i18n/parity.test.ts` still passes and the review is noted in `docs/VERIFICATION.md`

## 3. Security review

- [ ] 3.1 Review everything that runs a program, reads untrusted content or talks to the Internet: the tar and rclone policies (a test per refused option), the restore policy and symlink handling, environment scrubbing, secrets at rest and in HA backups, user `plan.py` code (it runs as root in a `full_access`, privileged container), and the Ingress guard; record findings and fixes in `docs/VERIFICATION.md`; verify every finding has a fix with a test or a roadmap entry with its reason

## 4. Release pipeline

- [ ] 4.1 Read the current apps-example build workflow and the builder README, settle the order of "image published" and "version visible" (design D1), and write it into `docs/RELEASING.md` including the costs of the chosen order (publishing from the release pull request before merge means a fix after review needs a new version number, since tags are never overwritten; apps-example reads the image name from `config.yaml`'s `image:`, which this change adds only in the 1.0.0 commit, so until then `release.yml` carries the image name itself or is merged with that commit); verify the document names the exact trigger, the tag source and the failure behaviour
- [ ] 4.2 Add `release.yml` using the composable builder actions pinned to a release, the tag derived from `config.yaml`, existing tags never overwritten, amd64 and aarch64; rehearse it in a scratch repository with a throwaway version and verify both architectures are in the manifest
- [ ] 4.3 Make the GHCR package public after the first push; verify an anonymous pull of the manifest works for both architectures
- [ ] 4.4 Add the release check that fails when `version` has no `CHANGELOG.md` entry or its image tag does not exist; verify with both failure cases in the scratch repository
- [ ] 4.5 Rehearse the update on a real HA: the locally built 0.9.x that users will actually be running updates to the image-based 1.0.0 (and, as second cases, a locally built 0.6.x and 0.5.0); verify items, targets, settings, share passwords and history are unchanged and the old image is cleaned up
- [ ] 4.6 Verify a pulled image carries the `io.hass.version` and `io.hass.arch` labels (`docker inspect`) and starts on aarch64 hardware; record the image size per architecture
- [ ] 4.7 Run the add-on linter on the map type names (`addon_config` and others are legacy names accepted with a warning), read the minimum supervisor version needed for the new names, and rename only if safe; verify the decision and the linter output are recorded in `docs/RELEASING.md`
- [ ] 4.8 Decide whether to sign images with Cosign and record why; verify the store's security rating of the add-on is read from a real HA store page and written into DOCS "Why the add-on needs privileges" with its actual value
- [ ] 4.9 Add `image:` to `homebackup/config.yaml` in the 1.0.0 commit only; verify no earlier commit contains it
- [ ] 4.10 Decide and record how the base image, Python and npm dependencies and the pinned actions are kept current (for example Dependabot for pip, npm, github-actions and docker, or a dated manual check in `docs/RELEASING.md`); verify the chosen mechanism has run once

## 5. Documentation and store page

- [ ] 5.1 Write a DOCS troubleshooting section from real findings (the 0.3.2 and 0.3.3 failures, drive not found, mount failures, SMB credentials, the privileges and rating); verify each entry points to a message code or log line that exists in the code
- [ ] 5.2 Take store screenshots from demo mode (laptop and phone, light and dark) and reference them from the store README; verify they render on the repository page
- [ ] 5.3 Write the 1.0.0 CHANGELOG entry and fold the per-version DOCS sections into feature documentation; verify no DOCS paragraph still says a shipped feature "comes in" a later version

## 6. Close out

- [ ] 6.1 Release 1.0.0 through the image path; verify its CI run, the anonymous pull on both architectures and the update on a real HA
- [ ] 6.2 Archive this change, and the feature changes of 0.7.0 to 0.9.0, after 1.0.0 is installed from the published image on both architectures; verify `openspec/specs/` lists their capabilities and `openspec validate --all --strict` passes

## Workflow follow-up

- Write this change's final task list again when 0.9.0 ships: the features' own verification rows decide how much of group 1 is repetition.
