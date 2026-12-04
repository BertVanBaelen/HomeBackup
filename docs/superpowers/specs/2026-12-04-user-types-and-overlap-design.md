# User types, TYPES_AUTHORING.md and overlap check (Phase 0.5): design

Status: draft for approval. Design only: no code, no implementation plan. Roadmap: `docs/ROADMAP.md`, phase 5 (0.5.0), the two items the Immich design leaves out. Companion: `2026-12-04-immich-preset-design.md` (approved, being built on another branch). Proposed OpenSpec changes: `add-user-types` (sections 6 and 7) and `add-overlap-check` (section 8). Both can land in 0.5.0.

**Read first: section 9.1.** Loading a user's `plan.py` runs their code inside a privileged add-on. The design below builds everything that is the same under every trust level, and leaves the trust level itself as your decision. Until you decide, nothing in this design should ship a path that executes user code without the approval step in 6.4.

## 1. Intent

1. A user, or an AI the user asks, adds a new backup type by dropping a folder `<name>/type.json` + `<name>/plan.py` into the add-on's config folder (`/addon_configs/<slug>/types/` on the host, `/config/types/` inside the add-on). It shows up next to Generic rsync and Immich, after pressing Refresh, or reports exactly what is wrong with it.
2. `TYPES_AUTHORING.md` is complete enough that an AI that has only that file can write a working type, and a person can too.
3. When two items write to the same place on a target, HomeBackup says so, says how bad it is (a `delete` run can wipe the other item's files), and does not silently run the destructive combination.

## 2. What exists today (verified)

Base: this branch = Phase 0.4 (`608d2ba`) plus the Immich design commits. Checked in code on 2026-12-04.

**User types**
- `plans.load_types(dirs)` already loads folders that have `type.json` + `plan.py` from `[(path, builtin)]` and imports `plan.py` with `importlib` **in the add-on's own process**. A failure is caught and the type is listed with `error = "<ExceptionName>: <text>"` and no `steps`. `BUILTIN_TYPES` (`homebackup/types/`) holds only `rsync` (`type.json`: id, name, version, description; `plan.py`: `steps(item, ctx)`).
- `Store.refresh_types()`, `GET /api/v1/types` and `POST /api/v1/types/refresh` exist. Settings shows each type (name, id, "Built-in" / "Added by you", error in red) and a Refresh button; the hint says "Add your own type as a folder in types/ next to the config file". The editor shows types as cards, disables a card whose type has an error, and shows a note for non-built-in types.
- **Not wired.** `Store.from_env()` passes no `type_dirs`, so production only ever loads the built-in folder. A user type dropped in `/config/types/` is never seen today. (Demo and tests pass directories explicitly.)
- **Loader gaps** (each is a real way a user type misbehaves today):
  - `out[meta["id"]]` is last-wins: a user folder with `"id": "rsync"` (or `immich`) silently **replaces the built-in**. A failed type is stored under the *folder name*, which can overwrite a working type with that id.
  - No validation of `type.json` (id charset/length, name type, version type). `description` is read by nobody: `BackupType` has no such field, the editor card description comes only from the app's own i18n (`editor.type_desc.<id>`), so a working user type's card has an empty description (a broken one shows its error there).
  - A folder without `type.json` is ignored silently, so a typo (`types.json`, `Plan.py`) gives no feedback.
  - `plan.py` is not checked to define a callable `steps`. Missing `steps` shows as `AttributeError`.
  - `exec_module` can write `__pycache__/` into the user's config folder.
  - `error` is an English Python exception string, which the API rules forbid for anything but raw technical detail (DECISIONS.md: codes with params).
- **User code runs on the event loop.** `Runner.execute` (async) calls `store.plan_for` directly, which calls the type's `steps`. A `plan.py` that loops forever, or just sleeps, freezes the whole add-on: UI, scheduler and any running backup's progress handling. The API's check/plan endpoints are plain `def` (run in FastAPI's thread pool), so only the runner and scheduler path blocks the loop. Python cannot kill a thread, so a timeout in-process cannot fix this.
- Types receive `item` (the full `Item` dump) and `ctx = {mount, rsync_flags (a string), dry_run}` and return steps `{title, why, argv}`. `title`/`why` may be a `{code, params}` dict or a plain string (shown as the `text` message). Everything is checked by `build_plan` after the fact: allow-list `ALLOWED = (mount, umount, blkid, df, rsync, find)` for the first argv word, and the last rsync argument must be under the target's mount point. **That is all.** The allow-list checks the program name only; any option of an allowed program is accepted (e.g. `rsync -e <program>`, `--log-file`, `--backup-dir`, `find -exec`; the last one is closed by the Immich design 6.4, the rsync ones are not).
- A type cannot declare settings of its own. `Item` has fixed fields (`source`, `target_path`, `delete`, `immich_mode`, `window`, `window_unit`, `include_thumbs`, ...), and the editor shows the Immich controls only when `type === 'immich'` (hard-coded in `ItemEditor.tsx`). A user type gets the generic fields only.

**Overlap**
- `Store.check_item` has one check: another item with the **same `target_id` and exactly the same normalised `target_path`** gives a `warning` `overlap`. The editor shows a banner. Not checked: nesting (`Backups/ha` vs `Backups/ha/immich`), items that are disabled, anything at run time, the plan preview, or what a type actually writes.
- The banner text ("If they run at the same time, the later one fails with a conflict. Keep their schedules apart.") is **out of date**: since 0.4 there is one FIFO queue, runs never overlap in time, so nothing "fails with a conflict". The real danger is different (8.1).
- Today's check compares against **all** other items, disabled ones included (`store.py:198-201`); 8.1 changes that.
- **The config file is trusted input today.** `homebackup.yaml` lives in the same writable folder. `Item.source` only has to start with `/` (`models.py`), and a target's `rsync_flags` is free text spliced unchecked into the built-in rsync argv. So anyone who can write the config file can already point an item at `/data` or add `-e <program>`; nothing in the user-types design can be stronger than this until those two are closed (6.6, "closing the config door").
- The editor runs the check about 400 ms after each edit; one `build_plan` per item is cheap, so a plan-derived overlap check is affordable. Plan-building a user type is **not** cheap once user code can be slow (see 9.1, option T2).

**Immich design contracts this design must document and must not contradict** (its §3, 6.2, 6.4, 6.7, 11): `capture` on a `find` step and `{file:name}` after `--files-from` of a later rsync; hardened `find` arguments for all types; optional `folders(item, ctx)` and `preflight(item, ctx)`; `ctx.now`, `ctx.list_dir`, `ctx.first_file`; step flag `guard`; the runner's pre-mount preflight call, result floor (Warning) and `Exec` `stdout_to`.

