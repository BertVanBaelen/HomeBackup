# Design

## Context

State on 2026-12-08 (read in this repo; evidence in `docs/superpowers/specs/2026-12-07-r2-target-analysis.md`):

- `Target.kind` is `drive` or `share`; the plan is core steps (`blkid`/`mount`, `df`), type steps, then `umount`; the runner treats the last step as the unmount and never runs it in the loop. A plan without an unmount would skip its last real step and end as "success" with nothing uploaded. `release-0-6` task 3.11 replaces this with explicit step roles.
- Programs are `mount, umount, blkid, df, rsync, find`; types may run `rsync` and `find`. `rsync_error` refuses `host:path` sources and `rsync_target_as_source`. `real_exec` has no `env` parameter, so children inherit `SUPERVISOR_TOKEN`; it has no stdin parameter.
- Share passwords live in `/data/secrets/<id>.cred`, written and then chmodded (a window `release-0-6` task 3.9 closes). The per-run temp folder `/data/tmp/<run id>` exists but is not swept at start-up (same task).
- `target_status` opens a TCP connection per share on every page load; the scheduler submits a due item only when status is OK.
- The overlap check reads rsync steps only and decides case sensitivity by target kind.
- The container is `full_access` and privileged, so rclone, the first program that talks to the Internet, runs with wide local access: a policy hole would be remote exfiltration of `/data/secrets` and the mapped data.
- The product rule "nothing leaves the HA host" is stated in `openspec/config.yaml`, ROADMAP and DOCS Privacy.

Product-owner decisions of 2026-12-07: Cloudflare R2 and a Hetzner **Storage Box**; warnings when sensitive data leaves (warn, do not block); its own 0.x version after archives and restore.

## Goals / Non-Goals

**Goals:**
- A cloud target type that works like any other (preview, dry run, run, schedule, hooks, history, restore) for Generic items.
- The same guarantees as today: argv only, default-deny per option, no secret in argv, logs, API or environment, sources read-only, a run never "succeeds" without uploading.
- The user is told, and records that they accepted it, when data leaves the network.

**Non-Goals:**
- Hetzner Object Storage and other S3 providers (a later preset), free-text endpoints, mirror-delete, `--backup-dir` and versions, `rclone crypt`, Immich and user types on cloud targets, archive items on cloud targets, `rclone mount`, rsync over SSH, Storage Box snapshots, bucket or token management from inside HomeBackup.

## Decisions

### D1. rclone is a second transport; the target says which
The target kind says which transport it is; the core builds the transport's steps; the built-in `rsync` type declares which transports it supports; one policy function per transport sits at the same choke point (`build_plan`). Rejected (analysis 5.1): `rclone mount` (FUSE, rename semantics, a hung mount blocks the single worker), translating rsync steps into rclone (two filter languages, silent selection bugs), and staging on a local disk (no room on an HA host).

### D2. Two providers: R2 over S3 and a Storage Box over SFTP
Both go through rclone (`type = s3, provider = Cloudflare` and `type = sftp`). The product owner has a Storage Box, so that is the Hetzner preset; a Hetzner Object Storage preset would be one more entry and is not built because it cannot be verified. **rsync over SSH was reconsidered.** It is the Storage Box's native protocol and would keep delta transfer, the rsync filter language and Immich Recent, but it needs an `ssh` client, key and host-key handling, a core-owned `-e` value the policy accepts only when generated, and a new rsync destination form: a second new transport beside rclone, which R2 needs anyway. SFTP through rclone first; rsync over SSH only if spike 1.4 shows SFTP is too slow or too limited. SMB with `seal` stays available with no new code (`release-0-6` 1.9).

### D3. One `Target` model with a provider
`kind: cloud` plus `provider`. Cloudflare: `account_id`, `jurisdiction`, `bucket`, access key id in `username`, write-only secret. Storage Box: `host`, `username`, write-only password, `host_key`, base folder. The endpoint is derived from the provider (R2: `<account id>.r2.cloudflarestorage.com`, or with the EU/FedRAMP infix; Storage Box: host matching `u\d+(-sub\d+)?\.your-storagebox\.de`) and validated, so the field cannot point a root process at a LAN host or the Supervisor. `rsync_flags` and `min_free_bytes` become optional for cloud (a validator requires them for drives and shares). `Config.version` is bumped so an older add-on reports why it will not load the file (analysis D7): the older add-on would otherwise run with an empty configuration and refuse saves.

