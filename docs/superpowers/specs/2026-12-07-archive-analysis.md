# Archives (zip/tar) as backup output: analysis

Status: **analysis for decision, not an approved design.** No code, no plan, no OpenSpec change yet. Companions: `2026-12-07-r2-target-analysis.md`, `2026-12-07-restore-analysis.md`. Placement: its own 0.x version (0.7.0) before the 1.0 final check, per the product owner's answer of 2026-12-07 (see below and `docs/ROADMAP.md`).

Evidence labels: **[code path:line]** read in this repo on 2026-12-07; **[src: name]** from a primary page opened on 2026-12-07 (list at the end); **[measured]** a small measurement done during the research, not a benchmark; **[UNVERIFIED]** not read or run; **[inference]** my reasoning from the others.

The request, as given (Dutch): "investigate converting to zip/tar". The word "convert" and the missing reason leave at least four readings (section 1). Which one is meant changes the design more than any technical choice, so it is decision DA1 and the first question.

## Product-owner input (2026-12-07)

Asked why, the product owner answered: **for space saving; maybe an option to zip the data and store it.** That is a new reading (f) in section 1. Tested against what this document already established:

- **Space saving only works on compressible data.** In the small measurement, JPEGs came out at about 95 % of their size [measured, 5 files, not HA data], and HA's own backup tars (already compressed, encrypted by default) and Immich photos gain about nothing (findings 4 and 5). What shrinks is text-like data: the HA config folder, documents, YAML, logs. The main HA data file is a SQLite database, which was **not** measured; spike S5 measures a real one. So "zip it to save space" pays on the HA config and documents, and not on media.
- **It pulls against restore points.** One compressed archive replaced on every run (call it "latest only") is the smallest form. Dated archives, which the restore feature needs for "set it back to that point" (see the restore analysis), cost N times the compressed size, which is more than the single uncompressed mirror that exists today when N is large or the data barely compresses. The option has to say which one it is: "Latest only (smallest)" or "Keep N versions (restore points)".
- **Replacing in place needs room for both copies.** The safe pattern (write `.partial`, verify, rename over the old one) holds the old and the new archive at the same time for a moment, so the free-space check must allow for that.
- **Show whether it paid.** The run summary and History should carry the archive size and, if it can be had cheaply, the source size and the ratio, so the user sees the saving (or the lack of one). The source size cannot come from `du` (not on the allow-list); how to get it without widening the allow-list is part of S5.
- **"Zip" or tar.zst.** For space, tar compressed with zstd (or xz) usually beats zip's deflate [general knowledge; S5 measures it], keeps owner, permissions and symlinks, and zip opens natively on Windows and macOS. My call: build `tar.zst` first, add zip as a second format if opening archives on a PC matters (A-2). The UI says "Compressed archive" with a format choice. DA2 stays open for the product owner.
- **A fact for the decision, not a new plan.** What the answers to this feature, to R2/Hetzner and to restore describe together (compact, restore points, off-site copy) is what deduplicating repository tools such as restic, borg and Kopia do, and Hetzner's Storage Box lists Borg, restic and rclone among its supported tools [src: Hetzner product page]. Building the same from mirrors plus archives is possible, but each piece is custom work (DA8: stay with this plan, or look at adopting one? Out of scope unless the product owner asks).
- **Placement (DA7): answered.** Its own 0.x version before the 1.0 final check. If this ships first of the three, the shared step-role refactor (explicit step roles instead of "last step is umount") lands with `release-0-6` as a no-behaviour-change task.

## Product-owner input, second answer (2026-12-07): "latest only, and can be activated for any"

Settles DA1, DA3 and DA4 and changes the shape of the feature:

- **Latest only.** One archive per item, replaced on every run. No dated names, no retention, no manifest of many archives. That removes most of the machinery in 5.2 (retention, timestamped name patterns, the "never delete the last archive" rules). It stays as a possible later option ("keep N"), and 5.2 and section 6 describe it for then. The archive is named `<item id>.tar.zst`: no timestamp, so the colon problem of finding 2 cannot occur (`--force-local` stays anyway).
- **An option on any item, not a type.** The first round proposed a new `archive` type (A1). "Any item" is better served by an item option (`compress`, off by default) that makes the core's plan builder write one archive per source folder instead of mirroring it. How that applies to a typed item (Immich: several copy steps and a dump) is a design question for the OpenSpec change. My proposal: it replaces the item's mirror copies, the type's other steps run unchanged, and the plan preview warns when the data will not shrink (media, Immich, HA's own tars: about zero, findings 4 and 5) without forbidding it, because the product owner said any.
- **Replace without losing the old one.** The new archive is written as `.partial-<random>`, verified, then renamed over the old one in one step, so a failed or unverified run leaves the previous good archive in place. Both exist for a moment (free-space check, input above); with no room the run fails with a clear message and the old archive is untouched.
- **Honest limit, shown in the UI:** a latest-only archive has no history. A damaged or encrypted source overwrites the only good archive on the next run, exactly as a mirror does today.
- **Restore interplay.** The restore feature extracts the one archive into a staging folder and copies it back through its single guarded writer (restore analysis, second answer).

## 0. Read first: seven findings that change the request

1. **No shell means no pipes, and that shapes everything.** Every step is one argv, never through a shell [code system.py:11,27-39; openspec/config.yaml]. `tar ... | zstd > file` does not exist here. An archive is written by `tar` itself (`--zstd`, `-z`, `-J`) straight to a file, which needs GNU tar and the compressor in the image (`--zstd` makes tar start `zstd` found through `PATH`, so a compressor is executed from inside tar without the policy seeing an argv for it). One pipe-free variant already has a mechanism: `real_exec` can send a program's stdout to a file the core opened (`stdout_to`, used for `find -print0` [code system.py:27-35]), so `tar --zstd -c -f - -C <source> .` with `stdout_to=<partial path>` needs no `-f <name>` at all, no colon problem, and puts the creation of the file in one place the core controls (see the hardening rules in 5.2). Today `stdout_to` opens with plain `open(..., "wb")`, which follows symlinks and truncates, so it would need that hardening first [inference]. Alpine/BusyBox facts: BusyBox tar has only `-[czjaZxtvO] -X -f -C --exclude`, its `-a` means lzma, and it has no zstd or xz [src: BusyBox doc, a generic page; Alpine's build config **[UNVERIFIED]**]. Alpine has GNU `tar 1.35`, `zstd`, `gzip`, `xz`, `zip 3.0`, `unzip 6.0` packages (checked for edge on x86_64 only; v3.24 and aarch64 **[UNVERIFIED]**) [src: Alpine packages]. GNU tar added `--zstd` in 1.31 [src: tar release announcement]. Whether the GNU `tar` or BusyBox's wins in `PATH` after `apk add tar` **[UNVERIFIED]**; the add-on must check at start-up (section 5.2).
2. **tar and zip are command-execution tools; the allow-list must be per option, as for rsync.** The existing policy is default-deny per rsync option, and its own docstring calls it guard rails against honest mistakes, including an AI's [code policy.py:1-5]; the reason for the same approach with tar is that some options are code execution. The dangerous set is larger than one expects [src: GNU tar manual and man page]: `-I/--use-compress-program`, `--to-command`, `--checkpoint-action=exec=` (works even without `--checkpoint`), `--rsh-command`, `--rmt-command`, `-F/--info-script/--new-volume-script` run programs; `--index-file`, `--volno-file`, `-g/--listed-incremental` write extra files; `--remove-files` deletes the source; `-P`, `-h`, `--one-top-level`, `--transform` change which paths are read or written; lines in a `-T` list that start with `-` are taken as options. **An archive file name containing a colon is treated as a remote host** (`-f 2026-12-07T04:00.tar` would try rsh) unless `--force-local`, and ISO timestamps contain colons. zip has `-TT` and `-T` (run `unzip -t`), `-m` (deletes the source), `-b`, `-lf`.
3. **A truncated archive under its final name looks like a good backup.** tar documents no temp-file behaviour (assume a truncated file under the final name **[UNVERIFIED]**); zip uses a temp file only when updating an existing archive [src: zip man page]. The safe pattern is write `name.partial`, verify (`tar -tf`, `zstd -t`), then rename. There is no `mv` in the allow-list, and the rename is a filesystem write on the target. That needs a new kind of step that is not an argv (section 5.2), and because the target's contents are untrusted (a NAS, a PC or a planted USB stick can write there) those writes need the hardening rules in 5.2: predictable `.partial` names are a symlink-planting opportunity.
4. **Archives are full copies every run; rsync is delta.** A nightly 50 GB archive writes 50 GB nightly (time, USB and SD-card wear). GNU tar's incremental mode (`-g`) writes a snapshot file and is on the forbidden list above. For big sets (Immich) an archive per run is the wrong tool [inference]. And compression buys almost nothing on media: JPEGs compressed to 95.8 % with gzip-6 and 95.1 % with xz-6 in a small test of 5 files, text-like project files to 17 to 20 % [measured, 5 JPEGs and 30 text files, not HA data; the main HA data file is a SQLite database, which was not measured and compresses differently, so S5 re-measures with a real one]; Microsoft says zipping JPEGs gives "about the same size" [src: Microsoft zip page].
5. **Archiving HA's own backups is pointless.** HA backups are already a `.tar`, encrypted by default, and HA's docs say to upload the file "as it is", not to unpack and repack [src: HA backups doc]. The HA backup folder should be copied, not archived.
6. **tar exit 1 will be common and is not success.** On a live source tar exits 1 when "some files were changed while being archived" (the archive is not an exact copy) and 2 on a fatal error; if the compressor fails tar returns the compressor's exit code [src: tar man page, synopsis]. A live HA config with a SQLite database that is being written will routinely give 1 [inference]. rsync has the same live-file issue today; with an archive it is one file that is silently inconsistent instead of one file in a folder. Map 1 to Warning, never Success.
7. **The strongest honest argument for tar is fidelity on dumb filesystems.** The shipped presets for exFAT, vFAT, NTFS and SMB copy with `-rt --no-perms --no-owner --no-group` [code frontend/src/pages/Targets.tsx:19-24]. exFAT and FAT store no owner, no POSIX permissions, no symlinks, no hard links; NTFS has owner, symlinks and hard links but no POSIX permissions [src: Microsoft filesystem comparison]. A tar file stored on exFAT keeps owner, mode, symlinks and hard links inside the archive. If the reader's real wish is "a restorable copy of the HA config with the right permissions", tar answers that; versions are a different wish. The fidelity only pays off if extraction preserves it (`tar -x` as root restores owner and mode; on a PC it does not), so reading (b) is tied to the restore analysis, not an independent feature.

