# Cloud targets (0.9.0) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Built-in `rsync` items can back up to, and restore from, Cloudflare R2 (S3) or a Hetzner Storage Box (SFTP) through rclone, and the user is told, and records, when sensitive data leaves the network.

**Architecture:** `cloud.py` holds everything provider-specific (validation, addresses, generated config, argv, exit codes, error texts). `build_plan` stays the one choke point: for a cloud target it emits one core `rclone copy` step instead of mount/df/type/umount. Restore fetches into the staging folder and hands over to the existing compare-and-copy rsync steps. `leaving.py` is a pure module that classifies data leaving; the acknowledgement is stored on the item.

**Tech Stack:** Python 3.12 / FastAPI / pydantic v2 / pytest; React + TypeScript + vitest; rclone 1.75.2, rsync 3.5.2 on Alpine 3.24.

**Spec:** `openspec/changes/add-cloud-targets/` (`proposal.md`, `design.md`, `specs/*/spec.md`, `tasks.md`, `spikes.md`). `design.md` D12 and `spikes.md` win over older wording there; the "Rulings" below fill what they leave open.

## Global Constraints

- **Scope:** built-in `rsync` items only; copy only; `delete` and `compress` are refused on a cloud target. Default budget 6 hours. No size-on-target or compression figure for cloud items: `run.stored_bytes` stays `None` and the Dashboard shows nothing, never `0 B`.
- **rclone never writes into a source.** Its only local destination is a staging folder that the add-on owns.
- **The policy accepts only what the core emits** (exact tokens). Exact argv, with `SRC` the item's normalised source and `REMOTE_PATH` = `hb:<bucket or base folder>/<prefix>`:
  - `LOG` = `--use-json-log --stats=1s --stats-log-level=NOTICE --contimeout=10s --timeout=60s --low-level-retries=3`
  - backup: `rclone copy SRC REMOTE_PATH --config={rclone_config} LOG --local-no-check-updated --partial-suffix=.hb-partial --max-duration=<n>h --cutoff-mode=soft` and, in a dry run, `--dry-run`
  - fetch: `rclone copy REMOTE_PATH STAGING --config={rclone_config} LOG --compare-dest=SRC/ --no-update-dir-modtime --exclude=*.hb-partial` and, in a dry run, `--dry-run` (`SRC` is here the real, resolved source folder)
  - probe: `rclone lsf hb:<root>`, `rclone touch hb:<root>/.homebackup-probe`, `rclone deletefile hb:<root>/.homebackup-probe`, each with `--config={rclone_config} --use-json-log --contimeout=10s --retries=1 --low-level-retries=1`
  - secret: `rclone obscure -`, secret on stdin; core only, never in a plan, never logged.
- **Generated config**, section `[hb]`, one `key = value` per line:
  - R2: `type = s3`, `provider = Cloudflare`, `access_key_id`, `secret_access_key`, `endpoint = https://<endpoint>`, `no_check_bucket = true`.
  - Storage Box: `type = sftp`, `host`, `port = 23`, `user`, `pass = <obscured>`, `known_hosts_file = <folder>/known_hosts`, `host_key_algorithms = <from the pinned key>`, `shell_type = none`, `md5sum_command = none`, `sha1sum_command = none`, `disable_hashcheck = true`. `known_hosts` holds one line: `[<host>]:23 <type> <base64>`.
  - **`known_hosts_file` is never optional:** without it rclone connects without checking the host key.
- **Real services:** tasks 1.1, 1.4 and 12.1 are run by the product owner with `openspec/changes/add-cloud-targets/spike_real_services.py` (leave that file as it is). Nothing here waits for them. What their results may change is in `cloud.py` only: `WARNING_EXITS`, `ERRORS`, `SFTP_PORT`, `config_text`.
- No new dependency except the Alpine packages `rclone` and `ca-certificates`. `TYPE_PROGRAMS` stays `("rsync", "find")`: a user type can never run rclone.
- A cloud backup step and its saved run have `role = None` (recognised by `argv[0] == "rclone"`), and the restore step role `fetch` is saved as `None` like the other restore roles, so an older add-on can still read `history.db`.
- Every new message code exists in `en` and `nl` `common.json` under `msg` (all strings land in Task 9; the backend tasks list their codes).
- **Tests.** Windows, from `homebackup/backend`: `.venv/Scripts/python.exe -m pytest -q -p no:cacheprovider` and `.venv/Scripts/python.exe -m ruff check`. Frontend, from `homebackup/frontend`: `npm test`, `npm run lint`, `npm run build`. `npm run a11y` and `npm run api:types` cannot run here (they download).
- **Linux** (POSIX tests and real rclone), from Git Bash; replace the last word to run one file:
  `MSYS_NO_PATHCONV=1 podman run --rm --network none -v "<repo>:/repo:ro" -v "<folder with the extra test packages>:/extra:ro" -w /repo/homebackup/backend -e PYTHONPATH=.:/extra -e PYTHONDONTWRITEBYTECODE=1 localhost/hb-cloud-spike python3 -m pytest -q -p no:cacheprovider tests`
- POSIX-only tests carry `skipif(os.name == "nt")`; tests that need the real program carry `skipif(shutil.which("rclone") is None)` next to it (CI has no rclone). Real tests start `rclone serve s3|sftp` on loopback and patch `cloud.s3_url`, `cloud.SFTP_PORT`.
- Never pip or npm install, no downloads. Do not push. `git add` explicit paths only (the working tree has a stray `NUL` file: never add it). Commit messages end with the implementing model's `Co-Authored-By:` line.

### Measured while planning (localhost/hb-cloud-spike, rclone 1.75.2, loopback servers, 2026-12-26)

- With **one** pinned key of type ed25519 or RSA, rclone fails with `knownhosts: key mismatch` against a server that also has an ECDSA key, because Go negotiates ECDSA first. With `host_key_algorithms` set to the pinned type it connects. For `ssh-rsa` the value is `rsa-sha2-512 rsa-sha2-256`.
- Fetching a prefix that **does not exist** on S3 exits **0** with `"listed":0`. On SFTP it exits 3, `directory not found`.
- 43 files vanishing and one shrinking during a copy: exit 0 with rclone's default 3 attempts ("Attempt 2/3 succeeded"), exit 1 with `--retries=1`. So the backup keeps the default `--retries`.
- `--compare-dest` prints and fetches only what differs, does not touch the source (also not its times), and works when that folder does not exist. The dry run's final `stats.transfers` equals the number of `"skipped":"copy"` lines. A dry run also prints other `skipped` lines (`set directory modification time`).
- A provider that swallows packets: a probe with the options above ends after 10 s (SFTP) or 20 s (S3). With the default low-level retries `lsf` was still busy after 170 s.
- A missing **local** source: exit 3, `Local file system at /x` in `object`, `directory not found` in `msg`. A source that is a link to a folder is followed. `rclone obscure -` prints one base64url line and nothing on stderr.

