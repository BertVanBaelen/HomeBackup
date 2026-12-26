"""Turns an item into a plan: Core steps (find, mount, free space ... unmount) around the type's own steps."""

import posixpath
import re
import secrets
from datetime import datetime
from pathlib import Path

from .cloud import TEXT, copy_argv, place, prefix, remote_path
from .models import Capture, Item, Message, Plan, Step, Target
from .policy import TYPE_PROGRAMS, find_error, rclone_error, rsync_error, source_ok, tar_error, under
from .system import ALLOWED
from .typeload import LoadedType, PlanError, load_types

__all__ = ["BUILTIN_TYPES", "FILE_PLACEHOLDER", "LoadedType", "PlanError", "build_plan", "compress_error",
           "item_error", "load_types", "mountpoint", "type_ctx"]

BUILTIN_TYPES = Path(__file__).parent / "types"
FILE_PLACEHOLDER = re.compile(r"^\{file:(\w+)\}$")
ARCHIVE_ID = re.compile(r"[A-Za-z0-9_-]{1,64}")  # an item id becomes part of a file name on the target


def compress_error(item: Item, target: Target) -> Message | None:
    """Why this item cannot be stored as one archive, or None. An unsaved item has no id yet: that rule waits."""
    if not item.compress:
        return None
    if item.type != "rsync":
        return Message(code="compress_type", params={"type": item.type})
    if item.delete:
        return Message(code="compress_delete")
    if item.id and not ARCHIVE_ID.fullmatch(item.id):
        return Message(code="compress_item_id", params={"id": item.id})
    if target.kind == "drive" and target.filesystem == "vfat":  # no file over 4 GiB
        return Message(code="compress_vfat", params={"filesystem": "vfat", "target": target.name})
    return None


def item_error(item: Item, target: Target) -> Message | None:
    """Why this item cannot go to this target, or None."""
    if target.kind != "cloud":
        return compress_error(item, target)
    if item.type != "rsync":
        return Message(code="cloud_type", params={"type": item.type})
    if item.delete:
        return Message(code="cloud_delete")
    if item.compress:
        return Message(code="cloud_compress")
    if not re.fullmatch(TEXT, prefix(item)):  # empty would be the whole bucket or base folder
        return Message(code="cloud_path")
    return None


def mountpoint(root: Path, target: Target) -> str:
    return f"{root.as_posix()}/{target.id}"


def _core_before(target: Target, mp: str, cred: str, read_only: bool = False) -> list[dict]:
    """`read_only` is for a restore, which never writes to the target."""
    def options(writable: str, locked: str) -> str:
        own = [target.mount_options] if target.mount_options else []
        # mount lets the last of two conflicting options win: ours follow the user's, so a "rw" there cannot undo "ro"
        return ",".join([*own, locked] if read_only else [writable, *own])

    if target.kind == "drive":
        fs = ["-t", target.filesystem] if target.filesystem and target.filesystem != "auto" else []
        return [
            {"title": {"code": "step_find"}, "why": {"code": "why_find"},
             "argv": ["blkid", "-U" if target.find_by == "uuid" else "-L", target.ident or ""]},
            # {device} is filled in at run time from the find step's answer
            {"title": {"code": "step_mount"}, "why": {"code": "why_mount_ro" if read_only else "why_mount"},
             "argv": ["mount", *fs, "-o", options("rw,noatime", "ro,noatime,nosymfollow,nodev,nosuid,noexec"),
                      "{device}", mp]},
        ]
    # no nosymfollow on a share: the cifs and nfs mount helpers may refuse it
    opts = options("rw", "ro,nodev,nosuid,noexec")
    if target.protocol == "smb":
        src, opts = f"//{target.host}/{target.share}", f"credentials={cred},{opts}"
    else:
        src = f"{target.host}:{target.share}"
    return [{"title": {"code": "step_mount"}, "why": {"code": "why_mount_ro" if read_only else "why_mount_share"},
             "argv": ["mount", "-t", "cifs" if target.protocol == "smb" else "nfs", "-o", opts, src, mp]}]


def _archive_steps(item: Item, mp: str, dry_run: bool) -> list[dict]:
    """sweep, archive (tar write), verify (tar read-back), replace; the runner takes the partial's name from verify."""
    partial = f"{item.id}.tar.zst.partial-{secrets.token_hex(4)}"
    write = ["tar", "--force-local", "-c", "--zstd", "--totals", "-f", "-", "-C", posixpath.normpath(item.source), "."]
    read = ["tar", "--force-local", "--zstd", "-t", "-f", f"{mp}/{item.target_path.strip('/')}/{partial}"]
    return [{"title": {"code": f"step_{role}"}, "why": {"code": f"why_{role}"}, "argv": argv, "role": role,
             "skipped": dry_run}
            for role, argv in (("sweep", []), ("archive", write), ("verify", read), ("replace", []))]


def _no_listing(path: str):
    raise OSError(f"no source access: {path}")


def type_ctx(target: Target, mp: str, dry_run: bool, extra: dict | None = None) -> dict:
    """What a type gets: `mount`, `rsync_flags`, `dry_run`, `now` (tz-aware) and the read-only, source-mapped
    `list_dir(path)` / `first_file(path)` (the store supplies the real ones)."""
    return {"mount": mp, "rsync_flags": target.rsync_flags, "dry_run": dry_run, "now": datetime.now().astimezone(),
            "list_dir": _no_listing, "first_file": lambda path: False, **(extra or {})}


