"""What is specific to a cloud target (Cloudflare R2, Hetzner Storage Box): validation, derived addresses, the
generated rclone config and the rclone commands.

The endpoint is derived, never typed, so a target cannot point a root process at a LAN host or the Supervisor.
Always `re.fullmatch`: `$` would let a trailing newline through, into the generated config.
"""

import os
import posixpath
import re
from pathlib import Path

from .models import Item, Message, Target
from .policy import RCLONE_CONFIG, RCLONE_NO_PARTIALS, RCLONE_PARTIAL, RCLONE_REMOTE, TEXT
from .system import Exec, _create_exclusive, rclone_line

SFTP_PORT = 23
BOX_USER = r"u[0-9]+(-sub[0-9]+)?"
FIELDS = {  # provider -> (field, pattern, code)
    "cloudflare": (("account_id", r"[0-9a-f]{32}", "cloud_account"),
                   ("bucket", r"[a-z0-9][a-z0-9-]{1,61}[a-z0-9]", "cloud_bucket"),
                   ("username", r"[A-Za-z0-9_-]{1,128}", "cloud_key_id")),  # the access key id
    "hetzner_storagebox": (("host", BOX_USER + r"\.your-storagebox\.de", "cloud_host"),
                           ("username", BOX_USER, "cloud_user"),
                           ("host_key", r"(ssh-ed25519|ssh-rsa|ecdsa-sha2-nistp(256|384|521)) [A-Za-z0-9+/]+={0,2}",
                            "cloud_host_key")),
}

WARNING_EXITS = {6, 8, 10}  # if any file was copied: some were not / a transfer limit / --max-duration reached
ERRORS = [(re.compile(pattern), code) for pattern, code in (  # the first one that matches any line wins
    # before "directory not found": it is the source that is gone, not the bucket
    ("Local file system at", "cloud_source_missing"),
    ("knownhosts:", "cloud_host_key_refused"),
    # before the credentials: a clock error is a 403 too
    ("RequestTimeTooSkewed|RequestExpired|certificate has expired or is not yet valid", "cloud_clock"),
    ("unable to authenticate|InvalidAccessKeyId|SignatureDoesNotMatch|AccessDenied|StatusCode: 40[13]",
     "cloud_credentials"),
    ("NoSuchBucket|directory not found", "cloud_place_missing"),
    ("dial |no such host|i/o timeout|connection refused|network is unreachable|request send failed", "host_unreachable"),
)]
# rclone's lines about a file it could not copy or a folder it could not read
FAILED = re.compile(r": (Failed to copy|partial file rename failed|corrupted on transfer|failed to open directory .*"
                    r"|failed to get info about directory entry .*|error reading (source|destination) (root )?directory): ")
CUT_OFF = re.compile("context deadline exceeded|max transfer duration reached")  # ... because the time budget ended


def target_error(t: Target) -> Message | None:
    """Why this cloud target cannot be used, or None. Drives and shares have no rules here."""
    if t.kind != "cloud":
        return None
    if t.provider is None:
        return Message(code="cloud_provider")
    for field, pattern, code in FIELDS[t.provider]:
        if not re.fullmatch(pattern, getattr(t, field) or ""):
            return Message(code=code)
    if t.provider == "hetzner_storagebox" and not all(
            s not in (".", "..") and re.fullmatch(TEXT, s) for s in (t.folder or "").split("/")):
        return Message(code="cloud_folder")
    return None


def secret_error(t: Target, secret: str) -> Message | None:
    if t.kind != "cloud":
        return None
    pattern = r"[A-Za-z0-9/+=_-]{16,128}" if t.provider == "cloudflare" else TEXT
    return None if re.fullmatch(pattern, secret) else Message(code="cloud_secret")


def address(t: Target) -> str:
    if t.provider != "cloudflare":
        return t.host
    infix = "" if t.jurisdiction in (None, "default") else f".{t.jurisdiction}"
    return f"{t.account_id}{infix}.r2.cloudflarestorage.com"


def _base(t: Target) -> str:
    return t.bucket if t.provider == "cloudflare" else t.folder


def place(t: Target) -> tuple[str, ...]:
    """Where the target points: host, then bucket or folder."""
    return (address(t), *_base(t).split("/"))


def prefix(item: Item) -> str:
    """The item's folder inside the bucket or base folder; "" when its target path names none."""
    p = posixpath.normpath(item.target_path).strip("/")
    return "" if p == "." else p


def remote_path(t: Target, rel: str = "") -> str:
    root = f"{RCLONE_REMOTE}:{_base(t)}"
    return f"{root}/{rel}" if rel else root


def s3_url(t: Target) -> str:
    return f"https://{address(t)}"