### D4. Secrets: a 0600 credentials file, a generated config, one placeholder
The secret is stored like share passwords but created with `O_CREAT|O_EXCL`, mode 0600 (the helper from `release-0-6` 3.9). At run time the core writes `rclone.conf` into the run's temp folder (exclusive, 0600, removed in `finally`, swept at start-up) and substitutes `{rclone_config}`, accepted **only** as the value of `--config=`, once. For SFTP, rclone wants the password in its reversible "obscured" form; the core obtains it once with `rclone obscure -` fed through stdin (a core-only fixed argv, output captured by the core and never logged) and stores the obscured form in the credentials file. That needs an `Exec` stdin and capture capability. Obscured is not encrypted: the file's protection is the mode, the same as a share password. Fallback if spike 1.4 finds `obscure -` unusable: the user pastes a private key. Secrets travel in HA backups of this add-on, as share passwords do today; `/data/secrets` is not excluded (excluding it would lose credentials on restore) and DOCS says so.

### D5. rclone policy, operands and environment
`rclone_error` follows the rsync policy's shape. Subcommands: `copy`; `lsf`, `touch`, `deletefile` (Test target, core only); `obscure -` (core only). Options on an allow-list with `=` values: `--config={rclone_config}`, `--dry-run`, `--use-json-log`, `--stats=`, `--stats-log-level=`, `--max-duration=`, `--cutoff-mode=soft`, `--bwlimit=`, `--transfers=`, `--checkers=`, `--exclude=`, `--size-only`, `--update`, `--ignore-existing`, `--s3-chunk-size=`. Bounded: numeric options have upper limits (memory is roughly chunk size times transfers on a small host). Never `-L`. Its own operand parser, not rsync's: a fixed remote name chosen by the core, validated segments, refuse local paths and connection strings. The environment is allow-listed (`PATH`, a throwaway `HOME`), so `SUPERVISOR_TOKEN` and `RCLONE_*` are not inherited; this is hardening against a future policy hole. TLS needs `ca-certificates` in the image. Whether rclone can run as a non-root user with read access to the sources is spike 1.2; if it can, that is a further containment.

### D6. Copy-only, Generic items only
`rclone copy` only. `delete` and `compress` on a cloud item are refused. A wrong or empty source therefore cannot empty the bucket or the Storage Box, which matters because an R2 token that can write can also delete and R2 has no versioning. The bucket only grows; DOCS explains lifecycle rules and the Storage Box's own snapshots. Items of other types are refused with a message: Immich Recent needs `--files-from0` and exclude mapping that have not been proven against real rclone, and user types would need a second authoring contract.

### D7. A time budget instead of a parallel network lane
The queue stays one run at a time. A cloud target has a run budget (default six hours, a call for the product owner) applied as `--max-duration` with `--cutoff-mode=soft`, so in-flight uploads finish. Exit 10 is Warning, "partial, continues next run". Reason: a first upload of hundreds of GB at home upstream speeds takes days and would starve every USB backup; a parallel lane would change `docs/DECISIONS.md` "Concurrency" and is a bigger step. Exit mapping: 0 Success; 6, 8, 10 Warning; 5, 7 and the rest Failure (to confirm against real output in spike 1.1).

### D8. No network probe in the status check
`target_status` for a cloud target returns OK without a connection: a TCP check to port 443 says nothing (Cloudflare answers from anywhere), and a connection per target per page load would be new load. A due item is submitted and an unreachable provider is a fast, readable failure. Test target does the real check (list, write, delete a probe object; for the Storage Box also the host key).

### D9. Warnings: a classification module and stored acknowledgements
A small pure module classifies a target (local, LAN, Internet) and a source (flagged by location). The combination decides whether a warning is needed. Acknowledgements are stored in the config next to the item (target id, source, date). The scheduler refuses to start a scheduled run of an unacknowledged new combination and the item says why. **Items that existed before this version are grandfathered**: they keep running, show the warning as needing attention, and are treated as acknowledged-pending, because silently stopping existing backups on upgrade would be worse than the warning it adds. This is my call; the analysis proposed fail-safe for all and is revised here.

