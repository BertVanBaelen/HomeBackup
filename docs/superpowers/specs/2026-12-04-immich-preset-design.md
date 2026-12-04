# Immich preset (Phase 0.5): design

Status: draft for approval. Design only: no code, no implementation plan. OpenSpec change: `add-immich-type`. Roadmap: `docs/ROADMAP.md`, phase 5 (0.5.0).

## 1. Intent

HomeBackup copies Immich's data to a USB drive or network share, in the order Immich's own documentation recommends (database first, files second), without the user having to know Immich's folder layout. The user picks the Immich media folder and a mode; HomeBackup builds the right rsync commands.

The user picks Immich's **`UPLOAD_LOCATION`** (the folder the Immich server stores media in; the setting from Immich's `.env` / compose file, as the add-on sees it, e.g. `/media/immich`). The item's existing `source` field holds it. The editor, Plan preview and DOCS.md call it "the Immich media folder (Immich's `UPLOAD_LOCATION`)".

Two modes (already present in the editor and the `Item` model as `immich_mode`):
- **Full**: everything in `UPLOAD_LOCATION`, mirrored.
- **Recent**: the database dumps and profile pictures in full, but of the media only files changed within a window (`window` + `window_unit`, months or days). A cheap daily run for a large library, with an occasional Full run to catch up.

## 2. What exists today (verified)

Base of this design: `main` (0.3.3). Phase 0.4 is finished in the sibling branch `bert-vanbaelen-phase-04-scheduling-hooks` (commit `608d2ba`, not merged yet). Reviewed for dependencies, see section 11.

Repo (main, confirmed in the worktree):
- `Item` already has `immich_mode` (`recent`/`full`), `window`, `window_unit` (`months`/`days`), `include_thumbs` (default false) and `delete`. There is **no** `include_encoded_video`. The editor already shows mode cards, window + unit, and one checkbox "Also copy thumbnails and encoded video" (off by default; hint "Immich can rebuild these").
- `plans.load_types` loads every folder that has `type.json` + `plan.py`; only `types/rsync/` ships today. A plan type exposes `steps(item: dict, ctx: dict) -> list[dict]` (`ctx` = `mount`, `rsync_flags`, `dry_run`); each step is `{title, why, argv}` with an argv list.
- `build_plan` puts core steps (find device, mount, `df` free-space check) before and `umount` after the type's steps. It rejects any program outside `ALLOWED = (mount, umount, blkid, df, rsync, find)` and any rsync whose last argument is not under the target's mount point.
- `Runner.execute` runs each step as its own process (`real_exec`, never a shell), line-decodes output, skips the rest after a failure, always unmounts, maps rsync exits 23/24 to Warning, sums files/bytes over all rsync steps, and fills a `{device}` placeholder from the `blkid` step's output. There is **no** way to feed one step's output to the next, apart from that `{device}` case.
- The image installs GNU `findutils` and `rsync` (Dockerfile), so GNU `find -newermt`/`-print0` and modern rsync options are available. Sources are mapped read-only (`/media`, `/share`, ...).
- `ItemCheck.folders` (`[{path, tag: full|window|skipped}]`) and the UI for it exist, but `Store.check_item` returns one hard-coded `full` entry.
- `immich` is not a loaded type today, so existing Immich items show `type_not_installed`.
- Target `rsync_flags` are free text, e.g. `-rt --no-perms --no-owner --no-group --modify-window=2` (exFAT preset) or `-a`.

Immich documentation (docs.immich.app, "Backup and Restore", "System Integrity", read 2026-12-04):
- Immich creates database dumps automatically in `UPLOAD_LOCATION/backups` (default: keep the last 14, daily at 02:00; the admin can change this). Retention is Immich's.
- `UPLOAD_LOCATION` holds `backups`, `encoded-video`, `library`, `profile`, `thumbs`, `upload`.
- Original photos/videos: `upload/<userID>` with the storage template off (default on new installs), or `library/<userID or storage label>` with it on (new mobile uploads are staged in `upload/<userID>` and moved to `library`). Only `library`, `upload` and `profile` are critical; `thumbs/<userID>` and `encoded-video/<userID>` are regenerable by re-running jobs.
- Recommended order: back up the **database first, files second**; the worst case is then files the database does not know about. Stopping the Immich server during the copy avoids even that.

