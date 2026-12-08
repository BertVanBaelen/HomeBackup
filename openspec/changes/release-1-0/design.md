# Design

## Context

State on 2026-12-07 (read in this repo; see proposal.md for motivation):

- The add-on has no `image:` key, so every user's Supervisor builds the Dockerfile (0.3.2 and 0.3.3 were both fixes that only a real HA OS install revealed: the build, then "Not Found", then a 502 behind proxies). The base image is already declared with `ARG BUILD_FROM=<default>` and there is no `build.yaml`.
- Archive output, restore and cloud targets will each ship as a locally built 0.x. The cloud feature adds rclone (about 115 MiB installed per architecture [src: Alpine package pages]) and archive output adds tar and zstd, so the local build gets heavier on small hardware.
- Facts about publishing come from primary pages opened on 2026-12-07 (HA developer docs, now under contributors.home-assistant.io where add-ons are called "apps"; the Supervisor source; the apps-example repository). Items the docs do not settle are marked **[UNVERIFIED]**.

## Goals / Non-Goals

**Goals:**
- Every claim of "works" for the features since 0.5.0 backed by a recorded check on real hardware, on both architectures.
- A published, signed-off 1.0.0 image that existing and new users get through the normal update.

**Non-Goals:**
- New features, languages beyond English and Dutch, an in-app updater, telemetry of any kind.

## Decisions

### D1. Image pipeline: the official composable actions, tag from `config.yaml`
- Use `image:` with one multi-arch reference and no tag (the docs' recommendation for new publishing) and let the Supervisor pull the tag equal to `version`. `{arch}` per-arch images are still supported and not needed.
- Build with the composable actions `prepare-multi-arch-matrix`, `build-image`, `publish-multi-arch-manifest` from `home-assistant/builder`, pinned to a release (the apps-example repository pins one; use the same at implementation time). The old all-in-one builder action is deprecated.
- **The tag is derived from `homebackup/config.yaml`, never from the git tag name** (a `v0.6.0` git tag would not match `version: "0.6.0"` and the pull would fail). Never overwrite an existing tag (the `build-image` action has a skip-existing input).
- The first push to GHCR is private: make the package public before any user can update.
- **Ordering problem.** The docs say to push the image before raising `version`. If the pipeline builds on merge to `main`, there is a window where the store shows the new `version` and the image is not there yet. Mitigation to be settled by task 4.1 (read the apps-example workflow, then rehearse on a throwaway version): build and publish from the release PR's commit under the version tag before merge, with a check that fails the release if the tag is missing. Until rehearsed, treat the exact order as **open**. Costs of that mitigation, to be written into `docs/RELEASING.md` (task 4.1): a fix after the pull request review needs a new version number because tags are never overwritten; apps-example reads the image name from `config.yaml`'s `image:`, which this change adds only in the 1.0.0 commit, so an earlier `release.yml` needs the name given explicitly; apps-example itself publishes on push to `main` and also pushes `latest`, so it accepts the window the docs warn about, and this project chooses not to.
- Signing with Cosign is optional. It does not buy a better security rating here: the Supervisor's rating code puts any add-on with full access at the minimum **[inference from the research summary of the rating code; confirm on the store page]**, and this add-on uses `full_access: true`.
- `addon_config` and other legacy map names are still accepted with a warning and the linter has a `deprecated-map-type` rule. Renaming to the new names could break older Supervisors **[UNVERIFIED]**: task 4.7 decides after reading the linter output and the minimum Supervisor version.
- Existing users on a locally built 0.5.0: from the Supervisor code, adding `image:` makes the next update pull instead of build and cleans the old image and build cache, provided `version` changes in the same release (task 4.5 rehearses it on a real HA).

### D2. The final check is a gate, not new work
Group 1 of the tasks repeats the 0.6.0 verification matrix on the final build and adds one row per feature of 0.7.0 to 0.9.0. A defect becomes a fix with a regression test inside this change, or a roadmap entry with its reason if it does not block 1.0.0. 1.0.0 is not released while a feature has no recorded row (spec: "Every shipped feature is verified on real hardware before 1.0.0").

## Risks / Trade-offs

- **Version window** between a new `version` and its image. Mitigation: D1, rehearsal on a throwaway version.
- **Local builds get heavier before 1.0.0** (rclone, tar, zstd). Mitigation: measure image size and build time on a Raspberry Pi during the cloud feature; if the local build becomes painful, move the image pipeline (group 4) forward to ship with that 0.x. That is a decision at 0.9.0, not now.
- **No hardware in CI.** The mount, USB and Supervisor paths can only be checked by hand; the verification log is the record, and it must be repeated before each release that touches those paths.
- **Late findings.** A security review or a real-device run at the end can reopen features. Mitigation: each feature's own change carries its own verification, so the final check repeats and confirms rather than discovers.

## Migration Plan

1. Rehearse the image pipeline on a throwaway version, then publish the first image with 1.0.0 and add `image:` in the same release.
2. Rollback: a user on 1.0.0 can still install an earlier version only if its image tag still exists; keep all tags and never delete one. If a release is bad, publish a higher version; do not move a tag.

## Open Questions

- Exact release ordering of "image before version" (D1), settled by task 4.1.
- Whether the pipeline moves forward to ship with 0.9.0 (see Risks).