### D10. Restore from the cloud reuses the restore flow
`add-restore` defines the dialog, the dry run, the confirmation, the undo folder and the restore policy. Here the restore policy gains an rclone variant: `rclone copy <remote>:<prefix> <source root>` with `--backup-dir` pointing at the undo folder (to be verified for a local destination in spike 1.2) and `--dry-run --use-json-log` for the counts. Object names are untrusted; spike 1.5 plants names with `..` and absolute paths.

### D11. The privacy rule is reworded in three places
DOCS Privacy, `openspec/config.yaml` and the ROADMAP rules change to "no telemetry; outside connections only to storage endpoints you configure". The user-facing warning model (D9) is what keeps the reworded rule honest.

### D12. What the spikes changed (2026-12-26, see `spikes.md`)
- **Restore does not let rclone write into a source** (replaces the copy step of D10). rclone follows a folder link in the destination and writes outside it. The restore fetches with `rclone copy --compare-dest=<source>` into an empty core-owned staging folder, and the staging folder is applied by the restore engine that `add-restore` already uses for archive items (same link checks, undo folder, nothing deleted). Object storage keeps no permissions or owner, so the apply step does not copy them.
- The backup copy passes `--local-no-check-updated`, so HA's live files do not fail a run.
- The R2 configuration sets `no_check_bucket = true`, so a bucket-scoped token never tries to create the bucket.
- The policy allows only the options the core emits. `--bwlimit`, `--transfers`, `--checkers`, `--s3-chunk-size`, `--exclude` (but for the one fixed pattern of D13.17), `--size-only`, `--update` and `--ignore-existing` are not built (nothing sets them), so they are refused like any other option.
- A link inside a source is never followed (rclone skips it with a notice). The plan is refused when the source itself resolves outside the mapped roots; the tree is not scanned for links.

### D13. Rulings made while planning and building (2026-12-26)
What the spec left open, as built. Where a review changed a ruling, the text is the later one. The product owner has not confirmed them (task 13.1).

1. **Unreachable provider.** `--contimeout=10s --timeout=60s --low-level-retries=3` are added to the options of D5, `--retries` (3) stays at rclone's default: without them a dead route holds the queue for very long. About 3 minutes for a black hole is calculated, not measured. A server that accepts and then says nothing (stand-in): about 12 minutes for a backup and 30 per item for a restore over S3, 3 over SFTP; with rclone's default `--timeout` of 5 minutes it was 1 to 2.5 hours. Test target has an overall deadline of 50 s (`lsf` ran over 400 s against a silent S3 stand-in). Cost if wrong: constants.
2. **Vanishing files are Success, not Warning:** rclone's own second attempt repairs it. A file that shrinks during all three attempts still fails the run although the rest was uploaded.
3. **Exit mapping (changes D7).** 6, 8 and 10 are a Warning only when something was uploaded, or (10) nothing failed besides the budget; errors with nothing uploaded are a Failure, because nothing "partial" happened and a Warning would advance the last good run. Exit 10 is judged by rclone's lines about a failed file or folder, not by its error count, which also holds harmless errors of a clean budget stop. `--max-duration` applies per attempt, so a run with failing files can take about 3 times the budget.
4. **Environment and stdin.** `real_exec` itself gives every rclone child `{"PATH", "HOME": "/nonexistent"}`; there is no `env` parameter a caller could forget. Only `stdin` became a parameter.
5. **SFTP port 23**, as in the owner's script.
6. **What needs an acknowledgement:** an Internet target with a source under `/homeassistant`; and any source on an SMB or NFS share on an Internet host without `seal`. `/backup`, `/media` and `/share` to the Internet show a note and need none. LAN targets and drives need none. Every backup run to an Internet target logs that data leaves.
7. **The acknowledgement stores where the target pointed** (`where`), so another bucket or host, or removing `seal`, asks again. For an unencrypted share it starts with `not encrypted: `, in front, so that no share name can forge it. A yes for the unencrypted share also covers the same share with `seal` added.
8. **Existing items.** Loading a file with config version below 3 gives each item that needs a warning an acknowledgement without a date: it keeps running and shows as pending. A hand-written file without `version` counts as new. Items on a cloud target are never treated as existing (no older version had them).
9. **Acknowledging needs a saved item.** The editor's hold button saves and then acknowledges. `Item.ack` is server-owned: a value in a request body is ignored.
10. **No budget on a restore:** half a restore is worse than a long queue. Any non-zero exit of a fetch refuses that item and nothing of it is applied.
11. **An item needs a folder on a cloud target** (`target_path` `/` is refused), and its source must be a folder (rclone would copy a single file into the folder).
12. **Overlap on a Storage Box:** a sub-account's own root cannot be compared with the main account. Shortcut comment and a DOCS line.
13. **Dry-run lines per object are not written to the run log**; the counts come from the statistics.
14. **Changing a target's kind, provider or protocol without a new password forgets the old one**, so a NAS password is never sent to a provider.
15. **Restore details.** The fetch compares with `--compare-dest=<source>/` (rclone strips blanks from the end of the value without the slash), the apply step copies everything in staging (`--modify-window=-1`), and a name that is a file on one side and a folder on the other refuses the whole item.
16. **`core` is a reserved type id:** it marks HomeBackup's own steps, which skip the type allow-list.
17. **Unfinished uploads.** An interrupted SFTP upload leaves its temporary file on the target. The backup names it with `--partial-suffix=.hb-partial` and a restore passes `--exclude=*.hb-partial`, so a truncated file never reaches a source and a user's own `x.partial` still does. The leftovers are not removed (copy only); DOCS says so.

