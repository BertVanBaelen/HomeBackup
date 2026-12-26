"""What is specific to a cloud target (Cloudflare R2, Hetzner Storage Box): validation and derived addresses.

The endpoint is derived, never typed, so a target cannot point a root process at a LAN host or the Supervisor.
Always `re.fullmatch`: `$` would let a trailing newline through, into the generated config.
"""

import posixpath
import re

from .models import Item, Message, Target

TEXT = r"[^\x00-\x1f\x7f-\x9f]+"  # any text without control characters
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
    return f"hb:{_base(t)}/{rel}" if rel else f"hb:{_base(t)}"


def budget(t: Target) -> int:
    """Hours one run may take."""
    return t.budget_hours or 6