## Rulings (what the spec leaves open)

1. **Run time of an unreachable provider.** `--contimeout=10s --low-level-retries=3` are added to the options of D5; default `--retries` (3) stays. Why: without them a dead route holds the queue for a long time. Refused or unresolvable hosts fail in seconds; a black hole takes about 3 minutes (calculated, not measured). Cost if wrong: two constants.
2. **Vanishing files are Success, not Warning:** rclone's own second attempt repairs it. D7's exit mapping stays as written (6, 8, 10 Warning, the rest Failure). A file that changes size during all three attempts still fails the run although the rest was uploaded. Cost if wrong: `WARNING_EXITS`.
3. **Environment and stdin.** `real_exec` itself gives every rclone child `{"PATH", "HOME": "/nonexistent"}`, instead of an `env` parameter that a caller could forget. Only `stdin` becomes a parameter. Cost: none.
4. **SFTP port 23**, as in the owner's script. Cost if wrong: `SFTP_PORT`.
5. **Which combinations need an acknowledgement:** Internet target with a source under `/homeassistant`; and any source on an SMB or NFS share on an Internet host without `seal` (NFS is plaintext too). `/backup`, `/media` and `/share` to the Internet show a note and need none (the spec calls them "information line" and "privacy note"). LAN targets need none: that data does not leave the network. Every run to an Internet target logs that data leaves, also when only a note applies. Cost if wrong: one set, `NEEDS_ACK`.
6. **The acknowledgement also stores where the target pointed** (`where`), so editing a target to another bucket or host, or removing `seal`, asks again. One rule, no clean-up code. Cost: an extra hold after such an edit, and a scheduled run that waits for it.
7. **Existing items:** loading a file with config version below 3 gives each item that needs a warning an acknowledgement without a date (`at = None`): it keeps running and shows as pending. A hand-written file without `version` counts as new.
8. **Acknowledging needs a saved item.** The editor's hold button saves and then acknowledges; the plan preview only acknowledges. The API's `Item.ack` is server-owned: a value in a request body is ignored.
9. **No budget on a restore:** half a restore is worse than a long queue. Any non-zero exit of a fetch refuses that item, nothing of it is applied.
10. **An item needs a folder on a cloud target** (`target_path` `/` is refused): the spec wants `<bucket>/<prefix>` without empty segments.
11. **Overlap on a Storage Box:** a sub-account's own root cannot be compared with the main account. Shortcut comment and a DOCS line.
12. **Dry-run lines per object are not written to the run log** (rsync does not list them either); the counts come from the statistics.
13. **Changing a target's kind, provider or protocol without a new password forgets the old one,** so a NAS password is never sent to a provider.

**Where the spec cannot be met as written**
- *Remedy "exclude the known secret files":* Generic items have no exclude setting and the policy refuses `--exclude`, so for a cloud target the warning can only advise copying HA's encrypted backups. For a share it can name an `--exclude=` in the target's rsync flags.
- *LAN is only a private address, `.local` or a single-label name:* `nas.lan` or `nas.fritz.box` counts as Internet and gets the "unencrypted" warning. Built as specified; DOCS says to use the address or `.local`.
- *"Fast" failure of an unreachable provider:* see ruling 1.
- *Image check on both architectures (2.2):* CI builds amd64 only. aarch64 stays open in VERIFICATION.

## Review Focus

- Restoring from a bucket or prefix that is empty or was deleted: rclone says success, HomeBackup must say the folder is not there (Task 8).
- The user pins one host key and the Storage Box offers several types: it must connect, and a wrong key must fail before the password is sent (Task 3).
- The target is edited to another account, bucket or host after the acknowledgement, after the last backup or between dry run and restore: asked again, or refused (Tasks 7, 8).
- The source folder is gone: the run says the source is missing, not the bucket (Task 5).
- The provider swallows packets: Test target answers in under a minute (Task 6).

---

### Task 1: rclone in the image, `stdin` and a closed environment

**Model:** mid (sonnet).

**Files:** Modify `homebackup/Dockerfile`, `.github/workflows/ci.yml`, `homebackup/backend/homebackup/system.py`; every fake with an exec signature in `homebackup/backend/tests/` that a new keyword would break; Create `homebackup/backend/tests/test_exec_rclone.py`.

**Interfaces:**
- Produces in `system.py`: `"rclone"` in `ALLOWED`; `Exec.__call__(argv, on_line, stdout_to=None, stdin: bytes | None = None) -> int`, same for `real_exec` and `FakeExec.__call__` (callers pass `stdin` only when they have it, so existing fakes keep working).
- `rclone_line(line: str) -> tuple[dict | None, dict | None, str, str]`: `(stats, skipped, level, text)` of one `--use-json-log` line. `stats` = the `stats` object or `None`; `skipped` = the whole object when it has a `skipped` key, else `None`; `level` `INFO`, or `ERROR` for `error` and `critical`; `text` = `"<object>: <msg>"`, or `msg` without `object`. Not JSON, or JSON that is no object: `(None, None, "INFO", line)`.
- `rclone_stats(lines: list[str]) -> dict[str, int]`: `files` (`transfers`), `bytes`, `listed` of the last line in `lines` that has `stats`; `{}` when there is none.

- [ ] **Step 1: Write failing tests** in `test_exec_rclone.py`.
  - `rclone_line` and `rclone_stats` on real lines: a stats line (`{"level":"notice","msg":"...","stats":{"bytes":9,"transfers":2,"listed":12,"totalBytes":9,"eta":null}}` gives `files 2, bytes 9, listed 12`), a `skipped: copy` line, an error line with `object`, `plain text`, `[1]`.
  - POSIX, with a shell script named `rclone` first in `PATH` that prints `env` and then its stdin: with `SUPERVISOR_TOKEN`, `RCLONE_CONFIG`, `RCLONE_SFTP_PASS`, `XDG_CONFIG_HOME` and `HTTPS_PROXY` set in the parent, the child's variables minus those the shell adds itself (`PWD`, `SHLVL`, `_`) are exactly `PATH` and `HOME`, and `HOME` is `/nonexistent`; `stdin=b"s3cret"` arrives byte for byte; without `stdin` rclone reads end of file at once.
  - Another program (`df`) still inherits the environment as before.