def config_text(t: Target, secret: str, known_hosts: str) -> str:
    """rclone.conf with the one remote `hb`; `secret` is what the credentials file holds (a storage box: obscured)."""
    if t.provider == "cloudflare":
        rows = {"type": "s3", "provider": "Cloudflare", "access_key_id": t.username, "secret_access_key": secret,
                "endpoint": s3_url(t), "no_check_bucket": "true"}
    else:
        kind = t.host_key.split(" ")[0]
        rows = {"type": "sftp", "host": t.host, "port": str(SFTP_PORT), "user": t.username, "pass": secret,
                "known_hosts_file": known_hosts,  # without it rclone connects without checking the host key
                # without it rclone may negotiate another of the server's keys than the pinned one, and refuse that
                "host_key_algorithms": "rsa-sha2-512 rsa-sha2-256" if kind == "ssh-rsa" else kind,
                "shell_type": "none", "md5sum_command": "none", "sha1sum_command": "none", "disable_hashcheck": "true"}
    for key, value in rows.items():
        if not re.fullmatch(TEXT, value):  # a line break would add options, and some of those run programs
            raise ValueError(f"rclone config: {key} must be one line of text")
    return f"[{RCLONE_REMOTE}]\n" + "".join(f"{key} = {value}\n" for key, value in rows.items())


def write_config(t: Target, secret: str, folder: Path) -> None:
    known_hosts = folder / "known_hosts"
    files = {folder / "rclone.conf": config_text(t, secret, known_hosts.as_posix())}
    if t.provider == "hetzner_storagebox":
        files[known_hosts] = f"[{t.host}]:{SFTP_PORT} {t.host_key}\n"
    for path, text in files.items():
        with os.fdopen(_create_exclusive(str(path)), "wb") as f:
            f.write(text.encode())


def with_config(argv: list[str], folder: Path) -> list[str]:
    return [f"--config={folder.as_posix()}/rclone.conf" if a == RCLONE_CONFIG else a for a in argv]


async def obscure(exec: Exec, secret: str) -> str | None:
    """The form in which rclone reads a password from its config (reversible: not encryption), or None."""
    lines: list[str] = []
    code = await exec(["rclone", "obscure", "-"], lines.append, stdin=secret.encode())
    return lines[-1] if code == 0 and lines and re.fullmatch(r"[A-Za-z0-9_-]{22,}", lines[-1]) else None


def problem(t: Target, lines: list[str], code: int) -> Message:
    """Why rclone failed, from what it printed. Statistics lines do not count: they hold the names of files."""
    text = [line for line in lines if rclone_line(line)[0] is None]
    found = next((c for pattern, c in ERRORS if any(map(pattern.search, text))), "rclone_failed")
    params = {"cloud_place_missing": {"place": "/".join(place(t))}, "host_unreachable": {"host": address(t)},
              "rclone_failed": {"exit_code": code}}
    return Message(code=found, params=params.get(found, {}))


def uploads_failed(lines: list[str]) -> bool:
    """After exit 10: did anything go wrong besides the time budget? The error count cannot tell: it includes the times
    of folders that were not made yet and listings that were cut off."""
    return any(FAILED.search(line) and not CUT_OFF.search(line) for line in lines)


def budget(t: Target) -> int:
    """Hours one run may take."""
    return t.budget_hours or 6


def _copy(source: str, dest: str, *options: str, dry_run: bool) -> list[str]:
    # a provider that swallows packets (--contimeout, --low-level-retries) or says nothing (--timeout, 5 minutes by
    # default and for every request again) must not hold the queue for very long
    return ["rclone", "copy", source, dest, RCLONE_CONFIG, "--use-json-log", "--stats=1s", "--stats-log-level=NOTICE",
            "--contimeout=10s", "--timeout=60s", "--low-level-retries=3", *options, *(["--dry-run"] if dry_run else [])]


def copy_argv(t: Target, item: Item, dry_run: bool) -> list[str]:
    """The backup: new and changed files, nothing is deleted. A file that changes meanwhile does not fail the run."""
    return _copy(posixpath.normpath(item.source), remote_path(t, prefix(item)), "--local-no-check-updated",
                 RCLONE_PARTIAL, f"--max-duration={budget(t)}h", "--cutoff-mode=soft", dry_run=dry_run)


def fetch_argv(remote: str, staging: str, source: str, dry_run: bool) -> list[str]:
    """The first half of a restore: what differs from `source` (the real, resolved folder) goes to `staging`.
    The slash after it keeps a folder name that ends in a blank whole: rclone strips blanks from the end of the value.
    What an interrupted upload left on a storage box is not a file of the user, and stays there."""
    return _copy(remote, staging, f"--compare-dest={source}/", "--no-update-dir-modtime", RCLONE_NO_PARTIALS,
                 dry_run=dry_run)


def probe_argv(command: str, remote: str) -> list[str]:
    """Test target: `lsf` of the root, or `touch` or `deletefile` of the probe file, whose full path is `remote`."""
    return ["rclone", command, remote, RCLONE_CONFIG, "--use-json-log", "--contimeout=10s", "--retries=1",
            "--low-level-retries=1"]