**Assumptions to validate before relying on them** (not stated verbatim in the docs, or version-dependent):
1. The exact name of dump files (so far assumed `*.sql.gz`) is irrelevant: the design copies the whole `backups/` folder.
2. The `library/` sub-folder name is the storage label or user id, as documented; the design does not depend on it.
3. Whether Immich sets a file's modification time to the original file's modified time (rather than the upload time) when it stores an asset. This decides how "Recent" behaves for old photos uploaded late, see 7.1.
4. Whether `.immich` marker files exist in each folder and whether restore needs them. The demo data in `store.py` includes `upload/.immich`, but that is HomeBackup's own sample data, not documentation.
5. `rsync` exit code 23 for a missing source folder, and `find -newermt` accepting an ISO timestamp with a UTC offset, on the image's Alpine versions.

## 3. Goals, non-goals, anti-goals

**Goals**
- G1. An Immich item can be created, previewed, dry-run, run by hand and scheduled (0.4 scheduler) like any item, with one built-in type `immich`.
- G2. Database dumps are always copied **before** any media, and every retained dump is copied. Immich controls how many exist.
- G3. Recent mode selects files by **filesystem modification time** within the window and keeps the per-user relative paths intact on the target.
- G4. No shell, ever. Every command stays an argv from the allow-list, and the mount, free-space and unmount safeguards and the "rsync writes only inside the target" guard stay shared and unchanged.
- G5. The preview shows exactly what will happen, including which folders are full, windowed or skipped.
- G6. Existing items and config files keep working.

**Non-goals**
- Stopping or pausing the Immich server, or talking to Immich's API or Docker (not possible from an add-on; Immich may run on another machine). The doc and DOCS.md recommend scheduling the item after Immich's own dump time (02:00 by default), and say what is and is not guaranteed.
- Backing up Postgres directly (`DB_DATA_LOCATION`), creating dumps, or restoring. Restore is a manual rsync back plus Immich's own restore.
- Windowing by Immich capture-date metadata (EXIF date). Only mtime.
- Deleting from the target in Recent mode (see 6.3).
- Verifying the copy (checksums), versioned/incremental snapshots.
- User types (folder loading, Refresh, `TYPES_AUTHORING.md`) and the broader overlap check: the other 0.5 roadmap items. They are separate changes; this design only fixes the contract they will document (see 6.2, 6.4).

**Anti-goals** (the feature fails even if it "works")
- A Recent run that puts media on the target before the dumps, or that continues silently after the dump copy failed.
- A Recent run that flattens `library/<user>/...` or loses the user folder, so two users' files collide.
- A path from `find` output being trusted blindly (path outside the source, `..`, absolute paths).
- Any new way to run arbitrary programs or write outside the target (`find -exec`, `-delete`, `-fprint`).
- A Full run with `delete` silently wiping the target because the source was the wrong folder or empty.
- Hard-coding more Immich layout than the docs state.

## 4. Constraints

- Shell execution is prohibited. One argv per step, `ALLOWED` list, secrets redacted in displayed argv.
- The runner runs steps independently; dataflow between steps must be explicit and narrow.
- API returns message codes with params, not English text; every new string has an `en` and `nl` entry.
- No new runtime dependency (stdlib only for date arithmetic).
- One run at a time add-on wide; Immich writes to its folders while we copy (dump timing, files appearing/vanishing).
- exFAT/vfat targets: modification times have 2-second resolution (target flags already carry `--modify-window=2`).
- Large libraries (hundreds of thousands of files): the file list must be streamed, not built as a huge argv or held in memory twice, and the preview must not walk the library.

## 5. Approaches

