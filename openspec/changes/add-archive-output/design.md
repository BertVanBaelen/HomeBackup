# Design

## Context

State on 2026-12-08 (read in this repo; the evidence behind each claim is in `docs/superpowers/specs/2026-12-07-archive-analysis.md`):

- Every step is one argv, run without a shell; allowed programs are `mount, umount, blkid, df, rsync, find`, and types may run only `rsync` and `find` (`system.py`, `plans.py`, `policy.py`). `stdout_to` already lets the core send a program's stdout to a file it opened (used for `find -print0`), today with a plain `open(..., "wb")`.
- The plan is core steps, type steps and a final `umount`; the runner assumes the last step is the unmount. `release-0-6` task 3.11 replaces that with explicit step roles; this change uses them and does not redo it.
- An item has a single `source` and a `type` (`rsync` is a built-in type, Immich is another, user types are loaded from folders). A type's `steps` function emits the copy steps.
- Exit codes are interpreted per program in the runner; `run.deleted` comes only from rsync's stats.
- The overlap check reads destinations from the plan's rsync steps (`overlap.footprint`).

Product-owner decisions of 2026-12-07: space saving is the reason, the archive is **latest only**, and it can be switched on **for any item**. The archive analysis shows that saving exists only for compressible data and that tar must be policed like rsync.

## Goals / Non-Goals

**Goals:**
- One archive per compressed item, replaced only after a verified write; the previous good archive is never lost.
- tar held to a policy as strict as rsync's; nothing on the target is trusted.
- A plan preview that shows every step, including the ones that are not argv.

**Non-Goals:**
- Dated archives and retention (a later option, "keep N"), zip, encryption, incremental tar, splitting archives, archives on object storage, converting existing folders.
- Archiving Immich or user-type items (D6) and HA's own backup tars (copy those with a normal mirror).
- Restoring (change `add-restore`).

## Decisions

### D1. An item option, not a new type
The first analysis proposed a built-in `archive` type. "Any item" is served better by `Item.compress`: the item keeps its type, source, target and schedule, and the core's plan builder swaps the copy for an archive. Reason: a type would force the user to recreate items to compress them, and the option turns off just as easily. Cost: the core, not a type, owns the archive steps, which is also where the policy and the internal steps live.

### D2. tar writes to stdout, the core owns the file
The tar argv is `tar --force-local -c --zstd -f - -C <source> ...` with `stdout_to` pointing at the partial file the core created. Reason: no `-f <name>` on the command line (no colon problem, one place creates the file), and `stdout_to` already exists. Task 5.2 hardens `stdout_to` (`O_CREAT|O_EXCL|O_NOFOLLOW|0600` relative to a directory descriptor) because today it follows symlinks and truncates. `--zstd` makes tar start `zstd` from `PATH`, so a compressor runs without the policy seeing an argv for it; the image therefore pins `tar` and `zstd`, and the start-up check (task 2.2) refuses a BusyBox `tar`.

### D3. Internal steps, not extra programs
Opening the partial file, the rename over the old archive and the partial sweep are filesystem operations the add-on performs itself, validated by the core, and shown in the preview as steps with a role (`archive`, `verify`, `replace`, `sweep`) instead of adding `mv` or `rm` to the allow-list. Reason: `mv` and `rm` are general programs with many options, used here for three scoped operations. `rename(2)` over an existing file is atomic on the filesystems we mount, so the old archive is replaced in one step and no delete is needed.

### D4. Verification reads the whole archive back
`tar --force-local -tf <partial> --zstd` runs after the write and must exit 0 before the replace step. Reason: tar documents no temporary-file behaviour, and a truncated archive under its final name looks like a good backup. The cost is one more full read of the archive; the analysis accepts that.

### D5. Result mapping per step role
tar 0 is Success, 1 is Warning ("files changed while being read"), 2 and up is Failure; a verification failure is Failure; a compressor failure surfaces as tar's exit code. The mapping is keyed by step role, not by program name, so rsync's existing mapping is unchanged.

