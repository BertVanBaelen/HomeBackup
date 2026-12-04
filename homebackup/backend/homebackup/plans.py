"""Turns an item into a plan: Core steps (find, mount, free space ... unmount) around the type's own steps."""

import importlib.util
import json
import posixpath
import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from .models import BackupType, Capture, Item, Message, Plan, Step, Target
from .system import ALLOWED

BUILTIN_TYPES = Path(__file__).parent / "types"
FIND_FORBIDDEN = {"-exec", "-execdir", "-ok", "-okdir", "-delete", "-fprint", "-fprint0", "-fprintf", "-fls"}
FILE_PLACEHOLDER = re.compile(r"^\{file:(\w+)\}$")


class PlanError(Exception):
    """Raised by a type when the item's settings cannot make a plan; `code` is a translated message code."""

    def __init__(self, code: str, **params):
        super().__init__(code)
        self.code, self.params = code, params


@dataclass
class LoadedType:
    meta: BackupType
    steps: Callable[[dict, dict], list[dict]] | None
    folders: Callable[[dict, dict], list[dict]] | None = None  # [{path, tag}] for the editor's check
    preflight: Callable[[dict, dict], dict] | None = None  # {"errors": [...], "notes": [...]}, read-only


def load_types(dirs: list[tuple[Path, bool]]) -> dict[str, LoadedType]:
    """Each type is a folder with type.json and plan.py. A broken type is listed with its error, not loaded."""
    out: dict[str, LoadedType] = {}
    for root, builtin in dirs:
        for folder in sorted(p for p in root.glob("*") if (p / "type.json").exists()):
            try:
                meta = json.loads((folder / "type.json").read_text(encoding="utf-8"))
                spec = importlib.util.spec_from_file_location(f"hb_type_{folder.name}", folder / "plan.py")
                mod = importlib.util.module_from_spec(spec)
                spec.loader.exec_module(mod)
                out[meta["id"]] = LoadedType(BackupType(id=meta["id"], name=meta.get("name", meta["id"]),
                                                        version=str(meta.get("version", "1")), builtin=builtin),
                                             mod.steps, getattr(mod, "folders", None), getattr(mod, "preflight", None))
            except Exception as e:  # noqa: BLE001 - a user type must never take the add-on down
                out[folder.name] = LoadedType(BackupType(id=folder.name, name=folder.name, builtin=builtin,
                                                         error=f"{type(e).__name__}: {e}"), None)
    return out


def mountpoint(root: Path, target: Target) -> str:
    return f"{root.as_posix()}/{target.id}"


def _core_before(target: Target, mp: str, cred: str) -> list[dict]:
    extra = f",{target.mount_options}" if target.mount_options else ""
    if target.kind == "drive":
        fs = ["-t", target.filesystem] if target.filesystem and target.filesystem != "auto" else []
        return [
            {"title": {"code": "step_find"}, "why": {"code": "why_find"},
             "argv": ["blkid", "-U" if target.find_by == "uuid" else "-L", target.ident or ""]},
            # {device} is filled in at run time from the find step's answer
            {"title": {"code": "step_mount"}, "why": {"code": "why_mount"},
             "argv": ["mount", *fs, "-o", f"rw,noatime{extra}", "{device}", mp]},
        ]
    if target.protocol == "smb":
        src, opts = f"//{target.host}/{target.share}", f"credentials={cred},rw{extra}"
    else:
        src, opts = f"{target.host}:{target.share}", f"rw{extra}"
    return [{"title": {"code": "step_mount"}, "why": {"code": "why_mount_share"},
             "argv": ["mount", "-t", "cifs" if target.protocol == "smb" else "nfs", "-o", opts, src, mp]}]


def _no_listing(path: str):
    raise OSError(f"no source access: {path}")


def type_ctx(target: Target, mp: str, dry_run: bool, extra: dict | None = None) -> dict:
    """What a type gets: `mount`, `rsync_flags`, `dry_run`, `now` (tz-aware) and the read-only, source-mapped
    `list_dir(path)` / `first_file(path)` (the store supplies the real ones)."""
    return {"mount": mp, "rsync_flags": target.rsync_flags, "dry_run": dry_run, "now": datetime.now().astimezone(),
            "list_dir": _no_listing, "first_file": lambda path: False, **(extra or {})}