The hard part is Recent mode: rsync has no "modified in the last N days" filter, so a list of files has to come from `find`, and `find` and `rsync` are separate steps.

- **A. Runner captures a step's `find` output into a validated file that a later rsync reads with `--files-from` (chosen).** A step may declare `capture`; the runner writes the step's stdout straight to a per-run file, validates and rewrites the paths, and substitutes the file path for a placeholder in a later rsync step. It generalises the existing `{device}` mechanism, keeps every process an argv, keeps the guards in `build_plan`, and works for dry runs. Cost: a small, well-tested runner/exec change.
- **B. `find ... -exec rsync ... {} +`.** No dataflow needed. Rejected: it hides rsync inside `find`, so the allow-list check, the "destination inside the target" guard and the progress/stats parsing do not see it; rsync is invoked in batches (progress and exit-code handling break); and it would legitimise `-exec` for every type, i.e. a shell-equivalent door.
- **C. Walk and filter the tree in Python (in `plan.py` or the runner) and write the list.** Rejected: the preview would walk the entire library every time, arbitrary Python walking moves logic away from "a type returns argv", and it makes `find` in the allow-list pointless. It would also be a second file-selection implementation to test.
- **D. rsync filters only.** Not possible: rsync cannot select by modification-time window.
- **E. Mirror Full each time and call it Recent.** Defeats the purpose (a large library is the reason for Recent).

Chosen: **A**, with Recent as "everything except what is handled separately, filtered by mtime". The list-file mechanism is generic (any type can use it), but 0.5 only uses it for Immich.

## 6. Design

### 6.1 Item settings

No new field. Existing fields and rules for `type == "immich"`:

| Field | Rule |
|---|---|
| `source` | Immich's `UPLOAD_LOCATION` as seen by the add-on. |
| `immich_mode` | `recent` or `full`. Missing is treated as `recent`, the editor's default. |
| `window`, `window_unit` | Recent only. `window >= 1`; unit `months` or `days`. Missing defaults to 2 months (the editor default). |
| `include_thumbs` | One switch for **both** `thumbs/` and `encoded-video/` (see 10.1). Default false. |
| `delete` | Full only. In Recent it is refused (6.3). |

Type-specific validation happens in the type (so user types can do the same): invalid settings produce a plan error with a message code (e.g. `immich_window_invalid`, `immich_delete_in_recent`), shown by Plan preview, the editor checks and the run. Whether this is a typed exception from `plan.py` or a returned error object is a builder decision (section 10.3); the visible behaviour is fixed.

### 6.2 Plan shape

`$SRC` is `item.source` without a trailing slash, `$DST` is `<mount>/<target_path>`. `$RSYNC` = the target's `rsync_flags` + `--info=progress2 --outbuf=L --stats --mkpath` (+ `--dry-run` on a dry run), like Generic rsync.

**Full**
1. *DB dumps* (before anything else): `rsync $RSYNC [--delete] $SRC/backups/ $DST/backups/`.
2. *Everything else*: `rsync $RSYNC [--delete] --exclude=/backups/ [--exclude=/thumbs/ --exclude=/encoded-video/] $SRC/ $DST/`. The thumbs/encoded-video excludes apply when `include_thumbs` is false. The excluded folders are not deleted on the target (rsync protects excluded paths without `--delete-excluded`), so turning thumbs off later leaves earlier copies alone.