### D6. Eligibility is narrower than "any item" (a call for the product owner to confirm)
The product owner said "any item". The first cut accepts the built-in `rsync` type only, without `delete`. Reason: Immich Recent selects files with a `find` list and `--files-from`, which tar can take only through `-T`, an option class the policy forbids; Immich also copies database dumps and has a source preflight; user types emit arbitrary rsync argv. Making `compress` work for them means defining what "the same item as one archive" is for each, which is design work this change does not do. The editor says why the switch is unavailable. This is the one place the answer is narrowed; decision DA9 asks the product owner.

### D7. Plan-time and run-time checks that need the mounted target
The `vfat` refusal is plan-time for `vfat` targets and run-time for `auto` and shares (the mounted `blkid` TYPE is read for drives), with `EFBIG` mapped to a readable failure that removes the partial file. The source's real path is resolved at run start and must stay under the read-only roots (`release-0-6` task 3.8 delivers the check; this change calls it for tar's `-C`).

### D8. Format is tar.zst only
The analysis recommends tar.zst: better ratio than zip's deflate, keeps owner, mode and symlinks. zip needs a second policy and a second pair of programs and is added only if the product owner asks (DA2). A `.tar.gz` option is possible later for readers without zstd.

### D9. The size on the target comes from the run, not from reading the target
Each real run records `stored_bytes` and the Dashboard shows the newest good run's figure. A compressed run knows its archive's size exactly (`fstat` of the verified partial). A synchronised run takes `Total file size` from the `rsync --stats` output the runner already parses (no new program, no extra I/O). Walking the target with `du` would be exact for leftovers but is slow on a share and would add a program to the allow-list, so it is left out. Consequences, stated in DOCS: the figure is as of the last run, not live; with `delete` off the target may hold files rsync no longer lists; an Immich `recent` run copies only a window, so it records nothing. The percentage is the archive's size as a share of the source (the wording the run page already uses).

## Risks / Trade-offs

- **Both archives exist for a moment**, so a nearly full target fails the run (safely: the old archive stays). Mitigation: the existing `min_free_bytes` check, a readable out-of-space message, and DOCS.
- **tar exit 1 will be common on a live HA config** (a SQLite database being written). It is a Warning, never Success; DOCS recommends copying HA's own backups for that data.
- **`--zstd` runs a program the policy does not see.** Mitigation: pinned image packages, the start-up check, and no user-supplied compressor option in the allow-list.
- **Latest only has no history.** A damaged source overwrites the only good archive on the next run. Mitigation: the UI says so; dated archives are the later option.
- **Writes on an untrusted target** (a planted symlink at a predictable name). Mitigation: random partial suffix, exclusive no-follow creation, directory-descriptor operations after a real-path check (tasks 5.2 and 5.3).
- **Full archive every run** wears USB sticks and SD cards and takes longer than rsync's delta. Mitigation: DOCS and the preview note; not for large media sets.
- **Image growth** from `tar` and `zstd` is unmeasured. Mitigation: task 1.1.

## Migration Plan

1. `compress` defaults to off and `Config.version` is bumped, so 0.6.x files load unchanged and an older add-on refuses a newer file (the guard from `release-0-6`).
2. Rollback: turn Compress off for the item; the archive stays on the target and a normal run writes the mirror next to it. DOCS says an old archive is never deleted by HomeBackup.

## Open Questions

- DA2: tar.zst only, or also zip (decided by the product owner; default tar.zst only).
- DA9 (new): is the narrowing in D6 acceptable for the first cut?
- DA8: stay with mirrors plus archives, or adopt a deduplicating tool (restic, borg, Kopia) for "compact, restore points, off-site"? Out of scope here unless the product owner asks.
- Whether a compression ratio can be shown cheaply (task 1.2 decides).
- Whether GNU tar is first in `PATH` after `apk add tar` on Alpine 3.24 on both architectures (task 1.1 decides).
