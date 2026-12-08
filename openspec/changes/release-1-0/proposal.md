# Proposal

## Why

Roadmap phase 10. The product owner decided on 2026-12-07 that archive output (0.7.0), restore (0.8.0) and cloud targets (0.9.0) are each their own version and that 1.0.0 is one last check after all of them. Until then the add-on is built on each user's device. 1.0.0 means: every feature checked on real hardware, accessible, reviewed for security, documented, and installable from a published image. See `docs/ROADMAP.md`.

## What Changes

- **Final real-device verification** of everything added since 0.5.0 (archive, restore, cloud targets, warnings) on amd64 and aarch64, recorded in `docs/VERIFICATION.md`.
- **Accessibility and Dutch review** over the pages the three features added.
- **Security review** of everything that runs programs or talks to the Internet: the tar and rclone policies, restore, symlink handling, secrets at rest, the Ingress guard and user types.
- **Release pipeline**: multi-arch images (amd64, aarch64) published to GHCR, referenced by `image:` in `homebackup/config.yaml`, with the tag equal to `version`; a policy for keeping the base image and dependencies current.
- **Documentation**: DOCS troubleshooting from real findings, store screenshots, the 1.0.0 CHANGELOG entry.

Not in this change: any new feature. The 0.6.0 work (verification of 0.3 to 0.5, CI, entities, accessibility, upgrade guard) is `release-0-6`.

## Capabilities

### New Capabilities
- `release-pipeline`: published multi-arch images, the version and image ordering, the update from a locally built install, the store page and changelog, and the real-hardware verification gate.

### Modified Capabilities
- None.

## Impact

- New: `.github/workflows/release.yml`, `docs/RELEASING.md`.
- Changed: `homebackup/config.yaml` (`image:`, possibly map type names), `Dockerfile` labels, DOCS.md, CHANGELOG.md, README.md, `docs/VERIFICATION.md`.
- Behaviour users see: a new image source on update (faster, no local build).