**Recent**
1. *DB dumps*: as Full step 1, but never `--delete`.
2. *Profile pictures*: `rsync $RSYNC --ignore-missing-args $SRC/profile/ $DST/profile/` (always full; small, and an avatar's mtime may be old).
3. *List recent files*: `find $SRC ( -path $SRC/backups -o -path $SRC/profile [-o -path $SRC/thumbs -o -path $SRC/encoded-video] ) -prune -o -type f -newermt <cutoff> -print0`, with `capture: {name: "recent", root: $SRC}`. The bracketed prunes apply when `include_thumbs` is false. All remaining files under the root are candidates, in any folder (so it covers `upload/<user>` as well as `library/<user>`, whichever the Immich install uses, and does not depend on layout knowledge beyond the folders the docs name). A missing folder is simply absent.
4. *Copy the list*: `rsync $RSYNC --relative --from0 --files-from {file:recent} $SRC/ $DST/`.

The cutoff is computed from the store clock (HA time zone) when the plan is built, which for a run is at its start (so a catch-up run uses the real run time, not the missed slot): the local midnight `window` days, or `window` calendar months (day clamped, e.g. 31 March - 1 month = 28/29 Feb), before today, passed as an ISO-8601 timestamp with offset. Midnight rounding gives a daily schedule a little overlap instead of a gap; rsync's own quick check skips files already on the target. `ctx` therefore gains `now` (tz-aware) from the store clock; this is the only new `ctx` key.

Per-user paths: the captured list holds paths **relative to `$SRC`** (`library/<user>/2026/11/IMG.HEIC`, `upload/<user>/...`). With `--files-from` (which implies `--relative`) and source `$SRC/`, rsync recreates exactly that structure under `$DST/`, so the target has the same layout as `UPLOAD_LOCATION` and can be copied straight back for a restore. `find` only lists files (`-type f`), so recursion in the user's flags (`-r`, `-a`) cannot pull in anything that is not listed. Symlinks are not followed or listed (Immich's own stores do not use them; external libraries are outside `UPLOAD_LOCATION` and out of scope).

Order guarantee: steps run strictly in plan order and a failure skips every later step, so the media can never be copied after a failed dump copy (see 6.5 for the partial case). The type returns the steps in this order and a test asserts it for both modes.

### 6.3 Why Recent never deletes

`rsync --delete` with `--files-from` is not valid without recursion, and even where it works it would delete every older file on the target, which is the opposite of "recent". So `delete` is refused in Recent (plan error `immich_delete_in_recent`, shown in the editor checks) and the editor disables the cleanup switch in Recent. A consequence: target dumps are not pruned in Recent runs, so the target accumulates dumps Immich has since rotated out. Full + delete mirrors Immich's retention. Accepted and documented.

### 6.4 The find-to-rsync mechanism (contract)

A type step may carry `capture` (a dict, not part of argv):

```
{"title": ..., "why": ..., "argv": ["find", ...],
 "capture": {"name": "recent", "root": "/media/immich"}}
```
and a later **rsync** step may use the argument `{file:recent}` (whole argument, same style as `{device}`; rsync takes `--files-from FILE` as two arguments).

Build time (`build_plan`) rules, all violations are plan errors and nothing runs:
- `capture` only on a `find` step; the name is used by a later rsync step, at most once, after the capturing step; a `{file:name}` placeholder only as the argument following `--files-from` of an `rsync` step.
- Every `find` argv, with or without capture, is checked: the start paths must be under the item's `source`, and any of `-exec`, `-execdir`, `-ok`, `-okdir`, `-delete`, `-fprint`, `-fprint0`, `-fprintf`, `-fls` is refused. `find` is on `ALLOWED` today without such a check; with user types arriving in 0.5, `find -exec` would otherwise be a shell by another name. This is a deliberate small hardening that belongs to this change.
- The capture `root` must equal the item's `source`.

Run time (`Runner` + `exec`):
- The exec layer gets an optional `stdout_to` (a path) for such a step: the program's stdout goes to that file as raw bytes, its stderr is still read line by line into the log. (Today stdout and stderr are merged and decoded line by line, which is wrong for NUL-separated names and for file names with newlines.) `FakeExec` supports the same so demo mode and tests work.
- The file lives in a per-run directory under `/data/tmp/<run id>/`, created at the step, removed in `finally` (also on cancel/failure).
- After the step the runner streams the raw list once, in Python: splits on NUL, requires each entry to start with `root + "/"`, strips that prefix, rejects empty entries, entries containing a `..` path component, or still absolute, and writes the cleaned, still NUL-separated list next to it. A rejected entry fails the run (`capture_invalid_path`): the list is never trusted because it came from our own `find`.
- Then the number of selected files is logged and stored as the step's output line ("N files selected") instead of the (huge) raw output. The cleaned file replaces `{file:recent}` in the later argv; the argv displayed in the log and Plan preview keeps the placeholder.
- A step that references a name whose capture did not run or failed is skipped, as everything after a failure already is.
- Dry run: the `find` step is read-only, so it runs normally, and the rsync is `--dry-run`. A dry run therefore shows the real selection.

