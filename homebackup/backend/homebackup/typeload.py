"""Backup types: finding them, approving user code, and the one place that calls them (the choke point).

A built-in type is trusted. A user type is a folder with `type.json` + `plan.py`; its code is imported only when the
admin approved the fingerprint of exactly those bytes, and the module is built from the bytes that were hashed.
Every call into a type goes through `_guard`: off the caller's thread, time-limited, results shape-checked.
"""

import hashlib
import json
import logging
import os
import re
import threading
import types as pytypes
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from pydantic import ValidationError

from .models import BackupType, Message

log = logging.getLogger("homebackup.types")

BUILTIN_IDS = ("rsync", "immich")
ID_RE = re.compile(r"^[a-z][a-z0-9_-]{1,31}$")
CONTRACT = 1
MAX_JSON, MAX_CODE = 16 * 1024, 256 * 1024
TYPE_TIMEOUT = 10.0  # seconds per call into a user type (import included)
FILES = ("type.json", "plan.py")
TAGS = ("full", "window", "skipped")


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
    folder: Path | None = None


class _Timeout(Exception):
    pass


def _run_limited(fn: Callable, args: tuple, timeout: float):
    """Runs fn in a daemon thread. A thread cannot be killed: on a time-out the call is abandoned, not stopped."""
    box: dict = {}

    def target():
        try:
            box["r"] = fn(*args)
        except BaseException as e:  # noqa: BLE001 - SystemExit etc. from user code must not escape either
            box["e"] = e

    th = threading.Thread(target=target, daemon=True, name="hb-type-call")
    th.start()
    th.join(timeout)
    if th.is_alive():
        raise _Timeout
    if "e" in box:
        raise box["e"]
    return box.get("r")


def fingerprint(files: dict[str, bytes]) -> str:
    """sha256 over `len(name):name len(bytes):bytes` for type.json then plan.py, so bytes cannot move between files."""
    h = hashlib.sha256()
    for name in FILES:
        h.update(f"{len(name)}:{name}{len(files[name])}:".encode() + files[name])
    return h.hexdigest()


def read_files(folder: Path) -> dict[str, bytes]:
    """Reads both files once, regular files only (no symlinks), with the size limits. Raises Message-carrying errors."""
    out = {}
    for name, limit in zip(FILES, (MAX_JSON, MAX_CODE)):
        p = folder / name
        if p.is_symlink() or not p.is_file():
            raise PlanError("type_files_missing", file=name)
        with open(p, "rb") as f:
            data = f.read(limit + 1)
        if len(data) > limit:
            raise PlanError("type_too_large", file=name, limit=limit)
        out[name] = data
    return out


# --- results of a type call: normalised and checked --------------------------------------------------------------
def _msg(v, what: str) -> dict:
    """A message is a plain string (shown as written) or {code, params}; returned as the {code, params} dict form."""
    if isinstance(v, str):
        return {"code": "text", "params": {"text": v}}
    if isinstance(v, dict) and isinstance(v.get("code"), str):
        try:
            return Message(code=v["code"], params=v.get("params") or {}).model_dump()
        except ValidationError as e:
            raise TypeError(f"{what}: bad params") from e
    raise TypeError(f"{what} must be a string or {{code, params}}")


def _steps(res) -> list[dict]:
    if not isinstance(res, list):
        raise TypeError("steps() must return a list")
    out = []
    for n, s in enumerate(res, 1):
        if not isinstance(s, dict):
            raise TypeError(f"step {n} must be a dict")
        argv = s.get("argv", [])
        if not isinstance(argv, list) or not all(isinstance(a, (str, int, float)) for a in argv):
            raise TypeError(f"step {n}: argv must be a list of strings")
        step = {"title": _msg(s.get("title"), f"step {n} title"), "argv": [str(a) for a in argv]}
        if s.get("why") is not None:
            step["why"] = _msg(s["why"], f"step {n} why")
        if s.get("skipped"):
            step["skipped"] = True
        if (cap := s.get("capture")) is not None:
            if not (isinstance(cap, dict) and isinstance(cap.get("name"), str) and isinstance(cap.get("root"), str)):
                raise TypeError(f"step {n}: capture needs a name and a root")
            step["capture"] = {"name": cap["name"], "root": cap["root"]}
        if (g := s.get("guard")) is not None:
            if not (isinstance(g, list) and all(isinstance(x, str) for x in g)):
                raise TypeError(f"step {n}: guard must be a list of strings")
            step["guard"] = g
        out.append(step)
    return out


def _folders(res) -> list[dict]:
    if not isinstance(res, list):
        raise TypeError("folders() must return a list")
    out = []
    for f in res:
        if not (isinstance(f, dict) and isinstance(f.get("path"), str) and f.get("tag", "full") in TAGS):
            raise TypeError("folders() entries need a path and a tag (full, window or skipped)")
        out.append({"path": f["path"], "tag": f.get("tag", "full")})
    return out


