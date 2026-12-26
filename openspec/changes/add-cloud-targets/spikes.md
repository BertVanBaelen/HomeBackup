# Spikes against local stand-ins (2026-12-26)

rclone 1.75.2 from Alpine 3.24.4 (amd64), podman, no network. S3 stand-in: `rclone serve s3`; SFTP stand-in: `rclone serve sftp`; hostile listings: a small fake S3 server. **None of this replaces tasks 1.1 and 1.4 on the real R2 bucket and Storage Box.** Nothing here ran on aarch64.

## Image and process (1.2)
- `apk add rclone ca-certificates`: rclone 115 MiB, ca-certificates 207 KiB.
- `rclone obscure -` reads the secret from stdin; `rclone reveal` returns it unchanged.
- SIGTERM mid-upload: exit 143 at once, no object left in the stand-in. Real R2 keeps an incomplete multipart upload (not testable here).
- As a non-root user an unreadable source file gives exit 1, and HA's sources hold root-only files: rclone runs as root.
- `env -i PATH HOME` with `--config` is enough; nothing else is read from the environment.

## Copy (1.1, 1.3)
- Argv that works: `rclone copy <src> r:<bucket>/<prefix> --config=... --use-json-log --stats=1s --stats-log-level=NOTICE`.
- A second copy with nothing changed uploads nothing. Modification times survive on SFTP and S3.
- JSON log: one object per line with `level`, `msg`, `object`; statistics lines carry `stats` with `bytes`, `totalBytes`, `transfers`, `totalTransfers`, `checks`, `errors`, `speed`, `eta`, `transferring[]`. Dry run: one line per object, `"skipped":"copy"` (or `"move"` for a file that would go to `--backup-dir`) with `object` and `size`.
- Symlinks in the source are skipped with a `notice` and exit 0, wherever they point. Nothing is read through them.
- A file that grows while it is uploaded (HA's live database): **exit 6 and that file is missing**. With `--local-no-check-updated`: exit 0, the size known at the start is uploaded. A file that shrinks while uploading: exit 5.
- Exit codes seen: 0 ok; 1 bad key (copy), bad password, host key, missing bucket (copy); 3 missing bucket or folder (lsf), missing source; 5 endpoint refused (retries exhausted); 6 file changed; 10 `--max-duration` reached (`--cutoff-mode=soft`); 143 SIGTERM.
- An empty source exits 0 and deletes nothing.
- Generic items have no exclude setting (only a target's rsync flags can carry one, and a cloud target has none), so 1.3 has nothing to reproduce.

## Error texts (for readable messages)
- Wrong S3 key: `lsf` says `403 ... SignatureDoesNotMatch`. `copy` says the useless `is a file not a directory`, so a failed run must point at Test target.
- Missing bucket: `lsf` exit 3 `directory not found`; `copy` `404 ... NoSuchBucket`.
- SFTP: `knownhosts: key mismatch`, `knownhosts: key is unknown`, `ssh: unable to authenticate`.
- Unreachable: `request send failed ... dial`, exit 5.

## Restore (1.2, 1.5)
- **`rclone copy` into a folder that contains a symlink to another folder writes through the link**: it overwrote a file outside the destination, and `--backup-dir` did not keep the old one. A link to a *file* is replaced, not followed. So rclone must never write into an item's source.
- `rclone copy r:<prefix> <empty staging folder> --compare-dest=<source>` fetches only what differs by size and time, writes only into staging and leaves the source untouched (files under a link in the source are fetched into staging, not written through it).
- rclone ignores object names with `..`, `.` or a leading `/` components ("Entry doesn't belong in directory"); nothing was written outside the destination. Backslashes and RTL characters stay ordinary names.
- The `--compare-dest` fetch from **SFTP** exits 1 when a folder has nothing to fetch ("failed to set directory modtime: chtimes … no such file or directory"), although the files arrive. With `--no-update-dir-modtime` it exits 0. S3 does not show this.
- **Without `known_hosts_file` rclone connects over SFTP without checking the host key** (only a notice). The generated configuration must always set it.
- rclone refuses a `--backup-dir` that overlaps the destination.
- Restored files get mode 0644 and root ownership: object storage keeps no permissions.
