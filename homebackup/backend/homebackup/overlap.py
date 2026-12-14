"""Do two items write into the same place on the same target? (design §8)

Footprint = the destinations of an item's rsync steps, or its archive's folder (taken from its real plan, so a type
that writes somewhere else is judged by where it writes), relative to the mount. Only an *enabled* other item counts. A run of a deleting item
is blocked when its footprint is related to another's (equal, parent or child); everything else is a warning.
"""

import posixpath
from dataclasses import dataclass

from .models import Check, Item, Message, Target

CASE_SENSITIVE_FS = {"ext2", "ext3", "ext4", "btrfs", "xfs"}


@dataclass(frozen=True)
class Dest:
    parts: tuple[str, ...]
    deletes: bool


def case_sensitive(target: Target) -> bool:
    if target.kind == "share":
        return target.protocol == "nfs"
    return (target.filesystem or "") in CASE_SENSITIVE_FS


def _parts(rel: str, fold: bool) -> tuple[str, ...]:
    p = posixpath.normpath(rel).strip("/")
    p = "" if p == "." else p
    parts = tuple(x for x in p.split("/") if x)
    return tuple(x.casefold() for x in parts) if fold else parts


def footprint(store, item: Item, target: Target) -> list[Dest]:
    fold = not case_sensitive(target)
    plan = store.plan_for(item)
    dests: list[Dest] = []
    if plan.error is None:
        mp = f"{store.mount_root.as_posix()}/{target.id}"
        for s in plan.steps:
            if s.role == "archive":  # one file in the item's folder, written by the core, never deleting
                dests.append(Dest(_parts(item.target_path, fold), False))
            elif s.origin != "core" and s.argv[:1] == ["rsync"] and not s.skipped:
                rel = posixpath.normpath(s.argv[-1])[len(mp):]
                dests.append(Dest(_parts(rel, fold), any(a.startswith("--delete") for a in s.argv)))
    if not dests:  # no plan to read: assume the plain copy of the target path
        dests = [Dest(_parts(item.target_path, fold), item.delete and not item.compress)]
    return dests


def related(a: tuple[str, ...], b: tuple[str, ...]) -> bool:
    n = min(len(a), len(b))
    return a[:n] == b[:n]


def overlaps(store, item: Item) -> list[Check]:
    """Findings against the other enabled items on the same target. `overlap_delete` is the only one that blocks."""
    target = store.targets.get(item.target_id)
    if target is None:
        return []
    mine = footprint(store, item, target)
    out: list[Check] = []
    for other in store.items.values():
        if other.id == item.id or other.target_id != item.target_id or not other.enabled:
            continue
        theirs = footprint(store, other, target)
        hits = [(m, t) for m in mine for t in theirs if related(m.parts, t.parts)]
        if not hits:
            continue
        i_delete = next((t for m, t in hits if m.deletes), None)
        they_delete = next((m for m, t in hits if t.deletes), None)
        where = "/" + "/".join((i_delete or hits[0][1]).parts)
        params = {"item": other.name, "dest": where}
        if i_delete is not None:
            out.append(Check(level="error", message=Message(code="overlap_delete", params=params)))
        elif they_delete is not None:
            out.append(Check(level="warning", message=Message(code="overlap_deleted_by", params=params)))
        elif other.source == item.source and other.type == item.type and any(m.parts == t.parts for m, t in hits):
            out.append(Check(level="warning", message=Message(code="overlap_duplicate", params=params)))
        else:
            out.append(Check(level="warning", message=Message(code="overlap_shared", params=params)))
    return out
