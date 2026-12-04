"""Immich: copy UPLOAD_LOCATION with the database dumps (backups/) first and the media second.

Full mirrors the whole folder. Recent copies the dumps and profile pictures in full and, of the media, only
files whose modification time is inside the window (a `find` step captured into an rsync `--files-from` list).
The type never touches the filesystem itself: it reads the source through `ctx["list_dir"]` / `ctx["first_file"]`.
"""

import calendar
import posixpath
from datetime import date, datetime, timedelta

from homebackup.plans import PlanError

KNOWN = ("backups", "encoded-video", "library", "profile", "thumbs", "upload")
GENERATED = ("thumbs", "encoded-video")
DEFAULT_WINDOW, DEFAULT_UNIT = 2, "months"


def _settings(item: dict) -> tuple[str, int, str]:
    mode = item.get("immich_mode") or "recent"
    if mode not in ("recent", "full"):
        raise PlanError("immich_mode_invalid", mode=str(mode))
    window = DEFAULT_WINDOW if item.get("window") is None else item["window"]
    unit = item.get("window_unit") or DEFAULT_UNIT
    if mode == "recent":
        if item.get("delete"):
            raise PlanError("immich_delete_in_recent")
        if unit not in ("months", "days") or not isinstance(window, int) or not 1 <= window <= 3650:
            raise PlanError("immich_window_invalid")
    return mode, window, unit


def cutoff(now: datetime, window: int, unit: str) -> str:
    """Local midnight `window` days or calendar months (day clamped) before today, as `YYYY-MM-DD HH:MM:SS +ZZZZ`."""
    today = now.date()
    if unit == "days":
        start = today - timedelta(days=window)
    else:
        y, m = divmod(today.year * 12 + today.month - 1 - window, 12)
        start = date(y, m + 1, min(today.day, calendar.monthrange(y, m + 1)[1]))
    midnight = datetime(start.year, start.month, start.day, tzinfo=now.tzinfo)
    return midnight.strftime("%Y-%m-%d %H:%M:%S %z")


def _entries(ctx: dict, path: str) -> list[tuple[str, str]] | None:
    try:
        return list(ctx["list_dir"](path))
    except Exception:  # noqa: BLE001 - any failure to look means "not there"
        return None


def _has_dump(ctx: dict, src: str) -> bool:
    return any(kind == "file" and not name.startswith(".") for name, kind in _entries(ctx, f"{src}/backups") or [])


def steps(item: dict, ctx: dict) -> list[dict]:
    mode, window, unit = _settings(item)
    src = item["source"].rstrip("/")
    dst = f"{ctx['mount']}/{item['target_path'].strip('/')}"
    rsync = ["rsync", *ctx["rsync_flags"].split(), "--info=progress2", "--outbuf=L", "--stats", "--mkpath"]
    if ctx["dry_run"]:
        rsync.append("--dry-run")
    skip = [] if item.get("include_thumbs") else list(GENERATED)

    # --delete on the dumps only when the source really holds one: an empty folder never empties the target's dumps
    delete_dumps = mode == "full" and bool(item.get("delete")) and _has_dump(ctx, src)
    dumps = {"title": {"code": "step_immich_dumps"}, "why": {"code": "why_immich_dumps"},
             "argv": [*rsync, *(["--delete"] if delete_dumps else []), f"{src}/backups/", f"{dst}/backups/"]}
    if delete_dumps:
        dumps["guard"] = ["immich_no_dumps"]

    if mode == "full":
        delete = bool(item.get("delete"))
        media = {"title": {"code": "step_immich_media"}, "why": {"code": "why_immich_media"},
                 "argv": [*rsync, *(["--delete"] if delete else []), "--exclude=/backups/",
                          *[f"--exclude=/{d}/" for d in skip], f"{src}/", f"{dst}/"]}
        if delete:
            media["guard"] = []
        return [dumps, media]

    since = cutoff(ctx["now"], window, unit)
    prune = ["-path", f"{src}/backups", "-o", "-path", f"{src}/profile",
             *[a for d in skip for a in ("-o", "-path", f"{src}/{d}")]]
    return [
        dumps,
        {"title": {"code": "step_immich_profile"}, "why": {"code": "why_immich_profile"},
         "argv": [*rsync, "--ignore-missing-args", f"{src}/profile/", f"{dst}/profile/"]},
        {"title": {"code": "step_immich_list", "params": {"cutoff": since}}, "why": {"code": "why_immich_list"},
         "argv": ["find", src, "(", *prune, ")", "-prune", "-o", "-type", "f", "-newermt", since, "-print0"],
         "capture": {"name": "recent", "root": src}},
        {"title": {"code": "step_immich_recent"}, "why": {"code": "why_immich_recent"},
         "argv": [*rsync, "--relative", "--from0", "--files-from", "{file:recent}", f"{src}/", f"{dst}/"]},
    ]


def preflight(item: dict, ctx: dict) -> dict:
    """Read-only source gate, run before mounting and again before deleting steps. Fails closed."""
    src = item["source"].rstrip("/")
    top = _entries(ctx, src)
    if top is None:
        return {"errors": [{"code": "immich_source_unreadable", "params": {"source": src}}], "notes": []}
    names = {n for n, k in top if k == "dir"}
    if not names & set(KNOWN):
        return {"errors": [{"code": "immich_root_invalid", "params": {"source": src}}], "notes": []}
    errors, notes = [], []
    media = [d for d in ("upload", "library") if d in names]
    full_delete = (item.get("immich_mode") or "recent") == "full" and item.get("delete")
    if full_delete and not any(_safe_first_file(ctx, f"{src}/{d}") for d in media):
        errors.append({"code": "immich_media_unverified"})
    if not _has_dump(ctx, src):
        notes.append({"code": "immich_no_dumps"})
    if not media:
        notes.append({"code": "immich_no_media_folder"})
    return {"errors": errors, "notes": notes}


def _safe_first_file(ctx: dict, path: str) -> bool:
    try:
        return bool(ctx["first_file"](path))
    except Exception:  # noqa: BLE001 - fail closed
        return False


def folders(item: dict, ctx: dict) -> list[dict]:
    src = item["source"].rstrip("/")
    mode = item.get("immich_mode") or "recent"
    skip = () if item.get("include_thumbs") else GENERATED
    out = []
    for name, kind in sorted(_entries(ctx, src) or []):
        if kind != "dir":
            continue
        tag = ("full" if name in ("backups", "profile") else "skipped" if name in skip
               else "window" if mode == "recent" else "full")
        out.append({"path": posixpath.join(src, name) + "/", "tag": tag})
    return out