## 3. Goals, non-goals, anti-goals

**Goals**
- G1. A valid user type appears after Refresh and can be used by an item exactly like a built-in one (create, preview, dry run, run, schedule, hooks). A broken one is listed with a specific, translated reason and cannot be picked.
- G2. A user type can never replace a built-in, never take another type's place, and never take the add-on down by crashing at import or in `steps`.
- G3. `TYPES_AUTHORING.md` describes the *real* contract: what is passed in, what may come out, what is allowed, what is refused, with examples that the test-suite actually loads.
- G4. The same guards protect the user's data for built-in and user types: rsync writes only inside the target; no shell; sources stay read-only.
- G5. The overlap check compares what the items will actually write (their plans), so a user type that writes somewhere other than `target_path` is still covered; it distinguishes harmless from destructive.
- G6. The user decides, knowingly, whether user code runs (9.1).
- G7. Existing items, configs, and the built-in types keep working. No config schema change is required by this design as written (9.3 would add one).

**Non-goals**
- A sandbox that is secure against a deliberately malicious `plan.py` **unless** the user picks T2 in 9.1; and even T2 is best-effort (see its limits). The allow-list and policies in 6.6 are guard rails against mistakes, including AI mistakes; they are not a security boundary against code that runs inside the add-on's process.
- A type marketplace, downloading or updating types from the Internet, signing, versioned migration of user types.
- Types written in anything but Python; types that run their own processes outside the allow-list; types that talk to the Supervisor or HA API.
- Translation of a user type's step texts (shown as written; 6.2).
- Own settings per type (9.3, deferred), restoring, hot-reload by file watching.
- Detecting that two **different** target entries point at the same physical volume (a USB drive added twice, `//nas/a` and `//nas/a/sub`). Overlap is judged within one `target_id`.
- Source-side overlap (two items reading the same source). That is fine and normal.

**Anti-goals** (the feature fails even if it "works")
- A file dropped into the config folder by anyone who can write there (Samba on `addon_configs`, a compromised add-on with `addon_config:rw`) becoming code that runs as root with the HA token, **without the HA admin ever being asked**. (Residual, stated honestly: such a writer can also edit `homebackup.yaml`; 6.6 shrinks what that can do, but a writer can still configure items that copy mapped folders to a target. Write access to this folder stays a privileged position.)
- A user-type folder whose id equals a built-in id changing what that built-in does.
- A hung or crashing `plan.py` freezing scheduled backups.
- Silently running a Full+`delete` item whose mirror is aimed at a folder another enabled item writes into.
- An authoring document that promises behaviour the code does not have, or an AI told "any `argv` goes" that then produces a plan we refuse for a reason the document never mentioned.

## 4. Constraints

- No shell, ever; one argv per step; the allow-list and the "rsync writes only to the target" guard stay shared and run on **every** type's output, built-in or not.
- API returns codes with params; every new string has `en` and `nl` entries. Technical detail (file name, line, exception text) travels as a raw parameter and is shown as such.
- Decisions in DECISIONS.md are settled (Backup types row: folder in `/addon_configs/<slug>/types/`, `type.json` + `plan.py`, `TYPES_AUTHORING.md`, a Refresh button).
- No new runtime dependency for the core design.
- Sources are read-only (`map: ... :ro`); the config folder is `rw` and is the one place a user (or anything with Samba access to `addon_configs`) can write that the add-on then reads.
- `plan.py` receives plain data. Anything crossing the type boundary (item, ctx values, steps, folders, preflight results) must be JSON-serialisable (6.2, rule J), so the trust level can change without changing any type.

## 5. Approaches

### 5.1 How user code is loaded and called

- **T0. In-process, trusted (today).** Simple. Anything the type does runs as the add-on's root user with `SUPERVISOR_TOKEN` in `os.environ`, `/data` (history, share credentials), `/config`, privileged mount capabilities and the network. A hang freezes the add-on.
- **T1. T0 + approval.** The same, but the code only executes once the HA admin has approved *that exact file content* in the UI (6.4). Closes the "anyone with Samba access gets code execution" anti-goal; does not protect against the approved code itself being wrong or hostile, and does not fix hangs.
- **T2. Worker process + approval (recommended if AI-written types are a headline use).** The parent reads the bytes of `type.json` and `plan.py` once, hashes them (that hash is what approval refers to, so there is no check/execute gap), and sends the source text to a short-lived or long-lived child Python process. The child holds no file handles of its own: `ctx.list_dir` / `ctx.first_file` are requests answered by the parent over the pipe, with the same source-path mapping as the browse API. The child is started with a scrubbed environment (no `SUPERVISOR_TOKEN`), as an unprivileged user (e.g. `nobody`, so it cannot read `/data` or `/run/s6/container_environment`, cannot mount), with resource limits, a wall-clock timeout (kill on expiry) and optionally in an empty network namespace (`unshare -n`; util-linux is already in the image). It returns JSON. Everything the child proposes still goes through the parent's `build_plan` policy (6.6), which then **is** the boundary: the child can only ask the parent to run `rsync`/`find` with allow-listed options. Costs: a process per call (or a pooled long-lived worker per type, to keep the editor's 400 ms checks cheap on a Raspberry Pi), an RPC for `ctx` callables (the Immich ctx is small: `now` is a value, `list_dir` and `first_file` are two requests), and a spike on real HA to confirm the child's privilege drop and limits work in the add-on container. **I have not verified any of those on a real HA instance.**
- **T3. Declarative types only (no code).** `type.json` describes steps with placeholders (`{source}`, `{dest}`, flags). Safe by construction, but cannot express Immich (date cutoff, `capture`), so it cannot replace the code path. Possible later as an *additional* kind of type; not in 0.5.
- Rejected: restricted-Python / AST import allow-listing as a security measure. It is well known to be escapable and would give a false sense of safety. A linter for authoring mistakes is another matter (6.6).

### 5.2 Overlap

- **O1. Item fields only** (today, extended): compare `(target_id, target_path)` including nesting. Cheap, but wrong for a type that writes elsewhere under the mount (the guard allows any path under the mount, not only under `target_path`).
- **O2. Plan-derived footprint (chosen), with O1 as fallback.** Build each item's plan, collect the destination of every rsync step and whether it can delete. Robust for user types and for Immich (several rsync steps, `delete` only on some). If a plan cannot be built (type missing, plan error), fall back to `(target_path, delete)`.

## 6. Design: user types