An empty list is fine: rsync with an empty `--files-from` copies nothing and exits 0.

### 6.5 Failure behaviour

| Situation | Result |
|---|---|
| Source folder has none of the six documented folders (wrong folder picked, share not mounted, empty) | Plan error `immich_root_invalid`; nothing mounts or copies. Protects Full + `delete`. The type checks the folder when it builds the plan (read-only look at the source). |
| Invalid mode/window, or `delete` in Recent | Plan error with a specific code, before mounting. |
| `backups/` missing or unreadable | The dump rsync exits 23, so the run ends as Warning (existing rule) and continues with the media; the Plan preview/editor also warns `immich_no_dumps` (new check message). The result is never Success: the backup has no database. |
| Dump copy fails (rsync other than 0/23/24, e.g. disk full) | Run Failed; every later step, so all media, is skipped; target unmounted. |
| Dump copy partial (23/24) | Continue with media; run ends Warning. |
| `find` exits 1 (typically a file or folder vanished, or one unreadable) | Warning `list_partial`; the rsync step runs on the partial list. Any other exit code: Failed `list_failed`, no rsync. (A call, see 10.2.) |
| Invalid path in the captured list | Failed `capture_invalid_path`. |
| `profile/` missing | Ignored (`--ignore-missing-args`); not an error. |
| Not enough free space | Existing `df` check fails the run before any copy. Free space compares against the whole target, not against what Recent will copy (unchanged from Generic). |
| Cancel | `find`/rsync terminated as today, target unmounted, temp files removed. |
| Hook (0.4) | Called with the sums over all rsync steps; unchanged. |

### 6.6 Editor, preview and check