- [ ] **Step 2: Run** on Linux → FAIL.
- [ ] **Step 3: Implement.** In `real_exec`: `env` for rclone as in ruling 3; the child's stdin is a pipe when `stdin` is given, `DEVNULL` for rclone without it, unchanged for the rest. Write and close the pipe before `_pump`; ignore `BrokenPipeError`.
- [ ] **Step 4: Image.** Add `rclone ca-certificates` to `apk add` with one comment line (rclone is for cloud targets, TLS needs the certificates). CI image job, after the tar step, a step "rclone and the CA certificates are in the image": `docker run --rm --entrypoint rclone homebackup-ci version` and `docker run --rm --entrypoint sh homebackup-ci -c 'test -s /etc/ssl/certs/ca-certificates.crt'`.
- [ ] **Step 5: Run** both suites and ruff → PASS (the unchanged existing suites are the proof that nothing else moved).
- [ ] **Step 6: Commit** `feat(system): rclone in the image, stdin and a closed environment (add-cloud-targets 2.1, 2.2)`.

### Task 2: Target model, validation, config version 3

**Model:** mid (sonnet).

**Files:** Create `homebackup/backend/homebackup/cloud.py`, `homebackup/backend/tests/test_cloud_target.py`, `homebackup/backend/tests/fixtures/homebackup-0.8.0.yaml`; Modify `models.py`, `config.py`, `plans.py`, `store.py`, `tests/test_upgrade.py`, `tests/fixtures/config_schema.json`.

**Interfaces:**
- Produces in `models.py`, `Target`: `kind` also `"cloud"`; `provider: Literal["cloudflare", "hetzner_storagebox"] | None = None`; `account_id: str | None = None`; `jurisdiction: Literal["default", "eu", "fedramp"] | None = None` (None = default); `bucket: str | None = None`; `host_key: str | None = None`; `folder: str | None = None`; `budget_hours: int | None = Field(None, ge=1, le=168)` (None = 6); `rsync_flags: str = ""`; `min_free_bytes: int = Field(0, ge=0)`; a model validator that refuses a drive or share whose `model_fields_set` lacks one of those two (`"rsync_flags is required"`). `host` and `username` are reused (`username` is the access key id for R2).
- Produces in `cloud.py`:
  - `target_error(t: Target) -> Message | None`; `secret_error(t: Target, secret: str) -> Message | None`; both `None` for a drive or share.
  - `address(t: Target) -> str`: the derived host name; `place(t: Target) -> tuple[str, ...]`: `(address, *segments of bucket or folder)`; `prefix(item: Item) -> str`: `posixpath.normpath(target_path).strip("/")`, `""` when nothing is left; `remote_path(t: Target, rel: str = "") -> str`: `hb:<bucket or folder>[/<rel>]`; `budget(t: Target) -> int`.
- Produces in `plans.py`: `item_error(item, target) -> Message | None`: for a cloud target `cloud_type{type}`, `cloud_delete`, `cloud_compress`, `cloud_path`, in that order; otherwise `compress_error(item, target)`. It replaces `compress_error` at its three call sites (`build_plan`, `save_item`, `check_item`); `compress_error` itself does not change.
- `config.SCHEMA_VERSION = 3`.
- Codes: `cloud_provider`, `cloud_account`, `cloud_bucket`, `cloud_key_id`, `cloud_host`, `cloud_user`, `cloud_host_key`, `cloud_folder`, `cloud_secret`, `cloud_type{type}`, `cloud_delete`, `cloud_compress`, `cloud_path`.

- [ ] **Step 1: Fixture first.** Before any model change, write `homebackup-0.8.0.yaml` with today's code: a script (not committed) that makes `Store.demo` on an empty folder and copies its `homebackup.yaml`. Add `"0.8.0"` to the versions in `test_files_written_by_released_versions_load_and_are_not_rewritten`.
- [ ] **Step 2: Write failing tests** in `test_cloud_target.py`.
  - Accept table. R2: account `"0123456789abcdef" * 2`, buckets `abc`, `my-bucket-1`, a 63-character one; endpoints `<account>.r2.cloudflarestorage.com`, `<account>.eu.r2.cloudflarestorage.com`, `<account>.fedramp.r2.cloudflarestorage.com`. Storage Box: `u123456.your-storagebox.de`, `u123456-sub1.your-storagebox.de`; users `u123456`, `u123456-sub1`; keys `ssh-ed25519 AAAA…`, `ecdsa-sha2-nistp256 AAAA…`, `ssh-rsa AAAA…==`; folders `homebackup`, `back ups/ha`.
  - Refuse table, each with its code: no provider; account with 31 characters, uppercase, a newline at the end, `x/../y`; bucket `ab`, `-ab`, `Ab`, `a_b`, `a.b`, `a/b`, 64 characters; key id with a space, a newline or `=`; host `192.168.1.2`, `localhost`, `supervisor`, `nas.local`, `u1.your-storagebox.de.evil.com`, `evil.com/u1.your-storagebox.de`, `u1.your-storagebox.de:22`, `u1.your-storagebox.de\n`, uppercase; user `root`, `u1 x`; host key empty, two lines, with a leading host name, unknown type; folder empty, `/abs`, `a/`, `a//b`, `.`, `a/../b`, one with a newline.
  - `secret_error`: R2 must match `[A-Za-z0-9/+=_-]{16,128}`; a Storage Box password is any non-empty text without control characters.
  - Items: `delete`, `compress`, type `immich`, a user type and `target_path` `/`, `.` on a cloud target each give their code, from `save_item` (`Refused`, HTTP 422 `{code, params}`), `check_item` and `build_plan`. `./docs//x/` gives the prefix `docs/x`.
  - A drive and a share without `rsync_flags` or `min_free_bytes` are refused, a cloud target without them is accepted, all from the API and from a YAML file.
  - A YAML file with an invalid cloud target is not loaded: the last good config stays and `config_status().message.code` is the code. Saving an invalid one: 422, the file unchanged.
  - Downgrade: with `config.SCHEMA_VERSION` patched to 2, a saved file with a cloud target gives `config_newer`, no items, and stays byte-identical.
- [ ] **Step 3: Run** → FAIL. **Step 4: Implement.** `re.fullmatch` everywhere, never `$`. `store.save_target` and `ConfigFile.load` (sets `self.message` and raises) call `target_error`. Rewrite the schema snapshot with the command its test prints.
- [ ] **Step 5: Run** the Windows suite and ruff → PASS.
- [ ] **Step 6: Commit** `feat(model): cloud targets and config version 3 (add-cloud-targets 3.1 to 3.3)`.

### Task 3: Secrets and the generated rclone config

**Model:** strongest (opus). Security-critical.

**Files:** Modify `cloud.py`, `config.py`, `store.py`, `main.py`, `system.py` (`FakeExec`), `tests/test_config.py`; Create `homebackup/backend/tests/test_cloud_secret.py`.