def _under(path: str, root: str) -> bool:
    p, r = posixpath.normpath(path), posixpath.normpath(root)
    return p == r or p.startswith(r.rstrip("/") + "/")


def _find_error(argv: list[str], source: str) -> Message | None:
    """`find` may only look below the item's source and may never run, delete or write anything."""
    args = argv[1:]
    starts = []
    for a in args:
        if a.startswith("-") or a in ("(", ")", "!", ","):
            break
        starts.append(a)
    if not starts or not all(_under(p, source) for p in starts):
        return Message(code="find_outside_source")
    bad = sorted((FIND_FORBIDDEN | {"-files0-from"}) & set(args))
    return Message(code="find_not_allowed", params={"option": bad[0]}) if bad else None


def build_plan(item: Item, target: Target, types: dict[str, LoadedType], mount_root: Path, cred: str,
               dry_run: bool = False, extra_ctx: dict | None = None) -> Plan:
    mp = mountpoint(mount_root, target)
    t = types.get(item.type)
    if t is None or t.steps is None:
        return Plan(steps=[], programs=list(ALLOWED), error=Message(code="type_not_installed", params={"type": item.type}))
    raw = [*_core_before(target, mp, cred),
           {"title": {"code": "step_df"}, "why": {"code": "why_df"}, "argv": ["df", "--output=avail", "-B1", mp]}]
    origin = ["core"] * len(raw)
    try:
        own = t.steps(item.model_dump(), type_ctx(target, mp, dry_run, extra_ctx))
    except PlanError as e:
        return Plan(steps=[], programs=list(ALLOWED), error=Message(code=e.code, params=e.params))
    except Exception as e:  # noqa: BLE001 - same: a failing user type becomes a plan error
        return Plan(steps=[], programs=list(ALLOWED),
                    error=Message(code="type_failed", params={"type": item.type, "error": str(e)}))
    raw += own
    origin += [item.type] * len(own)
    raw.append({"title": {"code": "step_umount"}, "why": {"code": "why_umount"}, "argv": ["umount", mp]})
    origin.append("core")

    steps = []
    captured: set[str] = set()
    used: set[str] = set()
    for n, (s, o) in enumerate(zip(raw, origin), 1):
        title = s["title"] if isinstance(s["title"], dict) else {"code": "text", "params": {"text": s["title"]}}
        why = s.get("why")
        why = why if isinstance(why, dict) or why is None else {"code": "text", "params": {"text": why}}
        argv = [str(a) for a in s.get("argv", [])]
        if argv and argv[0] not in ALLOWED:
            return Plan(steps=[], programs=list(ALLOWED), error=Message(code="program_not_allowed", params={"program": argv[0]}))
        if argv and argv[0] == "rsync" and not posixpath.normpath(argv[-1]).startswith(mp + "/"):
            # the only place rsync may write to is the mounted target
            return Plan(steps=[], programs=list(ALLOWED), error=Message(code="destination_outside_target"))
        if argv and argv[0] == "find" and (e := _find_error(argv, item.source)):
            return Plan(steps=[], programs=list(ALLOWED), error=e)
        for i, a in enumerate(argv):
            if m := FILE_PLACEHOLDER.match(a):
                # a captured list may only feed `rsync --files-from`, once, after the step that captured it
                if argv[0] != "rsync" or argv[i - 1] != "--files-from" or m[1] not in captured or m[1] in used:
                    return Plan(steps=[], programs=list(ALLOWED), error=Message(code="capture_misuse", params={"name": m[1]}))
                used.add(m[1])
        cap = s.get("capture")
        if cap:
            name = cap.get("name", "")
            if (argv[:1] != ["find"] or name in captured or not _under(cap.get("root", ""), item.source)
                    or posixpath.normpath(cap["root"]) != posixpath.normpath(item.source)):
                return Plan(steps=[], programs=list(ALLOWED), error=Message(code="capture_misuse", params={"name": name}))
            captured.add(name)
        steps.append(Step(n=n, origin=o, title=Message(**title), why=Message(**why) if why else None,
                          argv=argv, skipped=bool(s.get("skipped")) or not argv,
                          capture=Capture(**cap) if cap else None, guard=s.get("guard")))
    return Plan(steps=steps, programs=list(ALLOWED))