**Where the spec cannot be met as written**
- *Remedy "exclude the known secret files":* Generic items have no exclude setting and the policy refuses `--exclude`, so for a cloud target the warning can only advise copying HA's encrypted backups. For a share it can name an `--exclude=` in the target's rsync flags, which does not apply to a compressed item (its tar step has no excludes); the warning says so.
- *LAN is only a private address, `.local` or a single-label name:* `nas.lan` or `nas.fritz.box` counts as Internet and gets the "unencrypted" warning. Built as specified; DOCS says to use the address or `.local`.
- *"Fast" failure of an unreachable provider:* see ruling 1.
- *Image check on both architectures (2.2):* CI builds amd64 only; aarch64 stays open.

## Risks / Trade-offs

- **A policy hole in rclone is remote exfiltration.** Mitigation: default-deny allow-list, strict operand parser, fixed remote name, validated endpoints, allow-listed environment, a test per refused option, security review in `release-1-0`.
- **Anyone holding the token can overwrite or delete** (R2 has no versioning). Mitigation: DOCS advises a bucket-scoped "Object Read & Write" token and Cloudflare-side protections; for the Storage Box a sub-account limited to one directory and the box's snapshots; copy-only items.
- **A first upload blocks the queue.** Mitigation: the time budget (D7).
- **Storage Box SFTP behaviour is unverified** (host key pinning with rclone, hashes without a shell, per-file overhead, long and non-ASCII names). Mitigation: spike 1.4 on the owner's box; fall back to SMB with `seal` or reconsider rsync over SSH.
- **Time skew breaks request signing.** Mitigation: map the signature error to a readable message in Test target.
- **Image growth:** rclone is about 115 MiB installed per architecture (Alpine 3.24 package). Mitigation: measured in spike 1.2; the image pipeline in `release-1-0` accounts for it.
- **Incomplete multipart uploads stay in the bucket** after a cancel or crash and cost storage (R2 aborts after 7 days by default). Mitigation: DOCS suggests a lifecycle rule.
- **Grandfathering means an existing risky combination keeps running** until acknowledged. Mitigation: the banner and the needs-attention state; revisit if the product owner prefers fail-safe.
- **Plaintext HA config in a cloud bucket.** Mitigation: the strongest warning and the remedies (D9); `rclone crypt` is a later feature.

## Migration Plan

1. `Config.version` is bumped; 0.8.x files load unchanged, and existing share targets that now classify as Internet get the warning as needing attention, not a stop (D9).
2. Rollback: an older add-on refuses the newer file and reports why; remove cloud targets first to go back.

## Open Questions

- What must the cloud target protect: HA's backup tars, the HA config folder, or Immich? It decides the first real use and whether Immich support moves into 0.9.x.
- D7: the default six-hour budget and whether a parallel network lane is wanted instead (product owner).
- D9: fail-safe for new combinations only (as written), or for all?
- Whether SFTP is good enough on the owner's Storage Box, or rsync over SSH is needed (spike 1.4).
- Whether `rclone obscure -` reads stdin as documented (spike 1.4); the key-paste fallback otherwise.
