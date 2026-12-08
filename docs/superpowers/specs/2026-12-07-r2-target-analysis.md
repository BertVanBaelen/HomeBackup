# Cloud storage targets (Cloudflare R2, Hetzner) as backup targets: analysis

Status: **analysis for decision, not an approved design.** No code, no implementation plan, no OpenSpec change yet (the history here is design, then product-owner decisions, then OpenSpec). Roadmap: its own 0.x version (0.9.0) before the 1.0 final check, per the product owner's answer of 2026-12-07 (see "Product-owner input" below and `docs/ROADMAP.md`). Companions: `2026-12-07-archive-analysis.md`, `2026-12-07-restore-analysis.md`.

Evidence labels used throughout: **[code path:line]** read in this repo on 2026-12-07; **[src: name]** taken from a primary web page opened on 2026-12-07 (list at the end); **[UNVERIFIED]** nobody has run or read it yet; **[inference]** my reasoning from the other two.

The request, as given (Dutch): "make it possible to add an R2". Read as **Cloudflare R2**, an S3-compatible object store; the product owner confirmed that and added Hetzner (below).

## Product-owner input (2026-12-07)

- **Providers (D1):** "Cloudflare, but also a Hetzner storage account." Hetzner sells two different products under that name: **Object Storage** (S3 API) and **Storage Box** (SFTP, SMB, rsync over SSH, Borg, WebDAV). Which one is meant is open (D8); section 3.1 covers both.
- **Consequence for D2:** with more than one provider this is a **general S3-compatible target with provider presets** (R2, Hetzner Object Storage), not "R2 only". The shape in 5.2 is written that way, and the endpoint is validated per preset (no free-text endpoint in the first cut).
- **Sensitive data (D4):** "give warnings when sensitive data is about to leave." Warn, do not block. A concrete proposal is in 5.6, for the product owner to correct.
- **Placement (D6):** its own 0.x version before 1.0; 1.0 is one last check after all three features.
- **Hetzner product (D8), answered 2026-12-07:** a **Storage Box**. See 5.5 for the updated recommendation: the first cut is the rclone transport, a Cloudflare R2 preset and a Storage Box preset over SFTP (SMB with `seal` stays the zero-cost route, checked in `release-0-6`). A Hetzner Object Storage preset is not built, because the product owner has no such account to verify it against.
- **Still open:** what the cloud target must protect (HA's backup tars, the HA config, Immich), and the points the decisions list at the end marks open.

## 0. Read first: five findings that change the request

1. **R2 is a second transport, not a new target kind.** The whole engine assumes a mounted filesystem and rsync (section 2). Adding `kind: "object"` to `Target` and nothing else would produce plans the runner silently half-executes (finding 1a below).
   - 1a. [code runner.py:121] `body, umount = (run.steps[:-1], run.steps[-1])`: the runner treats the **last step as the umount step and never runs it in the loop**. A plan for an object target has no umount. Its last real step (the copy) would be skipped, and the run would end as "success" with nothing uploaded. This invariant is implicit today and must become explicit (a step role) before any non-mount target exists.
2. **"One run at a time, add-on wide" meets a first upload of hundreds of GB.** [DECISIONS.md "Concurrency"]. At 20 Mbit/s upstream, 500 GB is about 56 hours (500e9 x 8 / 20e6 s) [inference, arithmetic; your upstream is unknown]. For that time no USB backup, no scheduled run, nothing else runs. rclone has `--max-duration` (exit code 10) [src: rclone docs], so a run can stop on a time budget and resume the next night; whether to build that or relax the concurrency rule is D5.
3. **R2 has no versioning and no S3 Object Lock** [src: R2 S3 API page]. It has its own bucket locks (they block overwrite and delete, and a blocked request returns HTTP 409) [src: R2 bucket locks]. A credential that can write can also delete. With `rclone sync`, one wrong source (an empty or wrong folder) empties the bucket. So mirror-delete must be off by default (section 5.4).
4. **This feature breaks a stated product rule.** `openspec/config.yaml`, `docs/ROADMAP.md` (cross-cutting rules) and DOCS.md "Privacy" all say nothing leaves the HA host. Backing up to R2 sends the user's data to Cloudflare by design. The rule must be reworded (D4), not quietly ignored. Also: HA's config folder holds `secrets.yaml` and `.storage` in plain text [general HA knowledge, not re-verified here]; uploading `/homeassistant` unencrypted to a cloud bucket is a different risk from copying it to a USB drive in a drawer.
5. **Cost of the image:** `rclone` is in Alpine 3.24 community, version 1.75.2, **about 115 MiB installed on x86_64 and 108 MiB on aarch64** [src: Alpine package pages]. It is the largest single addition the add-on has had.

## 1. Intent and the open "why"

Nobody has said what R2 should protect. The answer changes the design:

| If R2 is for... | Then |
|---|---|
| Off-site copy of HA's own backup tars (`/backup`, a few GB, nightly) | Small, copy-only, no Immich support needed, the HA tars are already encrypted by default [src: HA backups doc]. Simplest. |
| The HA config folder (`/homeassistant`) | Plaintext secrets leave the house (finding 4). Wants a warning, or client-side encryption. |
| Immich media (hundreds of GB) | Finding 2 (queue blocked for days), Immich Recent mode needs `--files-from`, cost and encryption questions. Largest scope. |

## 2. What exists today (verified in code)

- **Target model.** [models.py:170] `kind: Literal["drive", "share"]`; [models.py:179-180] `rsync_flags: str` and `min_free_bytes` are **required**; share credentials are `username` + write-only `password` [models.py:173-185], kept as `/data/secrets/<target id>.cred` (`username=...` and `password=...` lines) [config.py:62-72].
- **Plan builder.** [plans.py:23-39] `_core_before` emits `blkid` + `mount` (drive) or `mount` (share); [plans.py:69] every plan has a `df --output=avail` step; [plans.py:77] every plan ends with `umount`; [plans.py:92-94] an rsync destination must be under the mount point.
- **Policy.** [policy.py:12] types may run only `("rsync", "find")`, for every type "built-in or not"; [policy.py:98-102] refuses an rsync **source** operand whose first path segment contains a colon (`host:path`) or that is not an absolute path inside the item's source, and `rsync_target_as_source` forbids reading from the target. These checks are rsync's; an rclone operand (`remote:bucket/key`) does not pass through them, so rclone needs its own operand parser (5.2). [policy.py:28-34] `source_ok` compares normalised paths only, it does not resolve symlinks (a pre-existing gap, listed in `release-0-6` hardening).
- **Programs.** [system.py:11] `ALLOWED = (mount, umount, blkid, df, rsync, find)`. [system.py:27-39] `real_exec(argv, on_line, stdout_to)` has **no `env` parameter**: children inherit the add-on's whole environment, which includes `SUPERVISOR_TOKEN` (the Dockerfile starts the process with `with-contenv` so that it is present).
- **Runner.** [runner.py:289] every command is logged as `CMD <argv>` (so secrets must never be in argv); [runner.py:152-156] the `find` branch maps exit 1 to a note and other non-zero codes to failure; [runner.py:168-185] results come from `df` and `rsync` branches only (`rsync --stats` parsing, exit 23/24 = Warning [runner.py:20]); [runner.py:278-283] progress comes from rsync's `--info=progress2` line only; [runner.py:132] `{device}` is a placeholder filled in at run time (a pattern to reuse); [runner.py:120,196] a per-run temp dir under `/data/tmp/<run id>` exists and is deleted in `finally`, but it is only created when a step captures output [runner.py:137-139] and **nothing removes leftovers at start-up** (a crash or SIGKILL mid-run leaves the directory, and with it any file written there).
- **Target status and scheduling.** [store.py:307-315] drive = block device found, share = TCP port 445/2049 open; [scheduler.py:49] a due item is submitted only when `target_status(...).ok`; [store.py:317-320] `target_views` calls `target_status` for every target on every page load (a network connection per share today).
- **Test target.** [store.py:324-363] find, mount rw, write probe, `df`, `umount`.
- **Overlap.** [overlap.py:22-25] case sensitivity by kind; [overlap.py:42-44] the footprint reads **rsync steps only**.
- **Types.** Built-in `rsync` and `immich` emit rsync argv using `ctx["mount"]` and `ctx["rsync_flags"]`; Immich Recent uses a `find` capture feeding `rsync --files-from` [types/immich/plan.py:81-93]. TYPES_AUTHORING.md is `contract: 1` and says "Only rsync and find may run".
- **UI.** Targets editor has a Drive/Share segmented control with presets; `kind` is switched on in `Targets.tsx`, `ItemEditor.tsx` and the generated `schema.ts`.

## 3. What the research says (facts used below)

R2 and rclone, from primary pages [src: rclone s3 / docs / filtering / commands, Cloudflare R2 docs]:

- rclone remote for R2: `type = s3`, `provider = Cloudflare`, `region = auto`, `endpoint = https://<ACCOUNT_ID>.r2.cloudflarestorage.com` (EU jurisdiction: `.eu.` in the host; a jurisdictional bucket is reachable **only** through its own endpoint), `access_key_id`, `secret_access_key`. `no_check_bucket = true` is **required for tokens limited to objects** ("Object Read & Write"), otherwise uploads fail.
- Config without secrets in argv: `--config <file>` or `RCLONE_CONFIG_<REMOTE>_*` environment variables. Connection strings (`:s3,access_key_id=...:`) put values into the argument, so they leak into argv [inference; the docs do not warn].
- `copy` never deletes. `sync` deletes in the destination, and deletes nothing if there was any error. `--immutable` does **not** stop `sync` from deleting. `--max-delete` and `--max-delete-size` exist and stop the run when exceeded. `--backup-dir` moves overwritten and deleted files into one tree on the same remote.
- Modification time on S3 remotes is stored as metadata and needs one `HEAD` per object to read, because listings do not return it; cheap alternatives are `--size-only`, `--checksum`, or `--update --use-server-modtime`. rclone also `HEAD`s each object after upload unless `--s3-no-head`.
- POSIX permissions, owner, xattrs: only with `-M/--metadata`. Symlinks: only with `-l`, stored as `.rclonelink` text objects. Empty directories do not exist on bucket remotes unless directory markers are enabled.
- Exit codes: 0 success, 1 uncategorised, 2 usage, 3 directory not found, 4 file not found, 5 temporary (retry) error, 6 less serious error, 7 fatal, 8 `--max-transfer`, 9 no files transferred (only with `--error-on-no-transfer`), 10 `--max-duration`. The docs classify only 5, 6, 7; the rest is inference.
- Machine-readable progress: `--use-json-log` (one JSON object per line); stats lines carry a `stats` object with `bytes`, `totalBytes`, `speed`, `eta` (may be null), `transfers`, `deletes`, `errors`, `fatalError`, `retryError`; they need `--stats=<interval>` and `--stats-log-level NOTICE` (or `-v`).
- `--files-from`, `--files-from-raw` and `--files-from0` (NUL separated) exist; paths are relative to the command's root; they make other filters ignored. `--exclude=/dir/**` anchors at the top of the source.
- Options that run programs: `--password-command`, `--metadata-mapper`. Options that open listeners: `--rc*`, `--metrics-addr`. Options that write or read arbitrary paths: `--log-file`, `--dump`, `--cache-dir`, `--temp-dir`, `--config`, `--cpuprofile`, `--memprofile`, `--ca-cert`, `--client-cert`, `--client-key`. Also `--header*` and `--http-proxy`. (The flags page was partly summarised for backend options; the global list above is what the page states.)
- Signals: the rclone docs say nothing about SIGINT or SIGTERM handling **[UNVERIFIED]**. The runner cancels with SIGTERM, then SIGKILL after 10 s [system.py:56-62].

R2 platform [src: R2 limits, upload, tokens, lifecycle, storage classes, pricing, data location]:

- Max object about 5 TiB (4.995 TiB through multipart); a single (non-multipart) upload at most 4.995 GiB; multipart parts 5 MiB to 5 GiB, at most 10,000, all but the last of equal size; incomplete multipart uploads are auto-aborted after 7 days by default. (Two research passes quoted the object limit as 4.995 TiB and as 5 TiB; both fit the limits page's multipart figure. Irrelevant for the first cut, since no single object here approaches it.)
- Tokens: Admin Read & Write, Admin Read only, **Object Read & Write**, Object Read only; the Object levels can be scoped to specific buckets and cover read, write and list **objects** only.
- Lifecycle rules can expire objects, move them to Infrequent Access, and abort incomplete multipart uploads. They are configured in Cloudflare, not by rclone with an object token.
- Pricing (page dated 2026-10-30): Standard storage $0.015 per GB-month; Class A operations $4.50 per million (**listing is Class A**); Class B $0.36 per million (HEAD is Class B); egress free; delete free; free tier 10 GB-month, 1 M Class A, 10 M Class B per month. Infrequent Access has a 30-day minimum and retrieval fees. 500 GB Standard is about $7.4 per month before operations [inference, arithmetic]. Check the pricing page again before quoting numbers to users.
- Unverified in the sources: whether R2 rejects `acl = private` / `PutObjectAcl` (both docs still show `acl = private`) **[UNVERIFIED]**; hard links to S3 **[UNVERIFIED]**.

## 3.1 Hetzner (research done after the product owner's answer)

Opened on 2026-12-07 by a research pass over the Hetzner docs pages named at the end; several pages are old (some dated 2023 to 2025), so re-check before relying on any single line. Items the pages do not state are **[UNVERIFIED]** or "not found".

**Hetzner Object Storage** [src: Hetzner docs supported-actions, faq/general, faq/buckets-objects, faq/s3-credentials, getting-started/using-s3-api-tools; hetzner.com product page; rclone.org/s3]
- S3 API. Locations Falkenstein (`fsn1`), Nuremberg (`nbg1`), Helsinki (`hel1`). Endpoint `<location>.your-objectstorage.com`, region = the location, **virtual-hosted** addressing, Signature V4 according to the docs. One community tutorial says the default `s3v4` setting is not compatible and recommends older settings; it conflicts with the docs **[UNVERIFIED]**, so spike S1 settles it.
- rclone has `provider = Hetzner` (config: `type = s3`, `provider = Hetzner`, `region = <location>`, `endpoint = <location>.your-objectstorage.com`, `acl = private`) [src: rclone.org/s3]. It was added in rclone 1.72.0 according to the changelog [src: a search result; the changelog page was not opened]; Alpine 3.24 ships 1.75.2 [src: Alpine]. Hetzner's own guide still uses `provider = Other`.
- Not supported or limited: tagging, replication, notifications, restore, conditional PUT/DELETE on versioned buckets, `GetObjectAttributes`; `CopyObject` only within the same bucket; ACLs only as canned values at bucket creation. Multipart upload is not listed as limited and is recommended above 100 MB. HEAD, ListObjectsV2 and bulk delete are not documented either way **[UNVERIFIED]** (S1).
- **Versioning and Object Lock exist; R2 has neither.** Object Lock can be enabled only when the bucket is created and then forces versioning on for good. Lifecycle rules: expiration, `NoncurrentDays` for noncurrent versions (the only noncurrent option), abort incomplete multipart uploads (this last from a summary of the page). So a versioned bucket keeps overwritten and deleted objects until a lifecycle rule removes them: **real restore points on a cloud target**, paid for in storage. rclone can read old versions (`--s3-versions`, `--s3-version-at`) [general rclone knowledge, not re-verified] **[UNVERIFIED]**.
- **Credentials are per project.** "Each key pair is automatically valid for every bucket within the same project"; limiting a key to one bucket is done with a bucket policy; there is no key-level read-only setting [src: faq/s3-credentials]. A leaked key reaches every bucket in the project. Use a dedicated Hetzner project for HomeBackup. Contrast R2, where an object token can be scoped to one bucket.
- Limits: 100 buckets, 100 TB and 50 million objects per bucket, object names up to 1024 bytes, a 503 under overload. Maximum object size and multipart part limits: not found.
- Price (excl. VAT, product page, 2026-12-07): EUR 6.49 per month including 1 TB storage and 1 TB egress; extra egress about EUR 1 per TB; ingress and S3 requests free. Check the page again before quoting.

**Hetzner Storage Box** [src: Hetzner docs storage-box general, access-samba-cifs, access-ssh-rsync-borg; hetzner.com product page]
- Protocols: SFTP and SCP (port 22, always on), FTP/FTPS, SSH on port 23 (needs "SSH Support"), SMB, WebDAV, HTTPS; the product page also lists rsync over SSH, BorgBackup, restic and rclone.
- **SMB from outside Hetzner** needs "External Reachability" switched on. Encryption: "may not be automatically encrypted"; use the `seal` mount option. The docs' example is `mount.cifs -o seal,user=...,pass=... //uXXXXX.your-storagebox.de/backup <dir>`. Files of 4 GB or more need `-o cache=none`; FritzBox users must disable the NetBIOS filter. **HomeBackup's share target already passes free-text `mount_options` into `-o`** [code plans.py:24,35], so a Storage Box may already work as an SMB target with `seal`. Nobody has tried it (verification task in `release-0-6`). Risks [inference]: some ISPs block port 445, and SMB over the Internet is slow for many small files.
- **rsync over SSH** (port 23, OpenSSH-format key, no full shell: no pipes, no uploaded scripts; the docs show `--recursive` and `--delete` and do not mention `-a`; owner and group of uploaded files cannot be set). HomeBackup cannot use it as it is: the rsync policy refuses `-e` (it runs a program), the image has no `ssh` client [Dockerfile:16, read], and a private key plus known-hosts handling would be new secret-handling code. Not recommended.
- **rclone over SFTP** (`type = sftp`, port 22 or 23) would use the same rclone transport as the object-storage targets, with a host key pinned and a key or password in the generated config (rclone's sftp backend does not verify host keys unless given a known-hosts file, general knowledge **[UNVERIFIED]**).
- **Snapshots:** manual and automatic, 10, 20, 30 or 40 slots by plan; Hetzner-managed point-in-time copies of the box, restored in Hetzner's console. Whether they are reachable as a folder through SFTP or SMB: **[UNVERIFIED]**. HomeBackup would not see them.
- **Sub-accounts:** each only sees its own sub-directory and can be set read-only; up to 100. That is the Storage Box equivalent of a bucket-scoped token: a backup account limited to one directory, and a separate read-only one for restores.
- Price (excl. VAT, product page): BX11 1 TB EUR 3.20 per month, BX21 5 TB EUR 10.90, BX31 10 TB EUR 20.80, BX41 20 TB EUR 40.60; unlimited traffic; no minimum contract; locations Germany or Finland.

## 4. Goals, non-goals, anti-goals

**Goals**
- G1. A user adds a cloud bucket (R2: account id, jurisdiction, bucket, key; Hetzner Object Storage: location, bucket, key) as a target, tests it, and uses it for items like any other target (preview, dry run, run, schedule, hooks, history).
- G2. The same guarantees as today hold: no shell, argv-only, every argument of every program validated default-deny, no secret in argv, logs or API responses, sources stay read-only.
- G3. A failed or cancelled run leaves the bucket consistent (partial objects are never mistaken for complete ones) and says so.
- G4. Overlap between items on the same bucket prefix is judged like on drives.

**Non-goals (first cut)**
- Free-text S3 endpoints and providers other than the presets (R2, Hetzner Object Storage) in the first cut; another provider is later one more preset (D2).
- Client-side encryption (`rclone crypt`) and restic-style repositories.
- User-written types on object targets (they declare no transport; section 5.3).
- Lifecycle management, bucket creation, token management from inside HomeBackup.
- `rclone mount`.

**Anti-goals** (fails even if it "works")
- A run that ends "success" with nothing uploaded (finding 1a).
- A wrong or empty source emptying the bucket through `sync`.
- The secret access key readable in argv, the run log, an API response, the YAML file, a child process's environment dump, or a credentials file that was ever world-readable, even briefly. (The access key **id** is not secret; it is like an SMB username.)
- A multi-day upload silently starving every other backup.
- Quietly weakening the "sources are read-only" and "default-deny arguments" rules to make rclone fit.

## 5. Approaches and recommendation

### 5.1 How rclone gets into the engine

| | Idea | Verdict |
|---|---|---|
| A | `rclone mount` (FUSE) and keep rsync | **Rejected.** FUSE and device access in the container **[UNVERIFIED]**; rsync's write-temp-then-rename becomes copy-then-delete on an object store [general S3 knowledge]; mtime and permission loss; local cache disk; a hung mount blocks `umount` and the single worker. Keeps the engine unchanged and every failure mode new. |
| B | Core translates each rsync step into rclone | **Rejected.** Two filter languages (rsync anchored excludes vs rclone globs), `--relative`/`--files-from` semantics differ; every difference is a silent data-selection bug. |
| C | **Transport-aware built-in types.** The target says which transport it is; the core builds the transport's steps; a type declares which transports it supports and emits that transport's argv; one policy per transport. | **Recommended.** Same choke point (`build_plan`) and same default-deny idea, extended, not bypassed. |
| D | R2 only as the upload destination of an archive (feature 2) | Possible later as a consequence of the archive feature; does not cover "mirror my Immich". |
| E | rsync to a local staging folder, then rclone it up | **Rejected.** Doubles disk use; impossible for Immich-size data on an HA host. |

### 5.2 Recommended shape (C), not a plan

- **Target.** `kind` gains `"object"`. New optional fields on the one `Target` model: `provider` (`cloudflare` or `hetzner`), `endpoint`, `bucket`, `region` (R2: `auto`; Hetzner: the location). Keep `username` as the access key id and the write-only `password` as the secret, like shares; the UI labels differ. `rsync_flags` and `min_free_bytes` become optional for object targets (validator), because they mean nothing there. Old config files still load. **A downgrade is not harmless:** an older add-on reading a file that holds an `object` target fails validation, and at start-up there is no last good config to keep [code config.py:28 starts from an empty `Config()`; the keep-last-good path [config.py:31-47] only helps after a successful load]. The older add-on then runs with no items and no schedules (nothing is backed up) and `save()` refuses while the file is invalid [config.py:51-53]. Either DOCS says 'no downgrade once a cloud target exists', or `Config.version` is bumped so a guard can report the real reason (the `config-upgrade` capability in `release-0-6`). Decision D7.
- **Secret.** Store only the secret in `/data/secrets/<target id>.cred`, like share passwords, but **created with `os.open(..., O_CREAT | O_EXCL, 0o600)`**: today's `set_password` writes the file and then chmods it [config.py:71-72], which leaves a window at the default umask (the same gap exists for SMB credentials now; fixed in `release-0-6` hardening, and R2 must not copy it). At run time the runner writes `rclone.conf` into the per-run temp dir [runner.py:120] (same `O_EXCL`, 0600, deleted in `finally` [runner.py:196], plus a **start-up sweep of `/data/tmp`** so a crash does not leave it behind) and substitutes a `{rclone_config}` placeholder in argv, the way `{device}` is substituted today [runner.py:132]. The plan preview shows the placeholder. The `CMD` log line shows the substituted path [runner.py:132 `shown`], which is a path, not content, and harmless. The placeholder is accepted **only** as the value of `--config=`, once. `{file:name}` is today allowed only for `rsync --files-from` [plans.py:99-104], so rclone's `--files-from0` needs an explicit change there, with its own test.
- **Steps.** Core before: none (no find, no mount). A `df` step does not exist for object targets (no quota API; `min_free_bytes` is ignored; the Item check shows no free-space line). Type steps: `rclone copy` (copy-only in the first cut, 5.4). Core after: none. **Prerequisite refactor:** give each step an explicit role (`core: "umount"` and so on) so the runner no longer infers "last step = umount" (finding 1a).
- **Programs per transport.** `ALLOWED` gains `rclone`. The set a type may use depends on the target: mounted targets `("rsync", "find")`, object targets `("rclone", "find")`. The rule "one policy for every type" stays true: one policy function, parameterised by transport. A type declares `"transports": [...]` in `type.json` (default `["rsync"]`; extra keys are tolerated by the loader today) and an item whose type does not list the target's transport gets `type_transport_unsupported`. Built-in `rsync` (Generic) and later `immich` list both. Existing user types keep working on drives and shares and cannot be selected on R2, until an authoring section for rclone exists and has been proven.
- **rclone policy** (new `rclone_error`, default-deny like `rsync_error` [policy.py:79-103]). Subcommands: `copy` (and later `sync`), `lsf`, `touch`, `deletefile` (the last three for Test target, core only). Options on an allow-list, valued options with `=`: `--config={rclone_config}` (core-injected only), `--dry-run`, `--use-json-log`, `--stats=`, `--stats-log-level=`, `--max-duration=`, `--bwlimit=`, `--transfers=`, `--checkers=`, `--exclude=`, `--files-from0 {file:name}`, `--size-only`, `--checksum`, `--update`, `--ignore-existing`, `--s3-chunk-size=`. Everything else is refused, in particular the ones that run programs, listen, or write to chosen paths (list in section 3), connection strings and any `-` option not on the list; **never `-L/--copy-links`** (it follows symlinks out of the source). Valued options are bounded, not just allow-listed: `--transfers`, `--checkers` and `--s3-chunk-size` have upper limits (memory is roughly chunk size times transfers, on a small HA host), and `--bwlimit` is parsed. Operands: rclone gets its **own strict parser**, not the rsync one. The source must be absolute, inside the item's source and resolved (no symlink out of it). The destination must be exactly `<fixed remote name>:<bucket>/<prefix>`: the remote name is chosen by the core (never by the user), the bucket and prefix segments are validated (character set, no empty, `.` or `..` segments, no leading or trailing slash), and anything that is a local path, a connection string (`:s3,...:`, `:s3:`) or contains `..` is refused. The endpoint is derived from the provider preset and validated against that provider's host pattern (R2: `<account id>.r2.cloudflarestorage.com`, or with `.eu.`; Hetzner: `fsn1`, `nbg1` or `hel1` followed by `.your-objectstorage.com`) so the field cannot point a root process at a LAN host or the Supervisor. `--backup-dir` (5.4) must be a **sibling** prefix, not inside the destination (rclone refuses overlapping backup-dir), and is counted in the overlap footprint.
- **Environment.** Add an `env` parameter to `Exec` [system.py:27 has none] and run rclone with an **allow-listed** environment (`PATH`, `HOME` set to a throwaway dir, nothing else inherited), so `SUPERVISOR_TOKEN` and any `RCLONE_*` variable (rclone reads options and whole remotes from the environment) are not inherited by the one allowed program that talks to the Internet. A test asserts the child's environment contains neither. This is hardening against a future policy hole; today's policy already blocks the options that could print it. Also settle in spike S2: TLS needs a CA bundle and the Dockerfile's `apk add` line has no `ca-certificates` [Dockerfile:16, read]; it may arrive as a dependency of another package, which nobody has checked. Proxy variables are deliberately not inherited; a user behind a proxy is a later feature.
- **Runner.** Add an `rclone` branch next to the `rsync` branch [runner.py:175-185]: parse the JSON stats lines for progress and totals (files, bytes, deletes), keep other log lines as text, hide raw stats lines from the log. Exit-code mapping **(proposal, D-detail)**: 0 success; 6 and 10 (and 8) warning ("partial, continues next run"); 5, 7 and everything else failure. With `--max-duration` use `--cutoff-mode=soft` so in-flight uploads finish instead of being cut mid-object (rclone's default cutoff is hard; this comes from the review and is to be confirmed against the rclone docs in spike S1). Whether exit 10 (time budget reached) should fire the item's hook, and which one, is part of D5. Cancel stays SIGTERM then SIGKILL; what rclone does on SIGTERM is unknown **[UNVERIFIED]** (spike S2).
- **Status and scheduling.** A TCP check to port 443 of the R2 endpoint says nothing: Cloudflare answers 443 from anywhere, so the status would always be OK and the scheduler's guard [scheduler.py:49] would never hold a run back, while `target_views` would open a connection per object target on every page load [store.py:317-320]. Proposal: object targets get **no network probe** in `target_status` (status `ok`, no free-space figure); a due item is submitted, and an unreachable bucket is a fast, readable failure of the run. A bad key is found by Test target or the run.
- **Test target.** `rclone lsf --max-depth=1 <remote>:<bucket>/<prefix>` (list), `rclone touch` on `.homebackup-probe`, `rclone deletefile` on it. Needs write, list and delete on objects, which "Object Read & Write" provides [src: R2 tokens]. No free-space figure.
- **Overlap.** `footprint()` must also read `rclone` steps; `case_sensitive()` returns true for object targets (object keys are case-sensitive [general S3 knowledge]). Parts are key-prefix segments. Footprints compare by **(endpoint, bucket)** first and key prefix second, not by target id: two targets that point at the same bucket with different ids must still be judged as overlapping, and `--backup-dir` prefixes count too.
- **UI.** Third segment "Cloud" in the Targets editor with an R2 preset (account id, jurisdiction, bucket, access key id, secret); Item editor hides free-space and mount-only parts; Plan preview glossary gets the rclone flags; every string in `en` and `nl`.
- **Docs and rules.** DOCS.md Privacy section, `openspec/config.yaml` context, ROADMAP cross-cutting rule: reworded to "no telemetry; outside connections only to storage endpoints you configure" (D4). Token advice in the UI and DOCS: a token limited to **one bucket**, "Object Read & Write", never an Admin token.

### 5.3 Why user types are excluded at first

A user type is code that emits argv. Giving it rclone means publishing a second authoring contract with a second set of rules and examples, and testing both against real rclone. The built-in types prove the transport first.

### 5.4 Deleting, versions and the bucket's growth

- First cut is **copy-only**: `Item.delete` on an object target is refused with a clear message. The bucket only grows (files deleted at the source stay in R2); lifecycle rules in Cloudflare cannot tell "deleted at source" from "current" **[inference]**.
- On R2 overwritten objects are lost (no versioning [src]); on Hetzner Object Storage a bucket with versioning keeps them as noncurrent versions (3.1), which are real restore points. For R2 a cheap partial fix exists: `rclone copy --backup-dir=<remote>:<bucket>/<prefix>/.replaced/<run date>` moves overwritten files aside [src: rclone docs]. It also gives restore (feature 3) something to restore.
- Later, mirror-delete via `sync` only with `--max-delete` and `--max-delete-size` caps, `--backup-dir`, the existing preflight/guard mechanism of the Immich type, and an overlap check. "Nothing is deleted if there was any error" is rclone's own behaviour for `sync` [src].
- An R2 bucket lock blocks overwrite and delete with HTTP 409 [src]: users who enable it for ransomware safety will see rclone failures. DOCS must say which lock settings work with copy-only.

### 5.5 Which target gets which path

| Target | Path | New work |
|---|---|---|
| Cloudflare R2 | rclone `type = s3`, `provider = Cloudflare` | The transport itself (approach C) |
| Hetzner Object Storage | rclone `type = s3`, `provider = Hetzner` | A preset and spike S1 for the quirks above |
| Hetzner Storage Box over SMB | The existing share target with `seal` | A verification task, a DOCS page, maybe a preset; **no new transport** |
| Hetzner Storage Box over SFTP | rclone `type = sftp` | A preset, host key pinning, a key or password in the generated config |
| Hetzner Storage Box over rsync/SSH | none | Not recommended (policy, no `ssh`, key handling) |

Recommendation (updated after D8: the product owner has a Storage Box): the first cut is the rclone transport, a Cloudflare R2 preset and a **Storage Box preset over SFTP**. SMB with `seal` stays the zero-cost route, checked in `release-0-6` (task 1.9): if it works from the owner's network it needs no new code, and the SFTP preset exists for networks where port 445 is blocked. A Hetzner Object Storage preset is not built (no account to verify it); it would be one more preset on the same transport later.

**rsync over SSH, reconsidered.** It is the Storage Box's native protocol and would keep every rsync feature (delta transfer, the filter language, Immich Recent, the runner's rsync branch), whereas rclone over SFTP is copy-only and per file. It still needs an `ssh` client in the image, a key pair and pinned host-key handling, a core-owned `-e` value that the policy accepts only when generated (the policy refuses `-e` today) and a new rsync destination form `user@host:path`. That is a second new transport next to rclone, and rclone is needed anyway for R2. So: SFTP through rclone first, and rsync over SSH only if the SFTP route proves too slow or too limited on the owner's box (spike S7 measures it).

### 5.6 Warnings when sensitive data is about to leave (answer to D4; a proposal to correct)

The product owner asked for warnings, not blocks. Proposal:
- **What counts as "leaving":** the target kind decides. A USB drive is local. A share is "network"; a share whose host is a private or local name (RFC 1918 address, `.local`, a single-label name) is LAN, any other host (for example `uXXXXX.your-storagebox.de`) is "Internet". Object and SFTP targets are always "Internet".
- **What counts as "sensitive":** by location and name, not by content (the add-on cannot know what is inside arbitrary files). `/homeassistant` is flagged because it holds `secrets.yaml`, `.storage` (including auth tokens) and certificates, in plain text [general HA knowledge]. `/backup` gets an information line: HA backups are encrypted only if encryption is on (the default, per HA docs); the add-on cannot tell for a given tar. `/media` and `/share` (Immich photos, documents) get a lower-level privacy note. A scan for known file names (`secrets.yaml`, `*.pem`, `*.key`, `.storage/auth*`) is a possible later addition, not part of the first cut.
- **Transport matters too:** an SMB mount to an Internet host without `seal` is plaintext over the Internet. That is a stronger warning than any source rule. (A Storage Box over SMB is exactly this case unless `seal` is set.)
- **Where the warning appears:** the Item editor when the combination is chosen; a banner in Plan preview; one acknowledgement per (item, target, source) combination, with hold-to-confirm, stored in the config with its date so that changing the source or the target asks again; the run log states "Data leaves your network: <what> to <where>".
- **Scheduled runs fail safe:** a scheduled run of a combination that has not been acknowledged does not start, and the item shows why. Otherwise a warning that nobody has seen would not be a warning.
- **Suggested remedies in the warning:** exclude the known secret files (a one-click preset exclude list), copy HA's encrypted backup tars instead of the config folder, and (later) client-side encryption with rclone `crypt`.
- Honest limit: this reduces mistakes; it does not make a cloud copy of `/homeassistant` safe.

## 6. Risks and open technical questions (each needs a spike or a test)

| # | Risk | Evidence | Handling |
|---|---|---|---|
| 1 | Step-role invariant in runner | [runner.py:121] | Prerequisite refactor with a failing test first |
| 2 | First upload blocks the queue for days | [DECISIONS.md], arithmetic above | `--max-duration` plus resume, or a decision to allow a parallel network lane (D5) |
| 3 | SIGTERM behaviour, partial multipart uploads | docs silent **[UNVERIFIED]**; R2 aborts after 7 days [src] | Spike S2 on real rclone; document what is left in the bucket |
| 4 | `HEAD` per object each run (Class B) | [src] | `--size-only` vs default is a decision per cost; a daily run of 200,000 files is 6 M Class B a month, inside the free 10 M **[inference]** |
| 5 | JSON stats parsing | [src] fields listed above | Parse defensively; `eta` may be null; a test fixture of real output |
| 6 | Immich Recent with `--files-from0` and `--exclude` semantics | [src: filtering] | Spike S1 compares the selected set against rsync's for the same tree |
| 7 | `acl = private` ignored or rejected | docs conflict **[UNVERIFIED]** | Spike S1; leave `acl` out of the generated config if R2 works without it |
| 8 | `SUPERVISOR_TOKEN` in the child's environment | [system.py:27-39] | `env=` minimal for rclone |
| 9 | Plaintext HA config in a cloud bucket | finding 4 | A plan-time warning when an object target's item source is under `/homeassistant`; recommend `/backup` tars (encrypted by default [src: HA backups doc]) |
| 10 | Image +115 MiB per arch, build time on a Raspberry Pi | [src: Alpine] | Measure in spike S2 |
| 11 | Time skew breaks request signing | [general S3 knowledge] **[UNVERIFIED for R2]** | Map the signature error to a readable message in Test target |
| 13 | rclone is the first program that talks to the Internet, and it runs as root in a `full_access`, privileged container: a policy hole would be remote exfiltration of `/data/secrets` and of the read-only mapped data, not just a local mistake | [config.yaml `full_access`], section 5.2 | Default-deny policy plus the strict operand parser, allow-listed environment, a test per refused option; look at running rclone as a non-root user with read access to the sources (spike S2) **[inference]** |
| 14 | Ransomware and token scope: anyone holding the token can overwrite and delete (no versioning); the token lives in `/data/secrets` and in HA backups | [src: R2 tokens, S3 API page] | Docs: bucket-scoped "Object Read & Write" token only; Cloudflare-side protections as DOCS advice; `--backup-dir` keeps one generation aside |
| 15 | First-upload operation count: one Class A per object plus one per multipart part; 200,000 objects is about $0.9 at $4.50 per million, 500 GB in 5 MiB parts about 100,000 more [inference, arithmetic, default chunk size not re-verified] | [src: R2 pricing] | Small money, but say it in DOCS; the free tier is 1 M Class A per month |
| 16 | Incomplete multipart uploads after a cancel or crash stay in the bucket and cost storage until they are aborted (7 days by default [src]) | [src: R2 lifecycle] | DOCS suggests a lifecycle rule; list them in Test target later |
| 17 | Hetzner keys are project-wide unless a bucket policy limits them; a leaked key reaches every bucket of the project | [src: Hetzner faq/s3-credentials] | A dedicated Hetzner project for HomeBackup (DOCS), a bucket policy where possible; risk 14 still applies |
| 18 | Hetzner Object Storage quirks (signature setting, HEAD, listing, multipart) are not documented clearly | [src: Hetzner docs; one community tutorial conflicts] **[UNVERIFIED]** | Spike S1 runs the exact rclone argv against a real Hetzner bucket, as for R2 |
| 12 | The R2 secret travels in HA backups of this add-on: `/data` is included in add-on backups, and `backup_exclude` would make a restore lose the secret [src: HA environment doc, Supervisor `apps/app.py`] | share passwords already live there today | State it in DOCS (HA backups are encrypted by default [src]); a lost secret is replaced by creating a new token, which is cheap; do not exclude `/data/secrets` |

## 7. Phasing (if approved)

- **R2-0 prerequisite:** explicit step roles in plans and runner; `Exec` `env`; no behaviour change. Tests prove the existing suites are unchanged.
- **R2-1 (0.9.0; the target kind is `cloud` with a provider; presets R2 and Storage Box over SFTP):** `object` target, secret handling, Test target, rclone policy, Generic rsync type on R2 (copy-only), runner branch, overlap, UI, docs and privacy wording, `FakeExec` simulation of rclone, policy table tests, spikes S1 and S2.
- **R2-2:** Immich Full on R2 (needs exclude mapping), `--max-duration` resume handling, `--backup-dir`.
- **R2-3:** Immich Recent on R2 (`--files-from0`), mirror-delete with caps.
- **Later, not planned:** `rclone crypt`, other S3 providers, user types on R2.

Test strategy: the same layers as 0.5 (policy table tests with rejected and accepted argv; plan builder tests per transport; runner tests with a recording fake that emits real captured rclone JSON; API tests for the target model and for the secret never appearing in any response or log), plus two real-world spikes that unit tests cannot replace: **S1** (rclone against a real R2 bucket or a local S3 server on a dev machine: argv shapes, selection parity with rsync, `acl`), **S2** (real HA OS, aarch64 if possible: image size and build time, SIGTERM cancel, network reachability from the add-on container).

## 8. Decisions needed from the product owner

- **D1. Answered:** Cloudflare R2, and also a Hetzner storage account. Still open: what must it protect: only HA's backup tars, the HA config, or also Immich? (Section 1.)
- **D2. Answered by D1:** a general cloud target with provider presets and no free-text endpoint in the first cut. Revised after D8: the presets are Cloudflare R2 (S3) and a Hetzner Storage Box (SFTP); a Hetzner Object Storage preset is a later one-line addition.
- **D3.** Copy-only first (my recommendation), or mirror-delete from the start?
- **D4. Answered:** warn when sensitive data is about to leave, as in 5.6. Still open: reword the "nothing leaves the host" rule as in 5.2; and whether any case should be blocked rather than warned (my proposal: nothing is blocked, but plaintext SMB to an Internet host and anything under `/homeassistant` need hold-to-confirm).
- **D5.** Keep one run at a time and use a time budget with resume, or allow network uploads in parallel with local runs (a change to DECISIONS.md "Concurrency")?
- **D7.** Downgrade stance: document "no downgrade once a cloud target exists", or bump `Config.version` and rely on the guard (5.2, Target)? My call: bump the version, as it costs one line and makes the failure explain itself.
- **D6. Answered:** its own 0.x version (0.9.0) before the 1.0 final check. My ordering call, open to correction: archives (0.7.0), then restore (0.8.0), then this, because restore needs versioned points first and this is the most security-sensitive feature, so it benefits from the untrusted-content and warning rules the others establish. Restore from the cloud is part of this version.
- **D8. Answered (2026-12-07):** a Hetzner **Storage Box**. First cut: SFTP through rclone; SMB with `seal` is checked in `release-0-6`; rsync over SSH only if S7 shows SFTP is too slow or limited.

## Sources opened on 2026-12-07

Hetzner (added after the product owner's answer): docs.hetzner.com storage/object-storage (supported-actions, faq/general, faq/buckets-objects, faq/s3-credentials, getting-started/using-s3-api-tools), storage/storage-box (general, access/access-samba-cifs, access/access-ssh-rsync-borg), hetzner.com/storage/object-storage and /storage/storage-box; rclone.org/s3 (Hetzner section). Page ages and a few search-result summaries are noted where used.

Earlier research:

rclone: rclone.org/s3, /docs, /filtering, /flags, /rc, /commands (copy, sync, lsf, touch, deletefile). Cloudflare R2: developers.cloudflare.com/r2 (examples/rclone, api/s3/api, api/tokens, platform/limits, objects/upload-objects, buckets/bucket-locks, buckets/object-lifecycles, buckets/storage-classes, pricing, reference/data-location). Alpine: pkgs.alpinelinux.org (rclone, v3.24 community, x86_64 and aarch64), alpinelinux.org/releases. Home Assistant: home-assistant.io/common-tasks/general/backups (default backup encryption). Part of the rclone flags page was summarised rather than read verbatim; claims from it are limited to the option names listed.

## Review round (2026-12-07)

An independent adversarial review read this document against the code. Its findings were checked against the code before being used; every one that cited code held. Folded in above: the downgrade behaviour (no last good config at start-up), secret and temp-file permissions and the start-up sweep, environment allow-listing, `{rclone_config}` and `{file:}` placeholder rules, the strict rclone operand and endpoint rules, option bounds, `--backup-dir` placement, `--cutoff-mode=soft`, the status and page-load cost problems, overlap by (endpoint, bucket), and risks 13 to 16. Not yet decided or verified: the endpoint validator's exact host pattern (written from the Cloudflare docs at design time), whether rclone can run as non-root, `ca-certificates`, rclone's behaviour on SIGTERM and with `--cutoff-mode`.