**Interfaces:**
- Consumes: Tasks 1 and 2.
- Produces in `cloud.py`: `SFTP_PORT = 23`; `s3_url(t) -> str` (`https://<address>`); `config_text(t: Target, secret: str, known_hosts: str) -> str`; `write_config(t: Target, secret: str, folder: Path) -> None` writes `folder/known_hosts` (Storage Box only) and `folder/rclone.conf`, both with `system._create_exclusive`; `with_config(argv: list[str], folder: Path) -> list[str]` replaces the one token `--config={rclone_config}` by `--config=<folder>/rclone.conf`; `async obscure(exec: Exec, secret: str) -> str | None` (`None` when the exit is not 0 or the last line is not `[A-Za-z0-9_-]{22,}`).
- Produces in `config.py`: `ConfigFile.secret(target_id: str) -> str | None`, the value after `password=` in the credentials file.
- Produces in `store.py`: `async Store.save_target(...)` (the two endpoints become `async def`); `Store._stored_secret(t: Target) -> str | None`: the saved secret, or `None` when `t` has no saved target or its `(kind, provider, protocol)` differs from the saved one.
- `FakeExec` for `obscure`: prints `OBSCURED-0000000000000000-<n>`, where `<n>` is the length of `stdin`; it never records stdin.
- Codes: `cloud_secret_failed`, `cloud_secret_missing`.

- [ ] **Step 1: Write failing tests.**
  - `config_text` equals the exact text of Global Constraints for R2 (three jurisdictions) and for a Storage Box with each key type; `host_key_algorithms` is the key's type, `rsa-sha2-512 rsa-sha2-256` for `ssh-rsa`. A Storage Box config **always** has a `known_hosts_file` line: one test with that name, asserting it for every accepted host key.
  - `write_config`: both files exist with mode 0600 also under `umask 0` (POSIX); a second call on the same folder raises `FileExistsError`; a link planted at `rclone.conf` is not followed.
  - `with_config` changes only the whole token: not `x--config={rclone_config}`, not `{rclone_config}`.
  - Saving: R2 stores the secret, a Storage Box the obscured form (the clear one is in no file under the data folder); a refused or failed obscure (`cloud_secret`, `cloud_secret_failed`) leaves the config, the YAML file and the old credentials file unchanged; an empty password keeps the old one; changing kind, provider or protocol without a password removes the credentials file (ruling 13).
  - Leaks: with `CLEAR-s3cret-value0`, save both kinds of target and read every GET endpoint, the 422 of an invalid save, the YAML file and the captured `homebackup` log at debug: neither the clear nor the obscured value is in any of them, nor in `store.exec.calls`.
  - Real rclone, SFTP on loopback, `SFTP_PORT` patched: `lsf` with the generated config and one pinned key works for each of the server's three key types; with another key of the same type it fails with `key mismatch`. The password `-pä ss"%` survives (the server is started with it).
- [ ] **Step 2: Run** both suites → FAIL. **Step 3: Implement.** In `save_target` do the awaits (obscure) before the first change to `self.cfg.config`, and look the target up again after them.
- [ ] **Step 4: Run** both suites and ruff → PASS.
- [ ] **Step 5: Commit** `feat(cloud): secrets and the generated rclone config (add-cloud-targets 3.4, 4.1)`.

### Task 4: rclone policy

**Model:** strongest (opus). Security-critical.

**Files:** Modify `policy.py`, `cloud.py`; Create `homebackup/backend/tests/test_policy_rclone.py`.

**Interfaces:**
- Produces in `policy.py`: `RCLONE_REMOTE = "hb"`; `RCLONE_CONFIG = "--config={rclone_config}"` (`cloud.py` imports both); `rclone_error(argv: list[str], remote: str, source: str | None = None, staging: str | None = None) -> Message | None`. Only `source` = the backup shape, `source` and `staging` = the fetch shape, neither = a probe.
- Produces in `cloud.py`: `copy_argv(t: Target, item: Item, dry_run: bool) -> list[str]`; `fetch_argv(remote: str, staging: str, source: str, dry_run: bool) -> list[str]`; `probe_argv(command: str, remote: str) -> list[str]`; exactly the lists of Global Constraints.
- Codes: `rclone_shape{reason}`; reused `argv_not_allowed{program, option, hint}`, `program_not_allowed`.

- [ ] **Step 1: Write failing tests**, parametrised, with `source="/share/docs"`, `remote="hb:bucket/docs"`, `staging="/data/tmp/r1/it1"`.
  - Accepted: every argv the three builders return (both providers, dry run and not, budgets 1, 6 and 168); a prefix with spaces, `:`, `é` and a leading `-` in a segment.
  - Refused with `argv_not_allowed` and `params["option"]` equal to the token, added to each of the three shapes: `-L`, `--copy-links`, `-l`, `--links`, `-v`, `-vv`, `-P`, `-n`, `--config=/data/x`, `--config`, `--password-command=x`, `--metadata-mapper=x`, `--sftp-ssh=x`, `--sftp-server-command=x`, `--s3-endpoint=x`, `--rc`, `--rc-addr=x`, `--log-file=/x`, `--backup-dir=/x`, `--cache-dir=/x`, `--temp-dir=/x`, `--combined=/x`, `--files-from=/x`, `--include-from=/x`, `--dump=auth`, `--cpuprofile=/x`, `--bwlimit=1M`, `--transfers=999`, `--checkers=9`, `--s3-chunk-size=1G`, `--exclude=x`, `--size-only`, `--update`, `--ignore-existing`, `--delete-during`, `--inplace`, `--no-check-certificate`, `--cutoff-mode=hard`, `--max-duration=0h`, `--max-duration=169h`, `--max-duration=06h`, `--max-duration=6`, `--max-duration=6h0m`, `--stats=0`, `--retries=99`, `--compare-dest=/other`.
  - Refused with `rclone_shape`: any other subcommand (`sync`, `move`, `delete`, `purge`, `rcat`, `cat`, `serve`, `mount`, `config`, `obscure`, `copyto`); an option before the subcommand; a repeated option; a missing obligatory option (each of `--config=…`, `--use-json-log`; `--max-duration`, `--cutoff-mode=soft`, `--local-no-check-updated` for a backup; `--compare-dest`, `--no-update-dir-modtime` for a fetch); options of the other shape; no, one or three operands; operands swapped; another source, `/share/docs/`, `/share/docs/../x`; staging `/share/docs`, or inside or above the source.
  - Destination, given both as operand and as `remote`: `/mnt/x`, `x`, `:s3:bucket/x`, `:local:/x`, `hb,endpoint=x:bucket/x`, `other:bucket/x`, `hb:`, `hb:/x`, `hb:bucket` for a copy, `hb:bucket/`, `hb:bucket//x`, `hb:bucket/../x`, `hb:bucket/.`, one with a newline or NUL.
  - A user type's plan with an rclone step gives `program_not_allowed_for_type`, on a drive and on a cloud target.
- [ ] **Step 2: Run** → FAIL. **Step 3: Implement** in the style of `restore_error`: a set of exact tokens per shape, one pattern for `--max-duration=([1-9][0-9]{0,2})h` with an upper limit of 168, `--compare-dest` compared for equality, then the operands. The remote path is checked in the policy itself, not trusted from the caller.
- [ ] **Step 4: Run** the Windows suite and ruff → PASS.
- [ ] **Step 5: Commit** `feat(policy): default-deny rclone policy (add-cloud-targets 5.1, 5.2)`.

