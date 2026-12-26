"""Does an item's data leave the house or the local network, and did the user agree to that? (design D9) Pure: no I/O."""

import ipaddress
from typing import Literal

from . import cloud
from .models import Check, Item, Leaving, Message, Target
from .policy import under

NEEDS_ACK = {"leaving_homeassistant", "leaving_plaintext", "leaving_plaintext_nfs"}  # any other warning is a note
UNENCRYPTED = "not encrypted: "  # in front: a share can be named anything, so at the end a name could forge it


def target_class(t: Target) -> Literal["local", "lan", "internet"]:
    if t.kind == "drive":
        return "local"
    return "lan" if t.kind == "share" and _on_lan(t.host or "") else "internet"


def _on_lan(host: str) -> bool:
    name = host.strip("[]").removesuffix(".").lower()
    try:
        ip = ipaddress.ip_address(name)
    except ValueError:  # a name: mDNS, or a single label that only the local network resolves
        return name.endswith(".local") or "." not in name
    return ip.is_private or ip.is_link_local


def _plaintext(t: Target) -> bool:
    """A share whose data is readable on the way: only SMB with `seal` encrypts, NFS has no such option."""
    return t.kind == "share" and not (t.protocol == "smb" and "seal" in t.mount_options.split(","))


def where(t: Target) -> str:
    """Where the data goes, as the user agrees to it: another bucket or host, or losing `seal`, is another place."""
    if t.kind == "cloud":
        return "/".join(cloud.place(t))
    return (UNENCRYPTED if _plaintext(t) else "") + f"{t.protocol}://{t.host}/{t.share}"


def _check(level: str, code: str, **params) -> Check:
    return Check(level=level, message=Message(code=code, params=params))


def look(item: Item, t: Target) -> Leaving | None:
    """The warnings for this item on this target, strongest first; None when the data stays at home."""
    if target_class(t) != "internet":
        return None
    warnings = []
    if _plaintext(t):
        warnings.append(_check("error", "leaving_plaintext_nfs" if t.protocol == "nfs" else "leaving_plaintext",
                               host=t.host))
    if under(item.source, "/homeassistant"):
        # the text names a remedy that exists: rsync flags can exclude files on a share, nothing can on a cloud target
        warnings.append(_check("error", "leaving_homeassistant", cloud=int(t.kind == "cloud")))
    else:
        warnings.append(_check("ok", "leaving_backup" if under(item.source, "/backup") else "leaving_private"))
    here, ack = where(t), item.ack
    if not any(w.message.code in NEEDS_ACK for w in warnings):
        state = "note"
    # a yes for the unencrypted place also covers it encrypted, never the other way round
    elif ack and (ack.target_id, ack.source) == (t.id, item.source) and ack.where in (here, UNENCRYPTED + here):
        state = "acknowledged" if ack.at else "pending"
    else:
        state = "needed"
    return Leaving(where=here, warnings=warnings, state=state, at=ack.at if state == "acknowledged" else None)