## 1. Intent and the open "why"

| If "convert to zip/tar" means... | Then |
|---|---|
| **(a) Versions:** keep dated copies ("how was it last Tuesday") | Archive per run + retention. Or `rsync --link-dest` snapshots [general rsync knowledge, not re-verified here], which keep plain browsable folders but need hard links, so they fail on exFAT and FAT [src: Microsoft table]. Both beat a single mirror. |
| **(b) Fidelity:** keep permissions and owners that exFAT or SMB drop | tar, for small and medium sets such as the HA config folder. |
| **(c) Fewer files:** one object instead of 200,000 (slow SMB, cloud) | tar or zip; but see finding 4 and the R2 analysis (pipes). |
| **(d) Portability:** open on a PC without HomeBackup | zip, or tar (Windows 11 24H2 opens zip, rar, 7z, tar natively [src: Microsoft]; `.tar.gz` and `.tar.zst` **[UNVERIFIED]**). Plain mirrored folders are already the most portable form. |
| **(e) A one-off conversion of folders that already exist** | A tool, not a backup feature. Different design (no schedule, no retention). |
| **(f) Space saving** (the product owner's answer) | A compressed archive, "latest only" for the smallest result. Pays only on compressible data (HA config, documents), not on media, Immich or HA's own tars. Dated versions cost more space, not less. |

DA1: answered: (f), space saving, latest only, on any item (second answer). For media or Immich the saving is about zero (finding 4), so the preview says so.

## 2. What exists today (verified in code)

- Types emit steps; every step is one argv; `build_plan` accepts only `ALLOWED` programs and, for types, only `("rsync", "find")` [code system.py:11; policy.py:12; plans.py:88-91]. There is no step that is not an argv, except "skipped" steps with an empty argv [models.py:78-85].
- The target is mounted read-write for the whole run, always unmounted at the end, and the last step is assumed to be the unmount [plans.py:77; runner.py:121,197-200] (a coupling the R2 analysis, finding 1a, also needs to fix).
- Free space is a `df` before the type's steps, compared with the target's `min_free_bytes` [runner.py:168-174]; there is no estimate of how much a run will write.
- Exit codes are interpreted per program in the runner: rsync 23 and 24 are a Warning and `--stats` is parsed [runner.py:20,175-185], `find` exit 1 is a note [runner.py:152-156], and every other non-zero exit of `mount`, `df`, `find` or anything else is a failure. `run.deleted` is filled only from rsync's stats [runner.py:179]. There is no per-step role that says how a given step's exit code maps.
- Deleting on a target is the one destructive operation and is protected: `delete` is opt-in per item, guarded by the type's preflight, and the overlap check blocks a deleting item that shares a folder [code overlap.py; runner.py:128-131; CHANGELOG 0.5.0].
- `Target.filesystem` can be `vfat` [models.py:171 comment: `exfat|ext4|ntfs|vfat|auto`].
- Immich Recent mode and the user-type contract assume rsync argv [types/immich/plan.py; TYPES_AUTHORING.md].

## 3. What the research says (facts used below)

[All from the sources listed at the end.]
- File size limits: FAT32 4 GiB; exFAT and NTFS about 2^64 bytes; ext4 16 TiB (4 KiB blocks) [Microsoft; kernel docs]. SMB and NFS limits **[UNVERIFIED]**.
- zip: Info-ZIP uses Zip64 automatically above 4 GB, reading it needs `unzip` 6.0 or later; uid/gid and Unix times are stored by default in extra fields (`-X` turns that off); symlinks are stored as links only with `-y`; `-@` reads names from stdin (a program can feed it without a shell); `-FS` deletes entries whose files are gone. Alpine's zip build options and timestamp precision **[UNVERIFIED]**. Exit codes include 12 "nothing to do" and 18 "could not open a file".
- tar formats gnu, oldgnu, pax, ustar, v7; `--xattrs`, `--acls`, `--sparse`, `--numeric-owner` exist; which format keeps nanoseconds and whether xattrs need pax **[UNVERIFIED]**. Warnings `file-changed`, `file-removed`, `file-shrank` exist; whether `--warning=no-file-changed` changes the exit code **[UNVERIFIED]**.
- zstd `-t` tests an archive without creating or removing files [src: zstd man page].
- R2 (if archives go to the cloud): object 5 TiB (4.995 TiB multipart), single PUT 4.995 GiB, parts 5 MiB to 5 GiB and at most 10,000, one write per second to the same key [src: R2 limits]; `rclone rcat` (stream upload) cannot retry and with the default 5 MiB chunk is capped at 48 GiB unless `chunk_size` is raised [src: rclone rcat and s3 pages].
- Prior art for deleting old versions: restic `forget` then `prune`; borg `prune` then `compact` (space is not freed until `compact`); Kopia and Duplicati use retention policies; the Samba Backup add-on keeps counts and "will delete" backups it did not create; the Google Drive Backup add-on keeps generations (daily/weekly/monthly/yearly) [src: each project's docs]. Lesson: every tool treats deleting old versions as its own, carefully scoped operation.

## 4. Goals, non-goals, anti-goals

**Goals**
- G1. A user can choose archive output for an item (any item, second answer), get a complete, verified archive (latest only in the first cut; dated archives are a later option) on a drive or share, and see before the run what will be written and which rule decides what is deleted (the concrete delete list exists only once the target is mounted; see Retention in 5.2).
- G2. Every program and option is validated default-deny, as for rsync; no shell; no secrets.
- G3. An incomplete archive can never be mistaken for a backup, and a run that cannot guarantee an exact archive (tar exit 1) says so.
- G4. Retention, if any, deletes only what HomeBackup itself created, and only after a newer archive has been verified.

**Non-goals (first cut)**
- Archives on object storage (finding 4 and the R2 analysis: needs a pipe or a staging disk).
- Incremental tar, multi-volume tar, encryption, splitting archives, converting existing folders (reading (e)).
- Archiving HA's `/backup` tars (finding 5) or Immich media (finding 4); the plan preview warns, it does not decide for the user.
- zip, unless DA2 says otherwise.

**Anti-goals**
- A truncated archive under a final name; an archive that failed verification kept as the newest version.
- Retention that deletes a file HomeBackup did not create, or the last good archive.
- A file name that tar reads as `host:path`; an option that executes a program or deletes the source.
- Calling a run with tar exit 1 a Success.
- Writing an archive over 4 GiB to a FAT32 target.

## 5. Approaches and recommendation

### 5.1 Where archives fit

| | Idea | Verdict |
|---|---|---|
| A1 | **New built-in type `archive`**: one item makes one dated archive per run on a mounted target | First-round recommendation, **replaced by the second answer** (an option on any item, latest only, see above). It fitted the type model: the type emits the argv, the core and policy check them. |
| A2 | "Also archive" as an option on every rsync item (a post-step on the mirror) | Rejected for now: archiving the target's mirror reads the target as a source (`rsync_target_as_source` exists for good reason [policy.py:98-100]) and ties two operations into one run. |
| A3 | A "Convert folder" tool in the UI | Reading (e) only; a different feature. |
| A4 | Do nothing: copy HA's own tars with rsync, which are archives already | Valid answer for HA data. Say so in the product. |
| A5 | Dated hard-link snapshots with `rsync --link-dest` instead of archives | Worth the PO's look for reading (a); fails on exFAT/FAT **[Microsoft table]**; needs `--link-dest` on the rsync allow-list. |

### 5.2 Shape of A1 (not a plan)

- **Image and start-up check.** `apk add tar zstd` (and `xz`, `gzip` only if offered), and a start-up self-check that `tar --version` says "GNU tar", so a BusyBox `tar` can never receive GNU-only options. If the check fails the `archive` type reports itself broken (the existing `type_broken` mechanism), the add-on still starts.
- **tar policy** (`tar_error`, default-deny like `rsync_error` [policy.py:79-103]): `-c`, `-f <name>` with **`--force-local`** always present, `-C <source>`, `--zstd` (or `-z`), `--numeric-owner`, `--xattrs`, `--acls`, `--one-file-system`, `--exclude=`, `--ignore-failed-read`; reads only below the item's source; writes only to one file inside the target's item folder; no `-T`, `-X`, `-g`, `-I`, `-F`, `-P`, `-h`, `--transform`, `--to-command`, `--checkpoint*`, `--rsh-command`, `--rmt-command`, `--index-file`, `--remove-files`, `--one-top-level`. The archive name is generated by the core from the item id and a UTC timestamp **without colons** (`<item id>-20261207T040000Z.tar.zst`), never from user text. Plan-time checks specific to tar, because GNU tar is lenient: only canonical long options (GNU tar accepts unambiguous abbreviations such as `--checkpoint-ac=...` and bundled short options such as `-cf`, which a string allow-list would miss), `--exclude=` only with a value, `-f` exactly once and exactly the generated path (or `-f -` with `stdout_to`), and the source root resolved to a real path at run start and checked against the mapped roots (`source_ok` compares normalised paths only [policy.py:28-34], so a symlinked source root passes today for rsync as well; one fix serves both).
- **Verification step.** After writing, `tar -tf <name>.partial --force-local` (reads the whole archive; slow but honest) or `zstd -t`; a failed verification fails the run and removes the partial file. **A dry run cannot run tar** (tar has no dry-run mode): the dry run mounts the target like a real run (it builds and runs the full plan [runner.py:102]), lists the retention candidates and reports "would write <name>", nothing more.
- **Internal operations.** Rename `.partial` to the final name, delete leftover `*.partial` from earlier crashed runs, and (optionally) retention deletes. These are filesystem writes on the target by the add-on itself, validated by the core. Rules, because the target's contents are untrusted:
  - Names: `^<item id>-\d{8}T\d{6}Z\.tar\.(zst|gz)$` for finished archives, with the item id validated against a strict character set and passed through `re.escape` before it goes into any pattern (ids are hand-editable in the YAML and today only checked for uniqueness [config.py `_check_refs`]). Timestamps are **UTC** (the `Z`), so names sort correctly across daylight-saving changes.
  - The partial file is `<final name>.partial-<random hex>`, created with `O_CREAT | O_EXCL | O_NOFOLLOW`. A predictable partial name would let anyone who can write to the target plant a symlink there and have the add-on write or delete outside the mount. `lstat` and refuse anything unexpected in the item folder.
  - Rename and unlink go through an opened directory descriptor (`dir_fd`), after checking that the folder's realpath is under the mount point; never by joining strings and following links.
  - A **manifest** of archives this install wrote (name, size, run id, verified or not) lives in the run history or `/data`; retention considers only names that are in the manifest and match the pattern. A name pattern alone also matches a file someone copied there, or the archives of a deleted-then-recreated item with the same id.
  - Represent these in the plan as explicit step kinds shown in the preview ("rename ...", "delete archives beyond the newest N"), not as argv, so nothing about them is hidden. Alternative considered: add `mv` and `rm` to the allow-list. Rejected: general programs with many options, to do three tightly scoped things. This needs the same step-role refactor as R2 (the runner must stop inferring "last step is umount"), plus a per-role exit-code mapping, and the delete step must fill `run.deleted`.
- **Results.** tar exit 0 = Success; **exit 1 = Warning** ("archive written, but files changed while it was read"); exit 2 or the compressor's code = Failure; a verification failure = Failure. Live databases are called out in DOCS (copy HA's own backups instead).
- **Free space.** The first cut has only the existing `min_free_bytes` check; an out-of-space failure leaves a `.partial`, which the next run removes. A size estimate (for example from an rsync `--dry-run --stats` over the same source) is a possible improvement, not a first-cut requirement.
- **Filesystem rule.** An `archive` item on a `vfat` target is refused at plan time (4 GiB per file), with a message that names exFAT or ext4 instead. The plan-time rule is not enough: `Target.filesystem` may be `auto` [models.py:171] and shares have no filesystem field, so the type must also check at run time (the drive's `blkid` TYPE is already read for drives [plans.py:23-39]) and map a file-too-large write error (EFBIG) to a readable failure that removes the partial file.
- **Retention (opt-in; not in the first cut, because latest only replaces the single archive: second answer).** "Keep the newest N archives", off by default, enabled with the same hold-to-confirm used for Delete today. Runs only when the new archive verified, never when the run failed or ended with a Failure, always keeps at least one, deletes oldest first, only manifest-listed names matching the pattern above. **What the user can see before a run is the rule, not the list:** the folder's content is known only after the target is mounted, which happens in the run, not in the plan preview. The dry run mounts and logs the exact list ("would delete: ..."), and the real run logs the same list before it deletes; the preview says which rule applies. (An earlier version of this document promised the preview would list the files; that cannot be built without mounting.) Whether retention is a new Item field (`keep`) or reuses `delete`: `delete` today means mirror-delete for rsync items, with its preflight guard and overlap rule [CHANGELOG 0.5.0], so reusing it conflates two risks; my call is a separate field. Without retention the target fills up and the run fails loudly at the `min_free_bytes` check, which is a safe failure. An item that is deleted leaves its archives and any stale `.partial-*` file behind; DOCS says so.
- **Overlap.** `footprint()` must treat the item folder as the destination of an `archive` item and mark it as deleting only when retention is on [overlap.py:35-47].
- **Type contract.** TYPES_AUTHORING.md says "Only rsync and find may run" and `contract: 1`. `archive` is built-in only; user types do not get tar. If that ever changes it is a new contract section with its own examples and tests.
- **UI.** Item editor: type card "Archive" with format (tar.zst; tar.gz if DA2 asks), a retention switch with hold-to-enable and a number, a note about live databases and about media; Plan preview: archive name pattern, verify and rename steps, what retention would delete; English and Dutch strings.

### 5.3 zip

Add only if DA2 says Windows-native opening of a single archive matters. It needs `zip` and `unzip` (about the same weight as tar), a second policy (`-TT`, `-T`, `-m`, `-b`, `-lf`, `-la` forbidden), Zip64 and Unicode build options verified **[UNVERIFIED]**, and symlinks only with `-y`. It stores per-file compression (random access) rather than solid compression. tar keeps Unix metadata more faithfully. My call: tar.zst first, zip never unless asked.

### 5.4 Composition with R2 and restore

- **R2:** an archive cannot be streamed into rclone without a pipe, and there is no spare disk to stage it on [inference]. A pipeline step (two argv joined by a pipe the add-on itself creates, still no shell, both validated) is possible later, with the 48 GiB `rcat` cap lifted by `chunk_size`; out of scope now.
- **Restore:** extracting an archive (`tar -x`) writes files; it needs its own restore policy (no `-P`, no absolute names, a fixed empty destination). That is a restore-analysis extension (L2 for archives), not part of this feature.

## 6. Risks and open technical questions

| # | Risk | Evidence | Handling |
|---|---|---|---|
| 1 | Colon in archive name read as remote host | [src: tar man page] | `--force-local` mandatory plus generated colon-free names; policy test for both |
| 2 | An allowed option runs a program | [src: tar manual] | Default-deny allow-list; test table of refused options including `--checkpoint-action` without `--checkpoint` |
| 3 | BusyBox tar receives GNU options | [src: BusyBox doc] | Start-up self-check; type becomes `type_broken` |
| 4 | Partial or unverified archive kept | [src: zip man page: temp file only on update; tar undocumented] | `.partial` then verify then rename; spike S6 kills tar mid-write |
| 5 | tar exit 1 on live files | [src] | Warning, not Success |
| 6 | Retention deletes the wrong file | prior art lesson | Name pattern, only after verify, never the last, opt-in, preview |
| 7 | FAT32 4 GiB | [src: Microsoft] | Refuse `vfat` for the type |
| 8 | Full archives every night wear a USB stick and take long | arithmetic | DOCS and preview guidance; not for Immich |
| 9 | Out of space mid-archive | [code runner.py:168-174] | `min_free_bytes`, `.partial` cleanup; optional estimate later |
| 10 | Image growth | **[UNVERIFIED]** sizes | Measure in spike S5 |
| 11 | Does `-a`/format/xattr behaviour differ in Alpine's tar | **[UNVERIFIED]** | Spike S5: run the exact argv on Alpine 3.24 amd64 and aarch64, compare with the documented behaviour |
| 12 | Symlink planted at a predictable `.partial` name (or the item folder itself) on an untrusted target makes the add-on write or delete outside the mount | section 5.2, [code system.py:33 plain `open`] | Random partial suffix, `O_EXCL|O_NOFOLLOW`, `dir_fd` operations after a realpath check, `lstat` refuse |
| 13 | Item id used in a name pattern or a path | [code config.py `_check_refs`: unique and non-empty only] | Strict id charset at plan time and `re.escape` in patterns |
| 14 | Retention deletes an archive it did not write | pattern-only matching | Manifest of written archives |
| 15 | vfat reached through `auto` or a share | [models.py:171] | Run-time filesystem check and EFBIG mapping |

## 7. Phasing (if approved)

- **A-0 prerequisite:** explicit step roles and internal step kinds in the plan and runner (shared with R2-0). No behaviour change; existing tests unchanged.
- **A-1:** `compress` item option (tar.zst), tar policy, GNU self-check, verify, rename, partial cleanup, exit mapping, `vfat` refusal, overlap (retention is later: latest only), UI, DOCS, FakeExec tar simulation, policy and runner tests, spikes **S5** (Alpine 3.24, both architectures: GNU tar first in `PATH`, `--zstd`, option behaviour, image size) and **S6** (interrupt, out-of-space, exit codes on a changing file).
- **A-2 (only if wanted):** zip; `--link-dest` snapshots as a different feature.
- **Not planned:** archives on object storage, incremental tar, encryption.

Test strategy: policy tables (accepted and refused argv, colon names, every forbidden option above), plan tests, runner tests with a recording fake (exit 0, 1, 2, compressor failure, verification failure, partial removed, retention only after verification, never the last archive, never a foreign file), a property test on the retention name pattern, a vfat refusal test.

## 8. Decisions needed from the product owner

- **DA1. Answered:** space saving, latest only, available on any item (second answer). The plan preview says when the data will not shrink.
- **DA2.** Format: tar.zst (my recommendation), tar.gz (compatibility), or also zip?
- **DA3. Answered:** none in the first cut (latest only replaces the single archive); "keep N" is a later option.
- **DA4. Answered:** any item (second answer). The preview warns where the saving is about zero.
- **DA5.** Do you want hard-link snapshots (`--link-dest`) considered as the version feature instead of archives? They keep plain folders and cost no extra space for unchanged files, but need ext4/NTFS-class targets.
- **DA6.** Encryption: none now (HA's own backups are encrypted by default), or required before archives of `/homeassistant` are allowed?
- **DA7. Answered:** its own 0.x version (0.7.0) before the 1.0 final check.
- **DA9 (new, from the OpenSpec change `add-archive-output`).** "Any item" is narrowed in the first cut to the built-in `rsync` type without `delete`: Immich Recent needs a file list that tar's policy forbids, and Immich and user types do more than copy a folder. Acceptable?
- **DA8.** Stay with mirrors plus archives, or look at adopting a deduplicating tool (restic, borg, Kopia) for the "compact, restore points, off-site" combination? My call: stay, because the existing engine and policy are what the product is built on; the question is raised only because the three answers add up to what those tools do.

## Sources opened on 2026-12-07 (keys as used by the research)

GNU tar manual (All-Options, checkpoints, files, Synopsis) and the GNU tar 1.35 man page (manpages.debian.org); tar 1.31 announcement (info-gnu 2019-01); BusyBox documentation; Alpine package pages (edge, x86_64) for tar, gzip, zstd, xz, pigz, zip, unzip; Microsoft filesystem functionality comparison and "zip and unzip files" support page; kernel docs for vfat, ntfs3, ext4; Info-ZIP man page (manpages.debian.org); zstd man page (GitHub); rclone copyto, rcat and s3 pages; Cloudflare R2 limits, pricing and upload-objects pages; Home Assistant backups documentation; restic, borg, Kopia and Duplicati documentation; the Samba Backup and Google Drive Backup add-on READMEs. www.gnu.org stopped answering mid-research, so most tar option facts come from the Debian man page for tar 1.35 and the two GNU manual pages that loaded. Alpine v3.24 may ship a different tar version than 1.35 **[UNVERIFIED]**; S5 runs the exact argv on the image's tar.

## Review round (2026-12-07)

An independent adversarial review read this document against the code. Its code citations were checked and held. Folded in above: the `stdout_to` alternative and the `--zstd` subprocess, the corrected policy and exit-code statements, two blockers (the preview cannot list the retention deletions because the target is not mounted at preview time; predictable `.partial` names are a symlink-planting risk on an untrusted target), item-id validation and `re.escape`, a manifest of written archives, UTC names, tar-specific plan checks (canonical options, `-f` exactly once), run-start source realpath, step roles with per-role exit mapping and `run.deleted`, vfat refusal through `auto` and shares, the dry-run limit, stale partial files, and risks 12 to 15. Open: whether retention is a new field or reuses `delete` (my call: a new field), and the compression figures for a real SQLite file.