### Task 5: Cloud plan and runner

**Model:** strongest (opus). A run must never end as success without its copy.

**Files:** Modify `plans.py`, `runner.py`, `cloud.py`, `system.py` (`FakeExec`); Create `homebackup/backend/tests/test_cloud_run.py`, `homebackup/backend/tests/test_cloud_real.py`.

**Interfaces:**
- Consumes: Tasks 1 to 4.
- Produces in `plans.py`: for a cloud target `build_plan` gives exactly one step: `origin "core"`, `role None`, `title step_cloud_copy`, `why why_cloud_copy{place}` with `place = "/".join(cloud.place(target))`, argv from `copy_argv`. It goes through the same loop as every plan; there an rclone argv must pass `rclone_error` and `origin == "core"`. The type's `steps` is not called.
- Produces in `cloud.py`: `WARNING_EXITS = {6, 8, 10}`; `ERRORS: list[tuple[re.Pattern, str]]`; `problem(t: Target, lines: list[str], code: int) -> Message`: the first pattern in table order that matches any line, otherwise `rclone_failed{exit_code}`. Table, in this order:
  - `Local file system at` → `cloud_source_missing`
  - `knownhosts:` → `cloud_host_key_refused`
  - `RequestTimeTooSkewed|RequestExpired|certificate has expired or is not yet valid` → `cloud_clock`
  - `unable to authenticate|InvalidAccessKeyId|SignatureDoesNotMatch|AccessDenied|StatusCode: 40[13]` → `cloud_credentials`
  - `NoSuchBucket|directory not found` → `cloud_place_missing{place}`
  - `dial |no such host|i/o timeout|connection refused|network is unreachable|request send failed` → `host_unreachable{host}` (existing code)
- Produces in `runner.py`: `_step(..., on_skip: Callable[[str, int], None] | None = None)`. For rclone it feeds `self.progress` from statistics lines; calls `on_skip(object, size)` for each `skipped == "copy"` line; logs neither statistics nor `skipped` lines; and returns the last raw statistics line as the **last element of `lines`** (not in `st.output`, not in the log) for `rclone_stats`.
- `FakeExec` for `rclone copy`: a backup prints progress and a final statistics line with 1204 files and `rsync_bytes`; `exit_codes["rclone"]` and `on_call` work as for rsync.
- Codes: those above, `cloud_budget{hours}`, `rclone_partial{exit_code}`, `step_cloud_copy`, `why_cloud_copy{place}`.

- [ ] **Step 1: Write failing tests** in `test_cloud_run.py` (fakes).
  - Plan: one step, the exact argv for both providers; no `mount`, `df`, `blkid`, `umount`; dry run adds `--dry-run`; the argv holds the placeholder. A source link that leaves its root gives `source_resolves_outside_roots`. Plans of drives and shares are unchanged (existing tests).
  - Run: the copy is executed exactly once and decides the result; a plan without an unmount cannot end as success without it: if the exec raises, the run is a failure. Exit codes 0 success; 6 and 8 warning `rclone_partial`; 10 warning `cloud_budget{hours: 6}`; 1, 2, 3, 4, 5, 7, 9 and 143 failure.
  - Each row of `ERRORS` with the real text from `spikes.md` and "Measured" gives its code; `is a file not a directory` gives `rclone_failed`; a missing source gives `cloud_source_missing`, never `cloud_place_missing`.
  - `files` and `bytes` come from the last statistics line, `deleted` is 0, `stored_bytes` is `None` and `ItemView.stored` is `None`; no statistics line at all gives 0 files. Progress follows `bytes`, `totalBytes`, `speed` and `eta` (`null` eta, `totalBytes` 0 and bytes above the total do not crash or pass 100 %).
  - The log and `st.output` hold no `"stats"` and no `Skipped copy`; an error line is there as text at level ERROR; the `CMD` line shows `{rclone_config}`.
  - The config exists while rclone runs and is gone after success, failure and cancel; no saved secret gives `cloud_secret_missing` and rclone never starts. After a simulated crash (files left in `tmp/<run id>`) a new `Store` removes them. The secret is in no log line and no run record.
  - Hooks, history and `half_restored` work for a cloud item as for a share.
- [ ] **Step 2: Write** `test_cloud_real.py` with fixtures for a loopback S3 and SFTP server (reused by Tasks 6 and 8), parametrised over both.
  - First run uploads all with times kept; the second transfers 0; a changed and a new file: 2; a file removed from the source stays on the target.
  - A link in the source to a folder with a secret: exit 0, nothing of it uploaded. An empty source: success, 0 files, the target unchanged.
  - Files that vanish and one that shrinks during the copy (as in "Measured"): success.
  - Dry run: nothing on the target, `files` equals what a run would copy.
  - A wrong S3 key, a wrong SFTP password and a stopped server: failure, nothing uploaded, no secret in the log.
  - Budget: `copy_argv` patched to use `--max-duration=1s` and the policy patched to allow it, with a source that takes longer: Warning `cloud_budget`, and the next normal run completes. Cancel mid-upload: `cancelled`, the next run completes.
- [ ] **Step 3: Run** both suites → FAIL. **Step 4: Implement.** In `execute`, before the rclone step: `tmp.mkdir(mode=0o700, parents=True, exist_ok=True)`, `write_config`, `with_config`; pass the unreplaced argv as `shown`. Warnings go through `notes.insert(0, …)`. `finally` already removes `tmp`.
- [ ] **Step 5: Run** both suites and ruff → PASS. **Step 6: Commit** `feat(cloud): plan and run a cloud backup (add-cloud-targets 4.2, 6.1 to 6.3)`.

### Task 6: Test target, status, overlap, scheduling

**Model:** mid (sonnet).

**Files:** Modify `store.py`, `overlap.py`; Create `homebackup/backend/tests/test_cloud_store.py`; Modify `tests/test_overlap.py`, `tests/test_scheduler.py`, `tests/test_cloud_real.py`.

**Interfaces:**
- Consumes: Tasks 2 to 5.
- Produces in `store.py`: `async _test_cloud(t: TargetIn) -> TargetTest`, called by `test_target` after the existing busy check. It uses its own folder `<data_dir>/tmp/test-<6 hex>/`, removed in `finally`; every argv passes `rclone_error`.
- Produces in `overlap.py`: `same_place(a: Target, b: Target) -> bool`: same id, or both cloud. `footprint` of a cloud target: one `Dest((*cloud.place(target), *segments of cloud.prefix(item)), False)`, without reading a plan. `case_sensitive` is true for cloud.