### 6.1 Where and how types are found

- Directory: `HOMEBACKUP_TYPES` if set, else `dirname($HOMEBACKUP_CONFIG)/types` (`/config/types` in the add-on). `Store.from_env` passes `[(BUILTIN_TYPES, True), (user_dir, False)]`. The folder is created at start (empty) with a `README.txt` and a copy of `TYPES_AUTHORING.md` of the installed version, rewritten at each start (so an AI with Samba/SSH access reads the contract of the version that is running).
- Every non-hidden sub-folder of `types/` (not starting with `.` or `_`, not `__pycache__`) is a candidate, whether or not it has the right files. Loose files are ignored. No recursion.
- Layout of a type: `type.json` and `plan.py`. Both required. Other files in the folder are ignored and **not importable** (no sibling imports; a type is one file of code; stdlib imports work). Limits: `type.json` 16 KiB, `plan.py` 256 KiB.
- Refresh (`POST /types/refresh`, and at start-up) rebuilds the registry from scratch and swaps it in one step. Modules are never cached (`sys.modules` is not used), `sys.dont_write_bytecode` is set while loading so nothing is written into the user's folder. A run that already started keeps the `LoadedType` it was built with, so a Refresh mid-run changes nothing for it (touch point with the Immich runner, 10). Items whose type disappeared or broke get `type_not_installed` (missing) or `type_broken` (present with an error; the message carries the reason) in checks, plan preview and runs.

### 6.2 The contract a type implements

`type.json` (strict about what it needs, tolerant of extras):

| Key | Rule |
|---|---|
| `id` | required; `^[a-z][a-z0-9_-]{1,31}$`; **must equal the folder name**; may not equal a built-in id (`rsync`, `immich`, and any later built-in) |
| `name` | required; 1 to 40 characters; shown on the card |
| `version` | optional string or integer; shown in Settings |
| `description` | optional; at most 200 characters; shown on the card (new: the API gets it) |
| `contract` | optional integer, default 1; the version of this document's contract. A value the add-on does not know gives `type_contract_unsupported` instead of undefined behaviour |