def _preflight(res) -> dict:
    if not isinstance(res, dict):
        raise TypeError("preflight() must return {errors, notes}")
    out = {}
    for k in ("errors", "notes"):
        v = res.get(k) or []
        if not isinstance(v, list):
            raise TypeError(f"preflight {k} must be a list")
        out[k] = [_msg(m, f"preflight {k}") for m in v]
    return out


def _guard(type_id: str, fn: Callable, norm: Callable, user: bool) -> Callable[[dict, dict], object]:
    """The choke point: the one wrapper every call into a type goes through (wrapped once, at load time)."""

    hung = False  # a timed-out call keeps running in its thread; never start another until the types are reloaded

    def call(item: dict, ctx: dict):
        nonlocal hung
        if hung:
            raise PlanError("type_timeout", type=type_id, seconds=int(TYPE_TIMEOUT))
        try:
            raw = _run_limited(fn, (item, ctx), TYPE_TIMEOUT) if user else fn(item, ctx)
        except _Timeout:
            hung = True
            raise PlanError("type_timeout", type=type_id, seconds=int(TYPE_TIMEOUT)) from None
        except PlanError as e:
            if not user:
                raise  # a built-in raises coded errors on purpose
            raise PlanError("type_failed", type=type_id, error=f"{e.code}") from None
        except BaseException as e:  # noqa: BLE001
            raise PlanError("type_failed", type=type_id, error=f"{type(e).__name__}: {e}"[:300]) from None
        try:
            if user:
                json.dumps(raw)  # rule J: what crosses the boundary is plain data
            return norm(raw)
        except (TypeError, ValueError) as e:
            raise PlanError("type_failed", type=type_id, error=str(e)[:300]) from None

    return call


# --- loading --------------------------------------------------------------------------------------------------------
def _fail(meta: dict, builtin: bool, folder: Path, err: PlanError, fp: str | None = None, state: str = "error",
          approved: bool | None = None) -> LoadedType:
    return LoadedType(BackupType(id=meta["id"], name=meta["name"], version=str(meta.get("version", "1")),
                                 description=meta.get("description", ""), builtin=builtin, state=state,
                                 error=Message(code=err.code, params=err.params), fingerprint=fp,
                                 approved=None if builtin else approved),
                      None, folder=folder)


def _meta(raw: bytes, folder: Path) -> dict:
    """type.json as a validated dict; raises PlanError with the first problem (6.3 order)."""
    try:
        meta = json.loads(raw.decode("utf-8"))
        if not isinstance(meta, dict):
            raise TypeError("must be an object")
    except (TypeError, ValueError) as e:
        line = getattr(e, "lineno", 1)
        raise PlanError("type_json_invalid", detail=str(e)[:200], line=line) from None
    tid = meta.get("id")
    if not isinstance(tid, str) or not ID_RE.match(tid):
        raise PlanError("type_id_invalid", id=str(tid)[:40])
    if tid != folder.name:
        raise PlanError("type_id_mismatch", id=tid, folder=folder.name)
    if tid in (*BUILTIN_IDS, "core"):  # "core" marks HomeBackup's own steps, which skip the type allow-list
        raise PlanError("type_id_reserved", id=tid)
    name = meta.get("name")
    if not isinstance(name, str) or not 1 <= len(name) <= 40:
        raise PlanError("type_name_invalid")
    if not isinstance(meta.get("description", ""), str) or len(meta.get("description", "")) > 200:
        raise PlanError("type_description_invalid")
    contract = meta.get("contract", CONTRACT)
    if contract != CONTRACT or isinstance(contract, bool):
        raise PlanError("type_contract_unsupported", contract=str(contract)[:20])
    return meta


def _display(meta_raw: bytes | None, folder: Path) -> dict:
    """Whatever name/description type.json gives, for listing a type that failed (never trusted for behaviour)."""
    out = {"id": folder.name, "name": folder.name}
    try:
        m = json.loads(meta_raw.decode("utf-8")) if meta_raw else {}
        if isinstance(m, dict):
            if isinstance(m.get("name"), str) and 1 <= len(m["name"]) <= 40:
                out["name"] = m["name"]
            if isinstance(m.get("description"), str):
                out["description"] = m["description"][:200]
            if isinstance(m.get("version"), (str, int)) and not isinstance(m["version"], bool):
                out["version"] = str(m["version"])[:20]
    except (ValueError, UnicodeDecodeError):
        pass
    return out