- [ ] **Step 1: Write failing tests.**
  - Test target: runs `lsf`, `touch`, `deletefile` in this order with the exact argv, returns `ok` with `free_bytes` `None` and `device` `None`; stops at the first failure with `cloud.problem(...)`; when `deletefile` fails the test fails. A typed password is used unsaved and leaves the saved credentials file unchanged; without a password the saved one; none saved, or the provider changed: `cloud_secret_missing` and no exec call. An invalid target (`target_error`) is reported as `problem`, without an exec call. The temporary folder is gone afterwards, also after an exception. No `mount`, `df` or `mkdir` below the mount root.
  - Status: `target_status` of a cloud target is OK without free bytes; `target_views` and a scheduler tick with a `port_check` that raises do not call it for a cloud target; a due cloud item is queued.
  - Overlap: two cloud targets with other ids on the same bucket and equal, child and parent prefixes are reported (`overlap_shared`, `overlap_duplicate`); another account, jurisdiction, bucket or `Docs` against `docs` are not; Storage Box base folder `a` with prefix `b/c` against base folder `a/b` with prefix `c` is; a cloud and a share target never are. `check_item` with a cloud target has no `free_space` line. Existing overlap tests are unchanged.
  - Real servers: Test target succeeds and leaves no probe object; a wrong key, a missing bucket, a missing base folder, a wrong host key and a stopped server give `cloud_credentials`, `cloud_place_missing` (twice), `cloud_host_key_refused`, `host_unreachable`; a listening socket that never accepts (backlog filled) gives `host_unreachable` in less than 60 s for both providers.
- [ ] **Step 2: Run** → FAIL. **Step 3: Implement**, with a `shortcut:` comment for ruling 11.
- [ ] **Step 4: Run** both suites and ruff → PASS. **Step 5: Commit** `feat(cloud): test target, status and overlap (add-cloud-targets 7.1 to 7.3)`.

### Task 7: Warnings and acknowledgements

**Model:** mid (sonnet); review with the strongest (a mistake silently stops backups or skips consent).

**Files:** Create `homebackup/backend/homebackup/leaving.py`, `homebackup/backend/tests/test_leaving.py`; Modify `models.py`, `config.py`, `store.py`, `scheduler.py`, `runner.py`, `main.py`, `tests/test_upgrade.py`, `tests/test_scheduler.py`, `tests/fixtures/config_schema.json`.

**Interfaces:**
- Produces in `models.py`: `Ack(BaseModel)`: `target_id: str`, `source: str`, `where: str`, `at: datetime | None = None` (None = pending: the item is older than the warnings); `Item.ack: Ack | None = None`; `Leaving(BaseModel)`: `where: str`, `warnings: list[Check]`, `state: Literal["note", "acknowledged", "pending", "needed"]`, `at: datetime | None = None`. `ItemView`, `Plan` and `ItemCheck` get `leaving: Leaving | None = None`.
- Produces in `leaving.py` (pure, no I/O): `target_class(t: Target) -> Literal["local", "lan", "internet"]`; `where(t: Target) -> str`: `"/".join(cloud.place(t))`, or `<protocol>://<host>/<share>` with `not encrypted: ` in front when plaintext; `NEEDS_ACK = {"leaving_homeassistant", "leaving_plaintext", "leaving_plaintext_nfs"}`; `look(item: Item, t: Target) -> Leaving | None`: `None` when the class is not `internet`. A stored `ack` counts only when `(target_id, source, where)` all match now.
- Warnings, strongest first: `leaving_plaintext{host}` or `leaving_plaintext_nfs{host}` (level error), `leaving_homeassistant` (error; its params have `cloud: 1` or `0` so the text can name the remedy that exists), `leaving_backup` (ok), `leaving_private` (ok).
- API: `POST /api/v1/items/{id}/acknowledge`, body `Acknowledge{source: str, where: str}`, returns `Item`; 409 `leaving_changed` when they are not the item's current ones; 404 for an unknown item. `Store.acknowledge(item_id, source, where) -> Item`.

- [ ] **Step 1: Write failing tests.**
  - `target_class`: drive local; cloud internet; share hosts `192.168.1.20`, `10.0.0.1`, `172.16.0.1`, `169.254.1.1`, `fe80::1`, `[fd00::1]`, `nas`, `NAS.local`, `nas.local.` are lan; `172.32.0.1`, `8.8.8.8`, `u123456.your-storagebox.de`, `nas.example.com`, `nas.lan`, `local.evil.com` are internet.
  - `look`, a table of source root by target: a drive and a LAN share give `None`; cloud with `/homeassistant` and `/homeassistant/www` is `needed`; cloud with `/backup` or `/media/x` is `note`; an Internet SMB share without `seal` is `needed` for every source and names `seal`; `vers=3.1.1,seal` is not plaintext; `noseal` and `sealed` are.
  - Keying: acknowledged → `acknowledged` with the date; another target, another source, the same target edited to another bucket or host, or `seal` removed → `needed`; renaming the target or item, or a new schedule → still acknowledged.
  - Saving: `ack` in the body of POST and PUT is ignored, the stored one is kept; the date is `store.clock()`; the YAML file holds it and a reload keeps it.
  - Upgrade: a version 1 or 2 file with `/homeassistant` on an Internet share gives `pending`, a scheduled run starts, the file is not rewritten by loading; after any save it is version 3 and still pending; acknowledging gives `acknowledged`; changing its target gives `needed`. An item that needs no warning gets no `ack`. A version 3 file or one without `version`: `needed`.
  - Scheduler: `needed` is not queued, tick after tick, and is queued on the first tick after the acknowledgement (one run, the missed slots collapse); `pending`, `note` and LAN items are queued; a manual run and a dry run of a `needed` item start, and saving it works.
  - Run log: for every Internet target the second line, before any `CMD`, names source, target name and `where` and contains `leaves your network`; level WARN when the state is not `note`; no such line for a drive or a LAN share.