def _mounted_steps(item: Item, target: Target, t: LoadedType, mp: str, cred: str, dry_run: bool,
                   extra_ctx: dict | None) -> tuple[list[dict], list[str], list[str | None]]:
    """A drive or a share: mount, free space, the copy, unmount -> (steps, origins, roles)."""
    raw = _core_before(target, mp, cred)
    if item.compress and target.kind == "drive" and target.filesystem in ("auto", "", None):
        # so the runner can refuse vfat (no file over 4 GiB) once the mounted drive says what it is
        raw.append({"title": {"code": "step_fstype"}, "why": {"code": "why_fstype"}, "role": "fstype",
                    "argv": ["blkid", "-s", "TYPE", "-o", "value", "{device}"]})
    raw.append({"title": {"code": "step_df"}, "why": {"code": "why_df"}, "argv": ["df", "--output=avail", "-B1", mp]})
    if item.compress:  # the core writes the archive: the type's own copy step is not emitted
        raw += _archive_steps(item, mp, dry_run)
    origin = ["core"] * len(raw)
    roles = [s.get("role") or ("mount" if s["argv"][0] == "mount" else None) for s in raw]
    own = [] if item.compress else t.steps(item.model_dump(exclude={"ack"}), type_ctx(target, mp, dry_run, extra_ctx))
    raw += own
    origin += [item.type] * len(own)
    roles += [None] * len(own)  # a type never chooses a role: the runner treats "umount" specially
    raw.append({"title": {"code": "step_umount"}, "why": {"code": "why_umount"}, "argv": ["umount", mp]})
    return raw, [*origin, "core"], [*roles, "umount"]


def build_plan(item: Item, target: Target, types: dict[str, LoadedType], mount_root: Path, cred: str,
               dry_run: bool = False, extra_ctx: dict | None = None) -> Plan:
    mp = mountpoint(mount_root, target)
    refuse = lambda e: Plan(steps=[], programs=list(ALLOWED), error=e)
    if not source_ok(item.source):  # the config file is trusted input, but it may not name /data or /config
        return refuse(Message(code="source_outside_roots", params={"source": item.source}))
    t = types.get(item.type)
    if t is None:
        return refuse(Message(code="type_not_installed", params={"type": item.type}))
    if t.steps is None:
        m = t.meta
        if m.state == "needs_approval":
            return refuse(Message(code="type_not_approved", params={"type": item.type}))
        reason = {"reason": m.error.code, **m.error.params} if m.error else {}
        return refuse(Message(code="type_broken", params={"type": item.type, **reason}))
    if e := item_error(item, target):
        return refuse(e)
    if target.kind == "cloud":  # nothing to mount, and the type has no say: one copy, the core's own
        raw = [{"title": {"code": "step_cloud_copy"}, "argv": copy_argv(target, item, dry_run),
                "why": {"code": "why_cloud_copy", "params": {"place": "/".join(place(target))}}}]
        origin, roles = ["core"], [None]
    else:
        try:
            raw, origin, roles = _mounted_steps(item, target, t, mp, cred, dry_run, extra_ctx)
        except PlanError as e:  # the choke point turns everything a type does wrong into one of these
            return refuse(Message(code=e.code, params=e.params))

    steps = []
    captured: set[str] = set()
    used: set[str] = set()
    for n, (s, o, role) in enumerate(zip(raw, origin, roles, strict=True), 1):
        title = s["title"] if isinstance(s["title"], dict) else {"code": "text", "params": {"text": s["title"]}}
        why = s.get("why")
        why = why if isinstance(why, dict) or why is None else {"code": "text", "params": {"text": why}}
        argv = [str(a) for a in s.get("argv", [])]
        if argv and argv[0] not in ALLOWED:
            return refuse(Message(code="program_not_allowed", params={"program": argv[0]}))
        if argv and o != "core" and argv[0] not in TYPE_PROGRAMS:  # mount, umount, blkid, df are core's job
            return refuse(Message(code="program_not_allowed_for_type", params={"program": argv[0]}))
        if argv and argv[0] == "rsync" and not posixpath.normpath(argv[-1]).startswith(mp + "/"):
            # the only place rsync may write to is the mounted target
            return refuse(Message(code="destination_outside_target"))
        if argv and argv[0] == "rsync" and (e := rsync_error(argv, item.source, mp, target.rsync_flags, target.name)):
            return refuse(e)
        if argv and argv[0] == "find" and (e := find_error(argv, item.source)):
            return refuse(e)
        if argv and argv[0] == "tar" and (e := tar_error(argv, posixpath.normpath(item.source), mp)):
            return refuse(e)
        if argv and argv[0] == "rclone" and (e := rclone_error(argv, remote_path(target, prefix(item)),
                                                               posixpath.normpath(item.source))):
            return refuse(e)
        for i, a in enumerate(argv):
            if m := FILE_PLACEHOLDER.match(a):
                # a captured list may only feed `rsync --files-from`, once, after the step that captured it
                if argv[0] != "rsync" or argv[i - 1] != "--files-from" or m[1] not in captured or m[1] in used:
                    return refuse(Message(code="capture_misuse", params={"name": m[1]}))
                used.add(m[1])
        cap = s.get("capture")
        if cap:
            name = cap.get("name", "")
            if (argv[:1] != ["find"] or name in captured or not under(cap.get("root", ""), item.source)
                    or posixpath.normpath(cap["root"]) != posixpath.normpath(item.source)):
                return refuse(Message(code="capture_misuse", params={"name": name}))
            captured.add(name)
        steps.append(Step(n=n, origin=o, role=role, title=Message(**title), why=Message(**why) if why else None,
                          # sweep and replace have no argv: the runner does them itself
                          argv=argv, skipped=bool(s.get("skipped")) or (not argv and role not in ("sweep", "replace")),
                          capture=Capture(**cap) if cap else None, guard=s.get("guard")))
    return Plan(steps=steps, programs=list(ALLOWED))
