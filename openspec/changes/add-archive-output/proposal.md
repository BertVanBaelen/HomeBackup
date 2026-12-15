# Proposal

## Why

Roadmap phase 7 (0.7.0). The product owner asked for a way to "zip the data and store it" **for space saving** (2026-12-07), and decided that it is **latest only** and can be switched on **for any item**. The analysis is `docs/superpowers/specs/2026-12-07-archive-analysis.md`: compression pays only on compressible data (the HA config folder and documents; media, Immich and HA's own tars gain about nothing), one archive per item is the smallest form, and tar is a command-execution tool, so it needs the same default-deny policy rsync has.

## What Changes

- An item option **Compress** (`compress`, off by default). When on, a run writes one `tar.zst` archive of the item's source folder to the target instead of mirroring it, and replaces the previous archive only after the new one has been written and verified.
- A **tar policy** (default-deny per option, no shell, no option that runs a program or deletes the source), a GNU tar start-up self-check, and a `zstd` dependency in the image.
- **Internal steps that are not argv** (open the partial file safely, rename it over the old archive, sweep stale partial files), shown in the plan preview like any other step. They rely on the explicit step roles delivered by `release-0-6` task 3.11.
- Exit-code mapping for tar (0 success, 1 warning, 2 and up failure), a `vfat` refusal, and an out-of-space failure that leaves the previous archive intact.
- The Item editor switch with a plain-language note about what compresses; the plan preview names the archive, the verify and replace steps; English and Dutch strings.
- Archive size in the run summary (and the ratio if the spike finds a cheap way to know the source size).
- A per-item overview on the Dashboard of what the newest good run left on the target: the archive size and its percentage of the original for compressed items, rsync's own total file size for synchronised items (added 2026-12-15 at the owner's request; design D9).

Not in this change: dated archives and retention ("keep N", a later option), zip, encryption, incremental tar, archives on object storage, converting existing folders, archives for typed items other than the built-in `rsync` type (see design D6), restoring an archive (change `add-restore`).

## Capabilities

### New Capabilities
- `archive-output`: storing an item's data as one compressed archive on a target.

### Modified Capabilities
- None. `openspec/specs/` is empty until `release-0-6` archives the earlier changes; the delta here is a new capability.

## Impact

- Changed: `models.py` (`Item.compress`, `Config.version`), `plans.py` (archive plan), `policy.py` (`tar_error`), `runner.py` (step roles used for archive steps, exit mapping, internal steps), `system.py` (`stdout_to` opens with `O_EXCL|O_NOFOLLOW`), `overlap.py` (`footprint`), `store.py` (validation), `Dockerfile` (`tar`, `zstd`), the Item editor and Plan preview pages, i18n, DOCS.md, CHANGELOG.md, ROADMAP.md.
- Dependencies: Alpine packages `tar` and `zstd` (sizes measured in task 1.1); no Python dependency.
- Behaviour users see: a Compress switch, one `.tar.zst` file per compressed item instead of a folder, and warnings where the saving is about zero.
- Depends on `release-0-6` (task 3.11 step roles, task 3.9 secure file creation, task 3.8 source real paths).