def _import(code: bytes, tid: str, filename: str, user: bool) -> pytypes.ModuleType:
    """Builds the module from the given bytes (never re-read from disk), without registering it or writing bytecode."""
    mod = pytypes.ModuleType(f"hb_type_{tid}")
    mod.__file__ = filename

    def run():
        exec(compile(code, filename, "exec", dont_inherit=True), mod.__dict__)  # noqa: S102

    if user:
        _run_limited(run, (), TYPE_TIMEOUT)
    else:
        run()
    return mod


def _load_one(folder: Path, builtin: bool, approved: dict[str, str]) -> LoadedType:
    try:
        files = read_files(folder)
    except PlanError as e:
        meta = _display(None, folder)
        return _fail(meta, builtin, folder, e)
    fp = fingerprint(files)
    try:
        meta = _meta(files["type.json"], folder) if not builtin else _builtin_meta(files["type.json"], folder)
    except PlanError as e:
        return _fail(_display(files["type.json"], folder), builtin, folder, e, fp)
    user = not builtin
    if user and approved.get(meta["id"]) != fp:
        return _fail(meta, builtin, folder, PlanError("type_not_approved", type=meta["id"]), fp, "needs_approval", False)
    try:
        mod = _import(files["plan.py"], meta["id"], str(folder / "plan.py"), user)
    except _Timeout:
        return _fail(meta, builtin, folder, PlanError("type_timeout", type=meta["id"], seconds=int(TYPE_TIMEOUT)), fp,
                     approved=True)
    except BaseException as e:  # noqa: BLE001 - a user type must never take the add-on down
        tb = e.__traceback__
        line = 0
        while tb:
            if tb.tb_frame.f_code.co_filename.endswith("plan.py"):
                line = tb.tb_lineno
            tb = tb.tb_next
        line = getattr(e, "lineno", None) or line
        return _fail(meta, builtin, folder, PlanError("type_import_failed", error=type(e).__name__,
                                                      detail=str(e)[:300], line=line or 0), fp, approved=True)
    steps = getattr(mod, "steps", None)
    if not callable(steps) or not _arity_ok(steps):
        return _fail(meta, builtin, folder, PlanError("type_steps_missing"), fp, approved=True)
    opt = {}
    for name, norm in (("folders", _folders), ("preflight", _preflight)):
        fn = getattr(mod, name, None)
        opt[name] = _guard(meta["id"], fn, norm, user) if callable(fn) else None
    return LoadedType(BackupType(id=meta["id"], name=meta["name"], version=str(meta.get("version", "1")),
                                 description=meta.get("description", ""), builtin=builtin,
                                 fingerprint=fp if user else None, approved=True if user else None),
                      _guard(meta["id"], steps, _steps, user), opt["folders"], opt["preflight"], folder)


def _arity_ok(fn: Callable) -> bool:
    import inspect
    try:
        sig = inspect.signature(fn)
        sig.bind(None, None)
        return True
    except (TypeError, ValueError):
        return False


def _builtin_meta(raw: bytes, folder: Path) -> dict:
    meta = json.loads(raw.decode("utf-8"))
    meta["id"] = meta.get("id", folder.name)
    meta["name"] = meta.get("name", meta["id"])
    return meta


def load_types(dirs: list[tuple[Path, bool]], approved: dict[str, str] | None = None) -> dict[str, LoadedType]:
    """Built-ins first; a user folder can never replace or shadow a loaded type. A broken or unapproved type is listed
    with its reason and no code. `approved` maps type id -> fingerprint the admin approved."""
    approved = approved or {}
    out: dict[str, LoadedType] = {}
    for root, builtin in dirs:
        try:
            folders = sorted(p for p in root.iterdir() if p.is_dir() and not p.name.startswith((".", "_")))
        except OSError:
            continue
        for folder in folders:
            lt = _load_one(folder, builtin, approved)
            key = lt.meta.id
            if key in out:  # never replace a loaded type: list the loser under a distinct id
                key = lt.meta.id = f"user/{folder.name}"
                if key in out:
                    continue
            out[key] = lt
            level = logging.INFO if lt.meta.state == "ok" else logging.WARNING
            log.log(level, "type %s: %s", key, lt.meta.state if lt.meta.error is None else lt.meta.error.code)
    return out


class Approvals:
    """Approved fingerprints per user type id, in a file under /data (never in the config folder)."""

    def __init__(self, path: Path):
        self.path = path

    def load(self) -> dict[str, str]:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        return {k: v for k, v in data.items() if isinstance(k, str) and isinstance(v, str)} if isinstance(data, dict) else {}

    def _write(self, data: dict[str, str]):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, indent=1), encoding="utf-8")
        os.replace(tmp, self.path)

    def approve(self, type_id: str, fp: str):
        self._write({**self.load(), type_id: fp})

    def revoke(self, type_id: str):
        data = self.load()
        data.pop(type_id, None)
        self._write(data)