`plan.py` defines plain functions (no imports of `homebackup`; user code never needs the add-on's package):

- `steps(item, ctx) -> list[step]` required.
- `folders(item, ctx) -> list[{"path", "tag"}]` optional (tag `full`, `window`, `skipped`; the Immich design 6.8). Default: one `full` entry for the source.
- `preflight(item, ctx) -> {"errors": [msg], "notes": [msg]}` optional, read-only (Immich 6.7). `msg` is a string (shown as the `text` message) or `{"code", "params"}`. **I pin this shape here** so the type preflight and the core overlap gate (8.2) can share one runner code path; the Immich design left it open (its 6.7 and 10.3), so the Immich builder is asked to use exactly this shape (passed on with this document; if that branch already chose another, one side adapts).

Inputs: `item` is the item as a plain dict (all `Item` fields). `ctx` has `mount`, `rsync_flags` (string), `dry_run`, and, from the Immich design, `now` (a timezone-aware datetime in the add-on's time zone), `list_dir(path)`, `first_file(path, ...)`. These two are read-only and limited to the mapped source folders; a type never needs `open()` or `os`.

Step: `{"title": str|msg, "why": str|msg, "argv": [..]}` plus the Immich keys `capture` and `guard`. An empty argv means "shown, not run". Plain strings are shown as written in every language.

Errors: a type reports a problem by raising an exception; the message text becomes `type_failed` ("the type X failed to build a plan: ..."). Built-in types may raise a coded error (`PlanError(code, **params)` imported from `homebackup`, as chosen by the Immich builder, Immich 10.3); **user types never see that class**, so for them plain exceptions are the only mechanism, and the document says so.

**Rule J (boundary data is JSON):** everything a type receives and returns is `str`, `int`, `float`, `bool`, `None`, `list`, `dict`; the only non-JSON items are `ctx.now` (a `datetime`; a type must treat it as read-only) and the two `ctx` callables, whose arguments are strings and whose results are lists/dicts of those. Under T2 `now` is sent as an ISO string and rehydrated by the harness. The Immich builder should keep `list_dir` / `first_file` signatures and return values within these limits so the trust model stays changeable.

### 6.3 Loading, validation and error reporting

Per candidate folder, first failure wins and is reported (code + params), in this order:

`type_files_missing` (which file) → `type_too_large` → `type_json_invalid` (parse error, line) → `type_id_invalid` / `type_id_mismatch` (id vs folder) / `type_id_reserved` (built-in) → `type_name_invalid` → `type_contract_unsupported` → `type_not_approved` (6.4; no code executed) → `type_import_failed` (exception name, message, line of `plan.py`) → `type_steps_missing` (no callable `steps`, or wrong number of parameters) → ok.

Notes:
- A failed or unapproved type is registered under its **folder name** only if no other type has that id; collisions never replace a loaded type. Built-ins load first and cannot be displaced.
- `BackupType` becomes: `id, name, version, description, builtin, state (ok|error|needs_approval|disabled), error: Message|null, fingerprint|null, approved|null`. `error` changes from a string to a `Message` (code + params, `detail` as raw text). The frontend uses `ty.error` as a string in Settings and the editor card today; both change. The OpenAPI schema and generated `schema.ts` are regenerated (builder).
- A type's cards in the editor: disabled when `state != ok`; the description comes from `type.json`, falling back to the i18n entry for built-ins.
- A new "types" row in the 0.4 logging: load results at INFO, errors at WARNING.

### 6.4 Approval (applies under T1 and T2; the minimum I propose)

User code is **never imported** until the admin approves that content.
- The parent reads `type.json` and `plan.py` **once** into memory and computes the fingerprint as `sha256` over `len(name) name len(bytes) bytes` for each of the two files in fixed order (length-prefixed, so bytes cannot move between files unnoticed). The UI shows the first 12 hex characters. **The module is created from exactly those bytes** (`exec(compile(bytes, ...))` into a fresh module object), never by re-reading the file from disk, so nothing can be swapped between approval and execution. Built-ins need no approval.
- Approvals live in `/data/approved_types.json` (`{id: hash}`), **not** in the config folder: the config folder is the place a non-admin writer could reach; `/data` is not. The file is written atomically by the add-on, only from the approve endpoint.
- A user type whose hash is not approved is listed with `state = needs_approval`, its fingerprint and its metadata (read from `type.json`, which is data, not code). Its `plan.py` is not imported, `steps` is never called.
- New endpoint `POST /types/{id}/approve` with body `{fingerprint}`; the server re-reads the folder and approves only if the hash still equals the fingerprint the user saw (no approve-then-swap). A new endpoint `GET /types/{id}/source` returns the text of `plan.py` (read-only, size-limited, user types only) so the admin can read what they approve. Both are Ingress-only like the rest of the API.
- Settings: the type row shows "Needs your approval" and the fingerprint, a "Show code" disclosure and an "Approve" button using the existing hold-to-confirm component, with the risk text from 9.1 in the dialog. Editing a file changes the hash and requires approval again. "Revoke" removes the approval.
- Until approved a type cannot be picked in the editor; items already using it get `type_not_approved` (error check, failed run).
- Note on usability: for someone editing their own type, the cycle is edit → Refresh → Approve → try. That is deliberate friction; if you find it too heavy for the single-admin case, a "trust types I edit while I am here" switch is a product decision (9.1, last paragraph).

### 6.5 Calling user code (the choke point)

All calls into a type go through one function, e.g. `call_type(loaded, "steps", item, ctx)`, never `loaded.steps(...)` directly. **Importing is a call too**: module-level code of a user `plan.py` runs at start-up and on Refresh (`Store.__init__` → `load_types`), so the import goes through the same function with the same timeout (a hanging import marks that type `type_timeout` and start-up continues; types load one at a time, each bounded). This is the one place where the trust level (9.1) is implemented:
- **Off the event loop**: the runner and scheduler call it through `asyncio.to_thread` (or an async variant), so a slow type cannot block other work. (T0/T1: the thread cannot be killed, so a hung type leaks a thread and the *call* is abandoned after a timeout, e.g. 10 s, with `type_timeout`; the run fails instead of freezing. T2: the child process is killed.)
- Exceptions of any kind map to `type_failed` with the text; the result must be JSON-shaped or it is `type_failed` (`steps` must return a list of dicts).
- The built-in types are called through the same function without a timeout wrapper only if the builder wants to keep that path trivially cheap; they are trusted.
- Calls are re-entrant and stateless: nothing a type stores in module globals is guaranteed to survive between calls (T2 may recycle the worker). The document says so.

### 6.6 What `build_plan` allows from a type (policy)

Applies to every step a **type** returns (core steps are ours), for built-in and user types alike (a policy that exempted the built-ins would leave the Generic type, which splices free-text target flags into rsync, as the open door). Built-ins' own argv complies today; existing target presets are checked in rule 6.

**Closing the config door (part of the policy).** `Item.source` must be `/homeassistant`, `/backup`, `/media`, `/share` or inside one (`SOURCE_ROOTS`), checked when the plan is built (plan error `source_outside_roots`, not a model-validation error, so an old or hand-edited config still loads and shows the error instead of refusing to start). Without this, rule 4 below protects nothing, because a source of `/data` would pass it. The config file stays trusted input in the sense of 3 (anti-goals), but it can no longer name `/data`, `/config` or `/etc` as a source or smuggle `-e` through target flags.

1. **Programs: `rsync` and `find` only** for type steps. `mount`, `umount`, `blkid`, `df` are core's job; a type emitting `umount` can break the target for later steps. (`ALLOWED` itself is unchanged for the core steps.) New code: `program_not_allowed_for_type`.
2. **`find`**: the Immich 6.4 rules (start paths under `item.source`, no `-exec*`, `-ok*`, `-delete`, `-fprint*`, `-fls`). Not re-specified here.
3. **`rsync` destination**: unchanged (last operand under the mount point), plus: no operand other than the last may be under the mount (a type may not use the target as a *source* by mistake).
4. **`rsync` sources**: every operand except the last must be `item.source` or inside it (and, by the closing rule above, `item.source` is inside a mapped source root). This prevents a type from copying `/data`, `/etc` or `/config` (history, share credentials) onto the drive. The only other path allowed in an argv is `{file:name}` after `--files-from`.
5. **`rsync` options: allow-list, default deny, parsed one way.** Parsing rule, so operands are told from option values unambiguously: a long option that takes a value must use the `=` form (`--exclude=PAT`, `--modify-window=2`, `--bwlimit=1M`); the single exception is `--files-from {file:name}` (two arguments, Immich 6.4). A long option that needs a value but is given as a separate word is refused with a message saying to use `=`. Bundled short options (`-avz`) are split and **every letter is checked**; short options that take a value (`-e`, `-f`, `-B`, `-T`, `-M`) are refused. Everything not on the list below is refused. Proposed set (the builder finalises it against the Immich design's argv and the target presets): `-a -r -t -l -p -o -g -D -H -A -X -n -v -q -i -u -W -x -c -z --archive --recursive --times --links --perms --owner --group --hard-links --acls --xattrs --dry-run --verbose --itemize-changes --update --whole-file --one-file-system --checksum --compress`, their `--no-*` forms, `--delete`, `--delete-before/-during/-after/-delay/-excluded`, `--ignore-missing-args`, `--ignore-existing`, `--size-only`, `--prune-empty-dirs`, `--relative`, `--from0`, `--files-from` (value only `{file:name}`), `--exclude=`, `--include=`, `--filter=` (rule text, no `.`/`merge` file rules), `--modify-window=`, `--info=`, `--stats`, `--outbuf=`, `--mkpath`, `--numeric-ids`, `--bwlimit=`, `--no-motd`. Everything else is refused: notably `-e/--rsh`, `--rsync-path`, `--log-file`, `--backup`/`--backup-dir`, `--temp-dir`, `--partial-dir`, `--write-batch`/`--read-batch`, `--link-dest`/`--copy-dest`, `--*-from=FILE` (except `--files-from {file:}`), `--remove-source-files` (would try to modify a read-only source), `--daemon`, `--config`, `--password-file`, and any `host:path` operand. `-e` matters most: with a source operand like `x:y` rsync would run the `-e` program, i.e. it is arbitrary command execution through an allowed program name.
6. The target's `rsync_flags` are free text and arrive in the type's argv via `ctx.rsync_flags`, so they are subject to rule 5 for **all** types, built-in included. A preset that uses a flag outside the allow-list, or a separate-word value (`--modify-window 2`), produces a plan error naming the flag and saying it comes from the target's rsync flags. The two documented presets (`-a`; `-rt --no-perms --no-owner --no-group --modify-window=2`) pass. This can break an existing target with unusual flags: a compatibility cost, called out in 9.5 and decision 5; the allow-list is therefore meant to be generous with harmless flags.
7. Violations are plan errors (`argv_not_allowed` with `program`, `option`), nothing runs, the Plan preview shows it. For the authoring AI the document lists these rules next to the examples, because this is where AI-written types would otherwise fail.

Rules 3 to 6 are *guard rails for honest mistakes* under T0/T1 (code that runs in the add-on's own process can ignore them), and the **real boundary** under T2, where the code cannot do anything except propose argv that this policy then judges. They are a build-time change in the same function that the Immich design extends (section 10).

An optional linter (`python -m homebackup.typecheck <folder>`, or a Settings "Check types" button) that loads a type with a sample item and prints plan errors would help authors a lot; it reuses the loader. Not required for 0.5 (9.6).

### 6.7 `TYPES_AUTHORING.md` (what it must contain)

Written for an AI as the reader, kept short, in the repo at `homebackup/TYPES_AUTHORING.md`, copied into the image and into `types/` at start (6.1). Structure:

1. What a type is, with the folder layout and a minimal working example (copy-paste).
2. `type.json` table (6.2) and the id/folder rules with the reserved ids.
3. `plan.py` functions: `steps` (required), `folders`, `preflight`. Exact input shapes (`item` keys, `ctx` keys with types), exact output shapes, one example of each.
4. Hard rules in one list: only `rsync` and `find`; no shell; argv is a list of strings; destination must be `<ctx.mount>/<item.target_path>/...`; sources only `item.source`; the rsync option allow-list and the forbidden list (6.6); the `find` rules; no imports beyond the stdlib, no file access (use `ctx.list_dir`), no network, no sleeping, 10 s budget, module-level code must be import-safe and fast; do not store state in globals.
5. Dataflow: the `capture` / `{file:name}` mechanism for "find then rsync" (Immich 6.4), with the Recent-mode example; `{device}` is core's and not available to types.
6. Reporting problems: raise an exception with a short, plain sentence; what the user sees; how `dry_run` must be honoured (add `--dry-run`).
7. Results and exit codes: rsync 23/24 give Warning; how multiple rsync steps are summed; a failed step skips the rest.
8. Examples (executable, see section 11): minimal copy with an excluded folder; two-step "database first, files second"; one using `find` + `capture`; one with a `folders()` preview; one deliberately refused plan (to show the error text).
9. Testing a type: Refresh, read the error line in Settings, Plan preview, Dry run first, check the first real run on a spare target.
10. Safety paragraph: user types run with the add-on's trust level chosen in the add-on (9.1); only approve code you have read; what approval means.
11. A short "prompt for your AI": the sentence to paste together with this file and a description of the application.

The document is part of the contract: the `contract: 1` marker ties it to the code, and any change to 6.2 or 6.6 must update it in the same commit (the test in section 11 enforces that the examples still load).

## 7. Behaviour to be aware of (goes into DOCS.md)

- Types are loaded at add-on start and on Refresh, not continuously. After editing a file, press Refresh. A changed file needs approval again.
- Existing items keep working if their type is temporarily broken; their runs fail with the reason until fixed.
- A type removed while items use it: the items stay in the config and show "type not installed".
- User-type text is not translated.
- The Samba/SSH share exposing `addon_configs` gives write access to the types folder; approval is what keeps that from being code execution. It does not make the config file itself safe against a writer (6.6 only limits what it can name).

## 8. Design: overlap check

### 8.1 Definition

An item's **footprint** on its target is the list of rsync destination roots (the last argument of each rsync step, taken from `plan_for_target`, relative to the mount point, normalised: collapse `//`, `.`; strip trailing `/`) each with `deletes` true if that step's argv has any `--delete*` option.

Two items **overlap** when they have the same `target_id` and a destination of one equals, is an ancestor of, or is inside a destination of the other (**related** in either direction). Comparison is path-segment based (`Backups/ha` is not related to `Backups/hass`). Names are compared **case-insensitively unless the target is known to be case-sensitive** (NFS, or a drive whose filesystem is ext2/3/4, btrfs or xfs); exFAT, vfat, ntfs, SMB and unknown filesystems fold case. A false positive on a case-insensitive comparison is harmless in the editor, but the run-time gate (8.2) must not block two items that differ only in case on a case-sensitive target, hence the exception. `target_id` equality is the only notion of "the same target" (non-goal above). Only **enabled** other items count; the item being checked is always judged. If an item's plan cannot be built, its footprint falls back to `(target_path, item.delete)`.

Severity is one rule, not a list of cases. For an ordered pair (X, Y) of different items with related destinations:
1. **If X has a deleting destination `dx` related to any destination of Y → `error` `overlap_delete`** (shown on X, naming Y). A `--delete` run removes everything under `dx` that X's source does not have, which includes Y's files, or, when `dx` is inside Y's root, any of Y's files that land under `dx`. Data loss on every run, silently. Both sides deleting gives the error on both, as the pair is judged both ways.
2. **Y is the victim**: Y is shown `warning` `overlap_deleted_by` (naming X). It is not an error on Y, so the victim's own runs are not blocked (8.2).
3. Otherwise (no deleting side) → `warning` `overlap_shared`: two sources written into one folder; names may collide and the target no longer mirrors one source.
4. If, in addition, both items have the same source, the same type and the same destination root, the warning is `overlap_duplicate` ("probably a duplicate item") instead of `overlap_shared`; it never downgrades an error from 1.

Several pairs produce several messages, listed one per other item.

A deleting step whose rsync has `--exclude` for the other item's sub-folder is **not** treated as safe: excluded folders are protected from deletion by rsync, but the check cannot prove the exclude covers what the other item writes. Documented as a conservative false positive (Immich's own full-run excludes `/backups/` and its own dumps step writes there under the same item, which is one item and not an overlap).

Because Immich writes several roots from one item (dumps, profile, media), its footprint is the set of its rsync destinations, with `deletes` per step (Full: dumps step and media step; Recent: none).

### 8.2 Where it shows

- **Editor check** (`ItemCheck.checks`): replaces the single `overlap` code with `overlap_shared`, `overlap_delete`, `overlap_deleted_by`, `overlap_duplicate`, params `item` (name) and `dest`. The banner shows the level (warning orange, error red) and a corrected explanation: runs are queued, they do not conflict in time; the danger is files overwritten or deleted. (The existing text and `editor.overlap_*` keys change; `en` and `nl`.) Multiple overlaps are listed, one line each, not only the first.
- **Plan preview**: the same messages at the top, so a user looking at the plan sees "Shares a destination with X". The Immich branch already added `Plan.notes: list[Message]` (filled by `Store.plan_for(..., notes=True)`); overlap messages go into that same list, so no new field is needed. `notes` carries no level today: either add a `level` to the entries or keep `notes` for warnings and show an `overlap_delete` error through the check and the run gate only; builder's call, see 10.1.
- **Run time (core gate, before mount)**: a run of item X fails with `overlap_delete` before anything is mounted or copied when rule 1 applies to **X as the deleting side** against an **enabled** other item. The victim's own runs are not blocked, so one misconfigured item cannot stop another item's backups. Same pre-mount position and the same `{errors, notes}` shape as the Immich `preflight` (10). Warnings (`overlap_shared`, `overlap_deleted_by`, `overlap_duplicate`) never block. Whether to block at all is a decision (9.2).
- **Dashboard / items list**: not in 0.5 (9.2 mentions a possible badge).
- Hooks (0.4) see this like any failed run (`status: failure`, `message`).

### 8.3 Performance and correctness

- A check builds up to N plans (one per other item on that target only; items on other targets are skipped by `target_id`). With user types under T2 the plan for an *other* item can cost a worker round trip; the footprint is therefore computed from **cached plan results keyed by (item fingerprint, type fingerprint)**, invalidated on item save, type refresh and target save. Builder detail; the behaviour is fixed (no stale answers after a save or Refresh).
- A type that is slow or broken does not make the check fail: its item falls back to the `(target_path, delete)` footprint and the check carries on.
- The check is advisory in the editor (the user may save). The run-time gate re-evaluates from the saved config at run start, so a stale editor check never decides.

## 9. Decisions and proposals

**Status (user decisions confirmed 2026-12-04):** 9.1 (T1), 9.2 (block the deleting item), 9.3 (defer), 9.4 (refuse overrides) and the 6.6 policy (decision 5) are **decided**. 9.5 and 9.6 are my own minor calls and stay that way. The text below keeps the options and reasons for the record; where it still says "proposed" for a decided item, read "decided as proposed".

### 9.1 Trust model for user-supplied `plan.py` (the security decision) — DECIDED: T1
**Decided: T1** (approval per content fingerprint, in-process, approvals stored in `/data`). T2 is **not part of 0.5**; it remains the documented upgrade path (and the reason for rule J in 6.2). The approval gate (6.4) and the single choke point (6.5) are built as designed. The residual risk of T1 (an approved file runs with the add-on's full privileges) must stay visible in the UI, `DOCS.md` and `TYPES_AUTHORING.md`.

**Rejected option (user decision):** a "trust types I edit while I am here" switch (skipping re-approval for edits made while the UI is open) is **not part of 0.5**; it would undo most of the protection against someone who can write to the types folder.

What running a user `plan.py` means, in plain words: the code runs **inside the HomeBackup add-on, as root**, in a container that is privileged on purpose (it mounts drives and shares). It can read the Supervisor token (`SUPERVISOR_TOKEN`, which with `homeassistant_api: true` lets it call the Home Assistant API), the stored share passwords, the whole run history, and it can write to the add-on's config and to any mounted target. HomeBackup's allow-list only checks the *commands the plan asks us to run*; it does **not** limit what the Python code itself does. So an AI-written or downloaded `plan.py` that you approve is trusted with all of that. The same is true of any add-on, but here the code is written by someone other than the add-on author, and the files sit in a folder that a Samba share can expose.

Options (5.1 explains them):
- **T0** in-process, no approval. Simplest. Not recommended: the files in `addon_configs` become code execution for anyone who can write to that share, silently, at every restart.
- **T1** approval of the exact file content (6.4), in-process. Closes the silent-execution hole. Does **not** protect you from an approved file that is hostile or buggy, and a hang is only contained by abandoning the call.
- **T2 (my recommendation if AI-written types are a headline feature)** approval + a separate, unprivileged, time-limited worker with a scrubbed environment; our own `build_plan` policy (6.6) is then the boundary. It protects the token, `/data` and mount capabilities from the *code*, and a hang or crash only kills the worker. Best-effort: I expect it to need a spike on real HA before you can rely on it (privilege drop, resource limits, empty network namespace inside this add-on container), and it is the largest piece of work in this design. The code can still ask us to copy a folder you gave it as `item.source` to your target, but not to read elsewhere or run anything else.
- **T3** declarative only. Safest; cannot express Immich-like types; later, additionally.

What I assume until you decide: **the approval gate (6.4) and the choke point (6.5) are built in every case** (they are needed by T1 and T2 and do no harm); user types ship **off by default for execution**, i.e. they are listed, shown as "needs approval", and never run until approved. The builder implements T1 as the minimum; **T2 is not assumed**, because it changes the amount of work and needs your call. If you choose T2, the Immich builder should be told to keep `ctx` callables JSON-friendly (6.2 rule J), which is cheap now and expensive later.

Smaller choices inside this decision, my defaults: approval is per user type and per content hash; revoking is possible; the rsync option allow-list and source-root rule (6.6) apply to **all** types, built-in included, and to the target's rsync flags (a compatibility cost for unusual targets, decision 5).

### 9.2 Overlap: how hard to be — DECIDED
**Decided:** block the deleting item on `overlap_delete` against an enabled other item, warn otherwise; disabled items do not count; no Dashboard badge in 0.5.
- Proposed: **block the run of the deleting item** for `overlap_delete` against an enabled other item (8.2), and warn only otherwise. Alternative: warn everywhere, never block (matches the current behaviour; a run with `delete` can then wipe another item's data without stopping). Alternative 2: block unless the item carries an explicit acknowledgement (a new item field).
- Do disabled items count? Proposed: no (a disabled item is not writing). Today they do count in the editor warning; this changes that.
- Should the Dashboard show a badge on overlapping items? Proposed: no for 0.5.
- Should the check be stricter than the exact-path rule for two **targets** that are the same drive? Out of scope here.

### 9.3 Settings for user types — DECIDED: defer to `contract: 2`
Today a user type can only use the generic fields (`source`, `target_path`, `delete`, `schedule`, `hooks`). A type with its own options (a window, a mode) would need an `Item.settings` dictionary, a `settings` schema in `type.json` (field name, kind, default, label per language), a generic form in the editor, config validation, and translations of labels. Proposed: **not in 0.5**; types are usable without options (a type can hard-code its choices, or the user can copy the folder). The contract can add it later under `contract: 2`. If you want it in 0.5, this is a separate, medium-sized change (config schema, editor, docs).

### 9.4 Reserved ids — DECIDED: refuse overrides
`rsync` and `immich` are reserved, plus any future built-in. User type ids that equal a built-in are **refused** (6.3), not allowed to override. Do you ever want to let a user override a built-in with their own variant? I proposed no.

### 9.5 Small calls I made (my calls, not user decisions)
- Folder name must equal the type id; ids restricted to `^[a-z][a-z0-9_-]{1,31}$`.
- `types/` is created at start with README and the matching `TYPES_AUTHORING.md`.
- Type steps may only use `rsync` and `find` (6.6.1).
- `BackupType.error` becomes a message with a raw `detail`, `description` and `fingerprint` are added to the API.
- Approvals stored in `/data`, not in the config folder.
- Overlap compares case-insensitively and by plan, not by item field.
- Fixed the stale "later one fails with a conflict" banner text.
- User text in steps is not translated.

### 9.6 Optional extras (not proposed for 0.5)
A "Check types" linter button/CLI; a Dashboard overlap badge; showing, for each type, which items use it; a "disable" toggle per user type.

## 10. Where this design and the Immich design touch the same code

The Immich branch is being built now. These are the points where my builder and theirs edit the same lines, with a suggestion to avoid rework. **Suggested order: Immich first, then these changes on top (or stacked on the Immich branch).**

| Area | Immich design | This design | Coordination |
|---|---|---|---|
| `plans.build_plan` step loop | `find` hardening, `capture` / `{file:}` validation, `guard` flag | type-only program list, rsync source and option policy, footprint extraction | One loop. Put the new rules in a small `policy` function that the loop calls per step; Immich's find rules can live there too. Whoever lands second moves them. |
| `plans.LoadedType`, `load_types` | adds optional `folders`, `preflight` | adds fingerprint, state, approval, error as `Message`, id rules, call via choke point | Same dataclass and function. Immich adds the two optional attributes in the shape this design assumes (callables or `None`). |
| `ctx` dict (built in `build_plan`) | adds `now`, `list_dir`, `first_file` | declares it the *whole* user-visible API and requires rule J | Immich builder: keep arguments to strings and returns to lists/dicts (cheap now). |
| `Runner.execute` | pre-mount `preflight`, `guard` re-check, result floor, capture handling | core overlap gate beside the preflight; capture the `LoadedType` at run start; call via `asyncio.to_thread` | Same function. Core gate and type preflight should return the same "errors/notes" shape so one code path handles both. |
| `Store.check_item` | `folders()`, source-gate messages | overlap section rewritten, `type_broken` / `type_not_approved` checks | Different blocks of one method. |
| `Store.from_env`, Settings, `main.py` | none | `type_dirs`, approvals, new endpoints | No clash expected. |
| `models.BackupType` | none | new fields; `error` str → `Message` | Frontend `schema.ts` regenerated by whoever lands second. |
| `models.Plan` | **done**: `notes: list[Message]` | overlap messages go into `notes` | Reuse; see 10.1. |
| `en`/`nl` message files | many new codes | many new codes | Textual merge conflicts only. |
| `config.yaml` / version / CHANGELOG / DOCS.md | bump to 0.5.0 | same | Single bump; the second branch rebases. |
| `ALLOWED` in `system.py` | unchanged | unchanged (the narrower list lives in `plans`) | None. |
| Immich design §10.3: plan-error mechanism | builder's choice | user types can only raise plain exceptions | The Immich choice must keep plain exceptions working. Constraint relayed. |

### 10.1 Reconciliation with the implemented Immich code

The Immich builder finished on branch `bert-vanbaelen-immich-preset-phase-05` (commits `45ebbe4`, `55af5e3`, version 0.5.0). Read against it, these are the concrete points to reconcile when this design is built (on top of that branch, one 0.5.0 release; no further version bump, only a CHANGELOG/DOCS addition):

1. **`preflight` message shape.** Implemented: `{"errors": [dict], "notes": [dict]}`, each entry a `{code, params}` dict that the store and runner pass to `Message(**m)`. This design (6.2) allowed a plain string too. **Reconcile in the design's favour of the code:** the contract is the dict form; for user types the choke point (6.5) wraps a plain string into `{"code": "text", "params": {"text": s}}` (the same convention `build_plan` already uses for step titles) *before* it reaches `Message(**m)`. Anything else from a user type is `type_failed`.
2. **`PlanError`.** Implemented in `plans.py` (`code`, `params`), imported by the Immich `plan.py`. 6.3 said user types can raise plain exceptions only. Under T1 a user module can import `PlanError` anyway; the choke point must convert a `PlanError` coming from a **user** type to `type_failed` (its code has no translation), and document it as not part of the contract.
3. **Where the type callables are invoked.** Three call sites now exist and the choke point must cover all: `build_plan` → `t.steps`, `Store.check_item` → `t.folders` and `Store.preflight` (also used by `plan_for(notes=True)` and by `Runner._gate`). Wrap once at load time (store the *wrapped* callables in `LoadedType`) so no call site can bypass it. `Runner.execute` still calls `s.plan_for(...)` directly on the event loop (that line is unchanged), so the `to_thread` rule from 6.5 applies there; `_gate` already uses `asyncio.to_thread(s.preflight, ...)`.
4. **`Runner._gate` error fallback.** On an exception from `preflight` it returns the Immich-specific code `immich_source_unreadable`. For other types that is wrong: make the fallback type-generic (`type_failed`, or `immich_source_unreadable` only for `immich`). The overlap gate (8.2) goes in the same place, before the mount, and returns the same `(failure, notes)` pair, so `_gate` stays the single pre-mount hook.
5. **`ctx`.** Implemented as `plans.type_ctx(...)` with `mount`, `rsync_flags`, `dry_run`, `now` (tz-aware `datetime`), `list_dir(path) -> [(name, kind)]`, `first_file(path) -> bool`, supplied by the store (`list_source`, `first_source_file`, both source-mapped and read-only, raising `OSError`). This matches 6.2 closely. For rule J: `now` and the two callables are the only non-JSON values (tuples become lists in JSON, which is fine); `ctx.now` as `datetime` is the one exception the contract states. Document `list_dir`'s tuple shape and the `OSError` behaviour in `TYPES_AUTHORING.md`.
6. **Policy vs. the real Immich argv.** The rsync allow-list (6.6) must contain what the Immich plan emits: `--info=progress2`, `--outbuf=L`, `--stats`, `--mkpath`, `--dry-run`, `--delete`, `--exclude=PAT`, `--ignore-missing-args`, `--relative`, `--from0`, and `--files-from {file:name}` (the one separate-value exception; the implementation requires it as two words). The built-in `find` argv uses `-newermt <value>` and `-prune` with separate words, so the "valued options use `=`" parsing rule applies to **rsync only**; `find` keeps the Immich rules (`_find_error`) plus the user-type restriction "only below `item.source`". `--relative` with `--files-from` and `{src}/`-style operands must satisfy the new source-operand rule: operands are `item.source`-or-below, which the Immich argv does.
7. **Existing `build_plan` checks and the placement of the new rules.** `build_plan` already has the last-rsync-operand check, `_find_error`, `capture` and `{file:}` validation. The new per-step policy (programs for user types, rsync options, sources, `source_outside_roots`) slots into the same loop; keep the Immich checks where they are and add a `policy` helper rather than interleaving.
8. **`Step.guard`/`capture` and the footprint.** The overlap footprint (8.1) reads destination roots from rsync argv; for Immich plans that includes `{dst}/backups/` and the per-folder destinations, and steps with a `{file:}` list. `--delete` detection must look at the argv of each rsync step (the Immich plan adds `--delete` only to some steps), which is what 8.1 specifies; no change needed, but add an Immich fixture to the overlap tests.
9. **`Store.check_item`** still contains the old exact-path `overlap` code (all other items, including disabled). It is replaced by the new check; the Immich additions (`plan.error`, `preflight`, `folders`) sit next to it and stay.
10. **`Plan.notes` has no level.** See 8.2.
11. **Store wiring.** `Store.__init__` now sets `self.data_dir` (needed for approvals in `/data` and for the temp lists), and `type_ctx()` already exists on the store; the approval store and `type_dirs` default fit beside them. `FakeExec` gained `on_call`/`find_output`; tests for the overlap gate can use `on_call` to prove nothing was executed before the gate failed.

## 11. Tests

Backend (pytest, existing style; no root):
- Loader: valid type loads; each failure in 6.3 gives its code and params (missing file, oversize, bad JSON with line, bad/invalid/mismatched/reserved id, name, unsupported contract, import error with `plan.py` line, no `steps`, wrong arity). A folder without `type.json` is listed with an error. **A user folder named `rsync` or `immich` does not replace the built-in**; a failed type never overwrites a loaded one; no `__pycache__` appears in the user folder; Refresh picks up an added, edited and removed folder.
- Wiring: `Store.from_env` with `HOMEBACKUP_TYPES` / default derived from the config path finds a type; demo mode unchanged.
- Approval: unapproved type is listed, `plan.py` **not imported** (a `plan.py` with a side effect at import proves it); an import that hangs gives `type_timeout` and start-up continues; the module is built from the hashed bytes (swap the file between hash and import in a test: the old code runs or the type is refused, never the new code); approve with the right and wrong fingerprint; edit after approval requires approval again; moving bytes between `type.json` and `plan.py` changes the fingerprint; approvals in `/data`, not in the config folder.
- Choke point: exception → `type_failed`; non-JSON or non-list result → `type_failed`; a type that sleeps beyond the budget → `type_timeout` and the event loop stays responsive (assert another coroutine progresses); under T2 additionally: worker killed, environment scrubbed (no `SUPERVISOR_TOKEN` visible), cannot read `/data`.
- Policy: each refused program and option (`-e`, bundled `-ae`, separate-word `--exclude pat`, `--log-file`, `--backup-dir`, `--remove-source-files`, host:path operand, source outside `item.source`, `umount` from a type, find `-exec` per Immich), `item.source` outside the mapped roots (`/data`, `/config`) → `source_outside_roots` for built-in and user types, the allowed set passes, the Immich Recent and Full argv pass, the built-in Generic rsync passes, the target presets (`-a`; `-rt --no-perms --no-owner --no-group --modify-window=2`) pass and a preset with `-e` or `--modify-window 2` gives a plan error naming the target flags.
- Overlap: same path; nested both ways; `ha` vs `hass` unrelated; case difference folded on exFAT/SMB and **not** on NFS/ext4; deleting side vs victim (error on the deleting item, `overlap_deleted_by` warning on the victim, victim's run not blocked); both deleting; deleting item's destination inside the other's root; duplicate vs shared precedence; Immich footprint (several roots); a user type writing outside `target_path`; disabled other item ignored; broken type falls back to item fields; two different targets never overlap; check lists several overlaps; run-time gate fails the deleting item before mount and passes with only warnings; cache invalidation after save and Refresh.
- Authoring examples: every example in `TYPES_AUTHORING.md` lives as a real folder under a `docs/examples` (or `tests/fixtures`) directory, is loaded through the real loader, and builds a plan (the one meant to be refused fails with the stated code). A test also checks the doc's stated limits (ids, sizes, rsync option list) against the constants in code, so the document cannot drift.
- API: `GET /types` fields; `POST /types/refresh`; approve/source endpoints; `ItemCheck` with the new overlap codes.

Frontend (vitest): Settings shows states and fingerprint, error message translated by code with the raw detail; Approve uses hold-to-confirm; editor disables unapproved/broken cards and shows the description; overlap banner levels and multiple rows; `en`/`nl` key parity.

## 12. Left to the builder

1. File layout of the loader, policy and choke point; whether the worker (T2) is a persistent pool.
2. Final rsync option allow-list (6.6.5), checked against the Immich argv and presets; Dutch texts; exact codes.
3. Cache keys for the overlap check; how the approval UI shows the code.
4. Wording of the risk text (9.1) in `en`/`nl`, DOCS.md and `TYPES_AUTHORING.md` (reviewed by the user).
5. The T2 spike (if chosen): privilege drop, limits, network namespace, pipe protocol, on a real HA instance and on aarch64.
6. Version bump, CHANGELOG, DOCS.md ("Your own backup types", the trust paragraph, the overlap behaviour), roadmap table update for the two new OpenSpec changes.
7. Example types used in the doc (a couple of realistic ones, e.g. "Paperless export" and "config folder without secrets") and their fixtures.

## 13. Product decisions (summary)

All five were **decided by the user on 2026-12-04**; no open product decision remains in this document.

1. **Trust model: T1** (approval per content fingerprint, in-process, stored in `/data`); T2 not for 0.5. User types stay off until approved. Approval gate and choke point are built as designed.
2. **Overlap: block** the run of the deleting item on `overlap_delete` against an enabled other item, warn otherwise; disabled items do not count; no Dashboard badge.
3. **Type settings: deferred** to `contract: 2`.
4. **Reserved ids** `rsync` and `immich`: overrides refused.
5. **Policy** (6.6), applying to **all** types including built-in: user types may only use `rsync` and `find`; the rsync option allow-list and the "source must be inside a mapped source folder" rule apply to **all** types and to the target's rsync flags, so an existing target with unusual flags (or an item whose source is outside `/homeassistant`, `/backup`, `/media`, `/share`) would get a plan error until fixed.