- `ItemCheck.folders` is produced by the type through an optional `plan.py` function `folders(item, ctx) -> [{path, tag}]` (read-only look at the source's top level). For Immich: `backups`, `profile` = `full`; `thumbs`, `encoded-video` = `skipped` unless `include_thumbs`; everything else = `window` in Recent, `full` in Full. The Generic type keeps its single `full` entry. This reuses the UI and tag translations that already exist.
- Checks added: `immich_root_invalid` (error), `immich_no_dumps` (warning), `immich_delete_in_recent` (error).
- The editor's mode hint currently says "uploads are always copied in full, only the library is limited to the window". That is wrong for the default Immich layout (originals are in `upload/<userID>`), so the text changes to: dumps and profile pictures are always copied in full, the rest is limited to the window. The source field's label/hint for Immich says it is Immich's `UPLOAD_LOCATION`.
- New step/why/message codes in `en` and `nl`: Immich step titles (dumps, profile, list recent files, copy recent files, copy media), `list_failed`, `list_partial`, `capture_invalid_path`, and the check messages above. Plan preview shows the find step with its cutoff and the placeholder.
- Dry run on Recent shows how many files would be selected and copied.

## 7. Behaviour to be aware of (documented in DOCS.md)

### 7.1 mtime is not "uploaded on"
Recent uses filesystem mtime, as decided. If Immich stores an asset with the original file's modified time (assumption 3), a photo taken last year and uploaded today has an old mtime and is **not** in the window, and a later Recent run will not catch it either. Mitigations: a scheduled Full run (the editor can be used with two items on the same target, e.g. daily Recent and monthly Full), or the optional ctime variant in 9.3. The documentation says this plainly; whether the assumption is true is validated during build (10.4).

### 7.2 Consistency with a running Immich
Dumps are copied first. A dump created after step 1 (e.g. during a long media copy) is picked up next run. Files uploaded during the run may be missing from the list or appear while copying; the next run catches them (their mtime is recent). Restoring is database dump + files; extra files unknown to the dump are the documented worst case.

## 8. Tests

Backend (pytest, existing style, `FakeExec`, no root):
- Plan shape: Full and Recent argv exactly as in 6.2 for each combination of `include_thumbs` and `delete`; **dump step is first**, media after, in both modes; destination under the mount; no shell programs; Recent never has `--delete`.
- Window maths: days and months (month-end clamp, DST day, HA time zone), midnight rounding, `now` injected.
- Plan errors: invalid window/unit, `delete` in Recent, root with none of the six folders (tmp dir).
- `build_plan` guards: `find` with `-exec`/`-delete`/`-fprint*`, start path outside the source, placeholder misuse (unknown name, used before capture, in a non-rsync step, not after `--files-from`).
- Capture: runner validates and strips the prefix; rejects `..`, absolute and foreign-prefix entries; handles file names with spaces, newlines and non-UTF-8 bytes; empty list; large list streamed (e.g. 200k entries) without holding it twice; temp dir removed after success, failure and cancel; `FakeExec` writes the capture file.
- Real-tool test (marked, runs only where GNU find/rsync exist): a temp tree `library/u1/..`, `upload/u2/..`, `backups/`, `profile/`, `thumbs/` with set mtimes; run the generated find + files-from rsync; assert the target contains only windowed files **with** their `uN/` folders, dumps and profile in full, thumbs absent, and that two users' same-named files stay separate. Also asserts rsync exit 23 for a missing `backups/` and `--ignore-missing-args` for `profile/`.
- Runner: dump failure skips media; dump 23 continues and ends Warning; `find` exit 1 -> Warning, other -> Failed; totals/hook variables sum over both rsync steps.
- Check/preview API: `folders` tags, check messages.

Frontend (vitest): mode hint text, delete switch disabled in Recent, folder tags rendering for Immich, `en`/`nl` key parity.

## 9. Proposals for your review (not confirmed choices)

### 9.1 Thumbnails and encoded video: one switch, off (smallest sensible)
Keep the existing single `include_thumbs` boolean, default **false**, meaning "also copy `thumbs/` and `encoded-video/`"; do not add `include_encoded_video`. Reason: the editor already shows one combined checkbox with that label; the Immich docs treat both as regenerable generated content (restore needs re-running jobs); no config migration. Alternative: a second boolean `include_encoded_video` (default false) for people who want the transcoded videos but not thumbnails. Costs one field, one editor checkbox and a config/schema change; recommended only if you want separate control. In Recent, when on, these folders are windowed like the media.

### 9.2 The window applies to all media folders, not only `library`
The current editor text and the roadmap suggest only `library` is windowed. With the storage template off (Immich's default) originals live in `upload/<userID>`, and `library` may not exist, so a library-only window would make Recent a full copy. The design therefore windows everything except `backups` and `profile`. Please confirm.

### 9.3 Optional later: ctime instead of mtime
`find -newerct` (inode change time) catches "arrived on this server recently" even when the asset keeps an old mtime (7.1). Not proposed for 0.5, since you chose mtime; it is a one-argument change if 7.1 turns out to matter. Side effect: storage-template migrations or chmods touch ctime and widen the selection.

### 9.4 Small calls I made
- Missing `backups/` gives a Warning (not a failure); media still copies.
- `find` exit 1 gives a Warning with the partial list.
- Refuse a source that has none of the six folders (read-only look at plan time).
- Hardening of `find` arguments for all types (6.4).
- `delete` refused in Recent.

### 9.5 Reading order for this section
Decisions assumed by sections 6, 8 and 11 until you say otherwise: **9.1 accepted** (single `include_thumbs`, default off, no schema change) and **9.2 accepted** (window covers everything except `backups` and `profile`). **mtime stays** as you decided; a build-time finding that Immich preserves original mtimes (7.1) would come back to you before any switch to ctime (9.3), not be decided by the builder. If you reject 9.1, add one field, one editor checkbox, a schema change and the "no config change" statement in 11 no longer holds. If you reject 9.2, the `find` argv, folder tags and tests in 6.2, 6.6 and 8 change.

### 9.6 Filesystem access of the type (my call)
Plan preview and the editor check only **build** the plan; nothing runs `find` there. Only a real or dry run executes `find`. `immich_root_invalid` and the `folders()` tags need a read-only look at the source's top-level directory names. That look goes through the same source-path mapping the browse API already uses (so demo mode resolves `/media/immich` to `data/fs/immich`), passed to the type as `ctx.list_dir(path)`; the type never touches the filesystem directly. If the source cannot be listed (unmounted or missing), the check reports the existing source-missing message instead of `immich_root_invalid`, and the plan still builds.

## 10. Left to the builder

1. Exact UI wording and Dutch translations; the exact step/why codes.
2. Whether `find` exit 1 should be Warning or Failed once seen on a busy real install (default in 6.5 is Warning).
3. How a type reports a plan error with a code (exception class vs returned object) and how the editor surfaces it on save; whether `immich_root_invalid` is only checked at build time (default) or also by the editor's checks.
4. Validate the assumptions in section 2 on a real or fixture Immich folder, and amend DOCS.md and the 7.1 text.
5. Where the capture/placeholder code lives (runner vs a small helper) and the temp folder name; keep one process per step and no shell.
6. Config.yaml/FastAPI version bump to 0.5.0, CHANGELOG and DOCS.md entries (including how to restore).
7. The demo/fixture items (`immich-full-monthly`, `immich-recent`) keep their shape; the demo executor must produce a believable find/rsync sequence.

## 11. Migration and compatibility; dependencies on 0.4

- Config schema unchanged. Existing items of type `immich` become valid when the type loads; missing `immich_mode`/`window` fall back to the editor defaults; nothing is rewritten. An existing Recent item with `delete: true` (the editor allows it) shows `immich_delete_in_recent` and does not run until changed; Full items keep `delete`.
- `ctx` gains `now`; Generic rsync ignores it. The `Step` model gains no required field (`capture` is consumed by the runner; it is not shown as an argument). `Exec` gains an optional keyword; existing callers unchanged.
- The first Full run to a target that holds earlier manual copies simply updates them. Recent after Full needs no state.
- **Phase 0.4 (commit `608d2ba`, unmerged)** touches `runner.py` (a post-run `_hook`), `models.py` (script id validation), `store.py` (`call_script`, `scheduler_enabled`, `hook_for`), `main.py` (scheduler in lifespan, version 0.4.0), `ha.py`, `scheduler.py`. It does not change plans, `build_plan`, types or `_step`, so this design applies on top of it. Dependencies and assumptions: (a) 0.5 builds on 0.4 merged first; the plan should be made against the merged 0.4 base, or stacked on `608d2ba` if 0.4 is not yet merged (otherwise `runner.py`/`store.py`/`main.py` conflict on constructor args and the lifespan); (b) the cutoff is taken from the store clock at run start, so a scheduler catch-up run uses its real start time; (c) the scheduler's "reference = last run's start" and the single FIFO queue are unaffected; one Immich item = one queue entry covering all steps; (d) hook variables `files`/`bytes`/`deleted` are already sums over rsync steps and `exit_code` is the last rsync's: with two or three rsync steps `exit_code` is the last step's, a documented quirk; (e) dry-run and cancelled runs call no hook (unchanged).

## 12. Later milestones (high level only)

- **0.6**: HA entities per item (last result, last success, next run), retention cleanup, accessibility and translation review. Possible follow-up: expose Immich-specific facts (dumps copied, files selected) as entity attributes.
- **1.0**: multi-arch release, DOCS and screenshots, config upgrade path. Restore guidance for Immich belongs in the final DOCS.
- Remaining 0.5 roadmap items outside this design: user type folders with Refresh, `TYPES_AUTHORING.md` (it should document the `capture` / `{file:name}` contract and the `find` rules above) and the wider overlap check.