- [ ] **Step 2: Run** → FAIL. **Step 3: Implement.** `ConfigFile.load` adds the pending `ack` only when the file's `version` is an int below 3. `save_item` copies the stored item's `ack`. Hosts: strip brackets and a final dot, lowercase, then `ipaddress` (`is_private or is_link_local`). Update the schema snapshot; the version stays 3 (0.9.0 is not released, the snapshot of Task 2 is this change's own).
- [ ] **Step 4: Run** both suites and ruff → PASS. **Step 5: Commit** `feat(leaving): warn when data leaves and record the consent (add-cloud-targets 8.1 to 8.4 backend)`.

### Task 8: Restore from a cloud target

**Model:** strongest (opus). It writes into live sources.

**Files:** Modify `restore.py`, `restore_run.py`, `models.py` (`Step.role` also `"fetch"`), `system.py` (`FakeExec`); Create `homebackup/backend/tests/test_cloud_restore.py`; Modify `tests/test_cloud_real.py`, `tests/test_restore_demo.py` when its item list changes.

**Interfaces:**
- Consumes: Tasks 3 to 6.
- Produces in `restore.py`:
  - `restore_plan` for a cloud target: no mount and no unmount; per item in a dry run `fetch` (with `--dry-run`); in a real run `fetch`, `compare`, `copy`, where compare and copy are today's rsync steps with staging as source (`restore_error` unchanged). Step texts `step_fetch{item}`, `why_fetch{item, place}`.
  - `flags(target, compress)`: a cloud target has no own flags, so `-r -t -l --safe-links`: no `-p -o -g`.
  - `read_fetch(objects: list[tuple[str, int]], dest: str) -> Compare`: the counting loop of `read_compare` moves into a helper over `(kind, type, size, name)` entries that both use; for an object, each parent folder not seen before is an entry of type `d` first. Behaviour of `read_compare` unchanged.
  - `_copied` for a cloud backup: `("cloud", source, remote path, place)`, `place` from the step's `why` params, so a target that now points at another account or host gives `restore_item_changed`.
- Codes: `step_fetch`, `why_fetch`, `restore_fetch_failed{exit_code}`; reused `restore_folder_missing{path}` and those of `cloud.problem`.

- [ ] **Step 1: Write failing tests** in `test_cloud_restore.py` (fakes; `FakeExec`: a fetch dry run prints `restored.txt`, 8 bytes, as `skipped: copy` with matching statistics, `listed` 1; a real fetch writes that file into staging).
  - Exact argv per role; no `mount`, `umount` or `blkid`; **no rclone argv in any plan has a source root as its local destination**; two items, oldest backup first.
  - Dry run: nothing written in the source, undo or staging folder; `create`, `replace`, `bytes`, and `space` for destination, undo and staging. A number of `skipped` lines that differs from `transfers` gives `restore_unreadable`.
  - `read_fetch`: new file, replaced file with its size in `old_bytes`, a file below a folder link with an absolute or `..` target sets `blocked`, a relative link counts as replaced, names with a newline or a literal `\#012`.
  - `listed` 0 with exit 0, and exit 3: `restore_folder_missing`, in the dry run and in the real fetch; nothing copied. Any other non-zero exit, 6, 8 and 10 included: the item fails with `cloud.problem(...)`, or `restore_fetch_failed` where that says `rclone_failed`; compare and copy do not run; the next item goes on.
  - Staging: 0700, created before the fetch, space checked before it with the dry run's numbers, removed after each item, failure and cancel. The config is gone at the end; a missing secret is `cloud_secret_missing` for the whole restore.
  - Stale: the target edited to another account, host, bucket or folder between dry run and start gives `restore_stale`; edited since the last good backup gives `restore_item_changed`. `restore_overlap` also sees an item of another cloud target on the same bucket (`overlap.same_place`).
  - The saved record has no `fetch` role; restores from drives, shares and archives are unchanged (existing suites).
- [ ] **Step 2: Real servers** in `test_cloud_real.py`, back up and then restore, both providers.
  - A changed (also newer) file is replaced and its old content is in the undo folder; a missing file and a missing source folder come back; a file only in the source stays; a second restore fetches nothing.
  - Times of unchanged source files do not move. A replaced file's mode is not the staging file's 0644 when it was 0600 before.
  - A folder link in the source that points outside: `restore_link_in_way`, nothing written outside. A folder in the backup with nothing to fetch over SFTP: success (`--no-update-dir-modtime`).
  - Hostile listing: a small fake S3 server in the test that lists `p/../evil`, `/p/evil`, `p/a/../../evil`, `p/ok`: only `ok` lands, nothing outside staging and source.
- [ ] **Step 3: Run** both suites → FAIL. **Step 4: Implement.** In `restore_run`: `_ready`'s `around` also compares the `why` of the item's rclone step (the dry run's recorded one against the new plan's); `umount` is the step with role `umount`, not the last one; `_check_source` runs only for a mounted target; the config is written right after `tmp` is created. For the staging space of a fetch use `seen.bytes` and `seen.create + seen.replace`.
- [ ] **Step 5: Run** both suites and ruff → PASS. **Step 6: Commit** `feat(restore): restore from a cloud target (add-cloud-targets 9.1)`.

### Task 9: Frontend, strings and API files

**Model:** mid (sonnet).

**Files:** Modify `homebackup/frontend/src/api/{openapi.json,schema.ts,client.ts}`, `src/test/api-sample.json`, `src/pages/{Targets,ItemEditor,PlanPreview,Dashboard}.tsx` and their tests, `src/i18n/{en,nl}/{common,editor,plan,targets,settings}.json`, `src/i18n/parity.test.ts`, `e2e/pages.a11y.ts`; Create `src/components/hb/LeavingBanner.tsx`.

**Interfaces:**
- Consumes: the API of Tasks 2, 6 and 7.
- Produces: `client.ts`: type `Leaving`; `useAcknowledge()` with `{ id, source, where }`. `LeavingBanner({ leaving, onConfirm?, confirmLabel? }: { leaving: Leaving; onConfirm?: () => void; confirmLabel?: string })`: the warnings, the state line (`acknowledged` with its date, `pending`, `needed`) and a `HoldConfirm` when the state is `pending` or `needed` and `onConfirm` is given.

- [ ] **Step 1: API files.** From the repo root: `homebackup/backend/.venv/Scripts/python.exe .github/scripts/gen_api.py homebackup/frontend/src/api/openapi.json` (with a path it runs no npm). Edit `schema.ts` by hand in the generator's style, as in 0.7 and 0.8. Regenerate `api-sample.json` with `scripts_sample.py`, then run `gen_api.py` again: it writes the openapi file differently.
- [ ] **Step 2: Write failing tests.**
  - Targets: a third segment **Cloud** with a provider choice. R2 shows account id, jurisdiction, bucket, access key id and secret, and the derived endpoint as text; Storage Box shows host, user, password, host key and base folder; both show the time budget in hours (6 for a new target) and the note that the secret cannot be read back. No mount options, rsync flags or minimum free space. The posted body has only that provider's fields, the rest `null`, plus `rsync_flags: ''`, `min_free_bytes: 0`. A 422 `{code}` shows its translated text. A card shows provider and `<bucket>` or `<host>/<folder>`, "OK" without free space. Test says "Listed, wrote and deleted a test file" and no free space. Drive and share bodies are unchanged except for the new fields being `null`.
  - Item editor: with a cloud target the delete and compress switches are off with their reason (`msg.cloud_delete`, `msg.cloud_compress`), an item that has one on can switch it off; the target label is "`<name>` · Cloudflare R2" or "· Storage Box"; the banner follows `check.leaving`; its hold button ("Hold to save and accept") saves and then posts the acknowledgement for the returned item with `check.leaving.where`; **Save** alone still works; an error of the second call is shown.
  - Plan preview: the banner with state and hold button, which posts for this item; for a cloud plan the flag list explains each rclone flag, the rsync-only texts are replaced ("Where the steps come from", the three results), the copy step is open on a phone, and there is no "`--delete` not used" row.
  - Dashboard: an item in state `needed` shows "Scheduled runs wait until you accept that this data leaves your network", `pending` shows "Sends sensitive data out of your network: please confirm", both linking to the plan preview; `note`, `acknowledged` and `null` show nothing; a cloud item has no size line and no `0 B`.
  - `parity.test.ts`: every code listed under "Codes" and "Warnings" in this plan exists in both languages.
- [ ] **Step 3: Run** `npm test` → FAIL. **Step 4: Implement** with the existing `Segmented`, `Select`, `Field`, `HoldConfirm`.
  - Texts to get right: `rclone_failed` says to press *Test target* for the reason; `cloud_budget` says the upload stopped after N hours and continues with the next run; `leaving_homeassistant` names `secrets.yaml`, `.storage` and certificates and advises copying Home Assistant's encrypted backups (`/backup`) instead, for a share also excluding the files in the target's rsync flags; `cloud_host_key` says to paste type and key without the host name.
  - Reword `plan.how_source` to "This backup does not write to the source." and `settings.private_text` to say that outside connections go only to the storage you configure. Correct `targets.subline`, `empty_body` and `guide.target_hint` to mention cloud storage.
  - `e2e/pages.a11y.ts`: a page "Cloud target sheet" whose `/targets` answer is mocked with one Storage Box target, in the way `freshInstall` mocks.
- [ ] **Step 5: Run** `npm test`, `npm run lint`, `npm run build` and the Windows backend suite → PASS. Quick check only: open the target sheet once in the running demo.
- [ ] **Step 6: Commit** `feat(ui): cloud targets and data-leaving warnings (add-cloud-targets 8.4, 10.1)`.

### Task 10: Docs, rules, release 0.9.0

**Model:** mid (sonnet).

**Files:** Modify `homebackup/{DOCS.md,README.md,CHANGELOG.md,config.yaml}`, `homebackup/backend/pyproject.toml`, `homebackup/frontend/{package.json,package-lock.json}`, `homebackup/frontend/src/api/openapi.json` (version), `README.md`, `docs/{ROADMAP,DECISIONS,VERIFICATION}.md`, `openspec/config.yaml`, `openspec/changes/add-cloud-targets/{design.md,tasks.md}`.

- [ ] **Step 1: Version** 0.9.0 in `config.yaml`, run `tests/test_versions.py` → FAIL naming the copies, change them → PASS.
- [ ] **Step 2: The rule**, in DOCS *Privacy*, `openspec/config.yaml` and the ROADMAP rules: "no telemetry; outside connections only to storage endpoints you configure". DOCS names cloud targets as the only outside connections and says HomeBackup itself sends nothing else. Then `grep -rniE "nothing leaves|talks to nothing|outside your|only runs|allowed programs"` over those files and both READMEs and correct each hit; add rclone to the lists of programs.
- [ ] **Step 3: DOCS**, a section *Cloud targets (version 0.9)*:
  - Setting up R2: a token for one bucket with "Object Read & Write"; whoever has it can also overwrite and delete, R2 keeps no versions. A lifecycle rule for incomplete multipart uploads.
  - Setting up a Storage Box: SSH support on, a sub-account limited to one folder, the base folder must exist, the host key from `ssh-keyscan -p 23 <host>` compared with the fingerprints Hetzner publishes; snapshots. SMB with `seal` as the alternative.
  - What runs there: Generic items, copy only, no delete, no Compress; the target only grows. Links are not followed or copied. Live files.
  - The budget, resumed first uploads and that a Warning counts as a good run, so a restore can be started from a first upload that is not complete.
  - Restore: the staging folder needs room for everything that is fetched, next to the destination and undo; owners and permissions do not come back.
  - Limits: no size on target (rclone does not report one), two targets on one Storage Box through a main and a sub-account are not recognised as one, an unreachable provider can hold the queue for a few minutes, `nas.lan` counts as Internet.
  - *When data leaves your network:* what each warning means, that nothing is blocked, that scheduled runs of new items wait, that older items keep running, what asks again.
  - *Upgrades, downgrades and backups:* cloud secrets travel in Home Assistant backups of this add-on; the Storage Box password is stored obscured, which is not encryption; config version 3 and how to go back to 0.8.0 (remove cloud targets, restore the older file).
- [ ] **Step 4: Records.** CHANGELOG 0.9.0 with a "Not checked yet" paragraph as in 0.8.0; ROADMAP phase 9 "built, real-device check open"; a DECISIONS row *Cloud targets* (rclone, copy only, budget, acknowledgement rule); the Rulings and the "cannot be met as written" list as D13 in `design.md`; tick finished tasks in `tasks.md` and leave 1.1, 1.4, 12.1 (owner, with `spike_real_services.py`), the aarch64 parts of 1.2 and 2.2, and 10.2 open with the reason.
- [ ] **Step 5: Run everything once:** both backend suites, ruff, `npm test`, `npm run lint`, `npm run build`, `gen_api.py` to a temporary file equal to the committed `openapi.json`, `openspec validate --all --strict` when the program is installed.
- [ ] **Step 6: VERIFICATION rows.** What Step 5 and the real-rclone tests showed (loopback servers, rclone 1.75.2, amd64) and one "Not done" row each for: a real R2 bucket (exit codes, error texts, token scope); a real Storage Box (port, host key, speed, long names); the add-on image with rclone on aarch64, its size and build time; upload, cancel, resume and restore on a real Home Assistant; TLS from the image; the accessibility matrix; CI on this branch.
- [ ] **Step 7: Commit** `feat: cloud targets, release 0.9.0 (add-cloud-targets 11.1 to 11.3)`.

---

## Spec coverage

| Spec requirement or task | Plan task |
|---|---|
| Target kind, provider fields, derived endpoint, config version (3.1 to 3.3) | 2 |
| Secrets, generated config (3.4, 4.1, 4.2) | 3, 5 |
| Options default-deny, operands (5.1, 5.2) | 4 |
| Minimal environment, image (2.1, 2.2) | 1 |
| Never success without uploading, budget (6.1 to 6.3) | 5 |
| Copy only, Generic only | 2, 5 |
| Test target, status, overlap (7.1 to 7.3) | 6 |
| Classification, acknowledgement, scheduler, run log, preview (8.1 to 8.4) | 7, 9 |
| Restore (9.1), hostile names (1.5) | 8 |
| UI, strings (10.1); accessibility (10.2) | 9; CI |
| Privacy rule, docs, release (11.1 to 11.3) | 10 |
| 1.1, 1.4, 12.1 | the owner, with `spike_real_services.py` |
