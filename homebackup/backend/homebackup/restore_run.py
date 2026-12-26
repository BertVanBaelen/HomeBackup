"""Runs a restore, or its dry run, as one job of the queue: a read-only mount, then item by item, always unmounting.
A cloud target is not mounted: rclone fetches each item into a staging folder first."""

import asyncio
import os
import posixpath
import shutil
import stat
from dataclasses import dataclass
from pathlib import Path

from . import archive, cloud
from .archive import ArchiveError
from .models import Item, Message, Plan, Progress, RestoreItem, RunDetail, StepResult, Target
from .plans import mountpoint
from .restore import (
    clash,
    destination,
    paths,
    read_compare,
    read_fetch,
    read_list,
    restorable,
    restore_plan,
    space_error,
    spaces,
)
from .runner import WARNING_EXITS, Runner
from .store import BadPath, Refused
from .system import parse_stats, rclone_stats

NEW_ROLES = ("compare", "list", "extract", "copy", "fetch")
STALE = Message(code="restore_stale")


@dataclass(frozen=True)
class Job:
    item: Item
    row: RestoreItem
    root: str  # the real source root
    rel: str  # the item's folder below it
    seen: RestoreItem | None  # what the dry run found; None only in a dry run


def _ready(s, run: RunDetail) -> tuple[Plan | None, dict[str, Job]]:
    """Looks at every item again, for the job may have waited long: an item that may not go on gets its failure here."""
    target, items, dry_run = s.targets.get(run.item_id), s.items, run.trigger == "dry_run"
    dry = s.history.get(run.dry_run_id) if run.dry_run_id else None
    messages = {r.item_id: r.message for r in restorable(s, target)} if target else {}
    around = lambda steps: [st.argv for st in steps if st.item_id is None]  # find, mount, unmount
    # where the fetch goes; for another kind of target `around` says it
    now = "/".join(cloud.place(target)) if target and target.kind == "cloud" else None
    then = {st.item_id: st.why.params["place"] for st in dry.steps if st.argv[:1] == ["rclone"]} if dry else {}
    jobs = {}
    for row in run.restore:
        row.message = messages.get(row.item_id, STALE)
        if dry and then.get(row.item_id) != now:
            row.message = STALE  # before "changed since its last backup", which a new dry run will tell
        if row.message is None:
            item = items[row.item_id]
            try:
                plan = restore_plan(s, target, [item], run.id, dry_run)
                root, rel = destination(s, item)
                row.message = plan.error
            except BadPath:
                row.message = Message(code="source_resolves_outside_roots", params={"source": item.source})
        seen = next((r for r in dry.restore if r.item_id == row.item_id), None) if dry else None
        if row.message is None and not dry_run and (
                seen is None or seen.status not in ("success", "warning") or around(plan.steps) != around(dry.steps)
                or s.history.for_item(item.id, 1, real=True)[0].started > dry.started):
            row.message = STALE
        if row.message:
            row.status = "failure"
        else:
            jobs[item.id] = Job(item, row, root.as_posix(), rel, seen)
    return restore_plan(s, target, [j.item for j in jobs.values()], run.id, dry_run) if jobs else None, jobs


def _check_source(mp: str, item: Item):
    """The item's folder on the target, and its archive, are there and are not links."""
    folder = posixpath.normpath(f"/{item.target_path}").strip("/")  # hand-editable: "/", "./docs", "a//b"
    try:
        fd = archive.open_folder(mp, folder, create=False)
    except FileNotFoundError as e:
        raise Refused(Message(code="restore_folder_missing", params={"path": item.target_path})) from e
    except OSError as e:
        raise Refused(Message(code="restore_unreadable")) from e
    try:
        name = f"{item.id}.tar.zst"
        if item.compress and not stat.S_ISREG(os.lstat(name, dir_fd=fd).st_mode):  # never opened: a FIFO would hang
            raise Refused(Message(code="restore_archive_unsafe"))
    except FileNotFoundError as e:
        raise Refused(Message(code="restore_archive_missing", params={"name": name})) from e
    except OSError as e:
        raise Refused(Message(code="restore_unreadable")) from e
    finally:
        os.close(fd)


def _make_folder(root: str, rel: str):
    """Creates what is missing of `rel` below `root`, and refuses a link anywhere in it."""
    try:
        os.close(archive.open_folder(root, rel, create=True))
    except (ArchiveError, OSError) as e:
        why = e if isinstance(e, OSError) else e.__cause__
        raise Refused(Message(code="restore_write_failed", params={
            "path": posixpath.join(root, rel), "reason": archive.reason(why)})) from e


def _tidy_undo(folder: Path) -> int | None:
    """Removes the empty folders and returns the bytes that are kept; None = nothing was kept."""
    size = 0
    for here, dirs, files in os.walk(folder, topdown=False):
        for path in (os.path.join(here, name) for name in dirs + files):
            st = os.lstat(path)
            if not stat.S_ISDIR(st.st_mode):
                size += st.st_size
            elif not os.listdir(path):
                os.rmdir(path)
    if os.listdir(folder):
        return size
    folder.rmdir()
    if not os.listdir(folder.parent):
        folder.parent.rmdir()
    return None


def _check_fetch(target: Target, item: Item, lines: list[str], code: int, clashing: str | None):
    """Raises unless rclone read the item's folder in full and it can be put in place. `clashing`: see restore.clash."""
    found = rclone_stats(lines)
    if code == 0 and not found:
        raise Refused(Message(code="restore_unreadable"))
    # exit 0 with nothing listed: over S3 a missing folder, and everywhere a file with the name of the folder
    if code == 3 or (code == 0 and not found["listed"]):
        raise Refused(Message(code="restore_folder_missing", params={"path": item.target_path}))
    if clashing:
        raise Refused(Message(code="restore_file_and_folder", params={"path": clashing}))
    if code != 0:
        problem = cloud.problem(target, lines, code)
        # "source missing" is about rclone's local side, which is the staging folder here
        if problem.code in ("rclone_failed", "cloud_source_missing"):
            problem = Message(code="restore_fetch_failed", params={"exit_code": code})
        raise Refused(problem)


async def _item(runner: Runner, run: RunDetail, job: Job, steps: list[tuple[str, StepResult]], target: Target,
                log) -> Message | None:
    """One item's steps, up to the first thing that is not right (it raises). Returns the item's warning."""
    s, item, row, off = runner.s, job.item, job.row, runner._off_loop
    undo, staging = paths(s, run.id, item)
    dest = posixpath.normpath(posixpath.join(job.root, job.rel))
    warning = None
    mp, clouded = mountpoint(s.mount_root, target), target.kind == "cloud"
    objects: list[tuple[str, int]] = []  # what a dry run of the fetch would copy, again for each time rclone tried

    async def room(staged: bool, need: int, old_bytes: int, create: int):
        row.space = await off(spaces, s, dest, undo.as_posix(), staging.as_posix() if staged else None,
                              need, old_bytes, create)
        if error := space_error(row.space):
            raise Refused(error)

    for role, st in steps:
        # the other steps of an archive item read staging, and so does all of a cloud item but the fetch
        if not clouded and (role in ("list", "extract") or not item.compress):
            # shortcut: a share that swaps the folder for a link between this look and the program's own is not caught
            # (nosymfollow covers drives only), upgrade when rsync and tar can be given an open folder
            await off(_check_source, mp, item)
        raw, argv = None, cloud.with_config(st.argv, staging.parent)
        look = role == "fetch" and "--dry-run" in st.argv
        if role == "extract":
            # a full /data would hurt Home Assistant itself
            # shortcut: trusts the size the dry run read; a share that swaps in a larger archive since then fills staging
            # until tar fails and staging is removed, upgrade by listing the archive again right before the extract
            rows = await off(spaces, s, dest, undo.as_posix(), staging.as_posix(), job.seen.bytes, 0, job.seen.files)
            if error := space_error([r for r in rows if r.folder == "staging"]):
                raise Refused(error)
            staging.mkdir(mode=0o700)
        elif role == "fetch":
            if not look:  # the look right before it measured the room
                staging.mkdir(mode=0o700)
        elif role == "copy":
            config = s.cfg.path.parent
            await off(_make_folder, config.as_posix(), undo.relative_to(config).as_posix())
            run.undo = undo.parent.as_posix()
            # shortcut: a source folder swapped for a link between this look and rsync's own open is not caught, upgrade
            # when rsync can be given an open folder
            await off(_make_folder, job.root, job.rel)
            row.copy_started = True
            # before the copy: a crash halfway must not lose where the replaced files are, nor that the source changed
            s.history.save(run)
        else:
            raw = staging.parent / f"{staging.name}.{role}"
        code, lines = await runner._step(run, st, argv, log, None if raw is None else str(raw), st.argv,
                                         lambda name, size: objects.append((name, size)))

        if role == "copy":
            stats = parse_stats(lines)
            run.files = (run.files or 0) + stats.get("files", 0)
            run.bytes = (run.bytes or 0) + stats.get("bytes", 0)
            run.exit_code = code or run.exit_code or 0
        if role == "fetch":
            _check_fetch(target, item, lines, code, await off(clash, objects, dest) if look else None)
            if look and len(objects) != rclone_stats(lines)["files"]:
                raise Refused(Message(code="restore_unreadable"))
        elif role in ("list", "extract"):
            if code != 0:
                raise Refused(Message(code="restore_extract_failed", params={"exit_code": code}))
            if any("Removing leading" in line for line in lines):  # a name that reaches out: -t exits 0 for all of them, -x for an absolute one (and 2 for "..")
                raise Refused(Message(code="restore_archive_unsafe"))
        elif code in WARNING_EXITS:
            warning = Message(code="rsync_partial", params={"exit_code": code})
        elif code != 0:
            raise Refused(Message(code="rsync_failed", params={"exit_code": code}))

        if role == "list":
            found = await off(read_list, raw)
            if found is None:
                raise Refused(Message(code="restore_unreadable"))
            row.files, row.bytes = found
            # what the undo folder needs is only known after extracting: the compare before the copy checks it
            await room(True, row.bytes, 0, row.files)
        elif role == "compare" or look:
            cmp = (await off(read_fetch, list(dict(objects).items()), dest) if look
                   else await off(read_compare, raw, dest, clouded))
            if cmp is None:
                raise Refused(Message(code="restore_unreadable"))
            row.create, row.replace, row.bytes = cmp.create, cmp.replace, cmp.bytes
            st.output = [f"{cmp.create} new, {cmp.replace} replaced"]
            if cmp.blocked:
                raise Refused(Message(code="restore_link_in_way", params={"path": cmp.blocked}))
            if look:  # staging gets every file, not only the new ones
                await room(True, cmp.bytes, cmp.old_bytes, cmp.create + cmp.replace)
            else:
                await room(False, cmp.bytes, cmp.old_bytes, cmp.create)
    return warning


async def execute(runner: Runner, run: RunDetail) -> RunDetail:
    s, off = runner.s, runner._off_loop
    log = lambda level, msg: s.history.log(run.id, level, msg, s.clock())
    runner.current, runner.progress = run, Progress(run_id=run.id, percent=0, bytes_done=0, bytes_total=0, speed=0,
                                                    eta_s=0)
    tmp = s.data_dir / "tmp" / run.id
    failure: Message | None = None
    row = umount = st = None
    mounted = False
    runner._cancellable = True
    try:
        run.started, run.message = s.clock(), None  # not the request: "a backup ran after the dry run" counts from here
        for r in run.restore:  # may still hold what the dry run found
            r.status = r.message = r.create = r.replace = r.files = r.bytes = None
            r.space, r.copy_started = [], False
        s.history.save(run)
        log("INFO", f"Restore started · {run.trigger} · {len(run.restore)} items")
        target = s.targets.get(run.item_id)
        plan, jobs = await off(_ready, s, run)
        if plan and plan.error:
            raise Refused(plan.error)
        steps = plan.steps if plan else []
        # 0.7.x does not know the new roles: a record that has one would stop it from starting after a downgrade
        run.steps = [StepResult(**p.model_dump() | {"role": None if p.role in NEW_ROLES else p.role}) for p in steps]
        s.history.save(run)
        umount = next((r for p, r in zip(steps, run.steps, strict=True) if p.role == "umount"), None)
        device = None
        for planned, st in zip(steps, run.steps, strict=True):
            if planned.item_id is not None or st is umount:
                continue
            argv = [device if a == "{device}" else a for a in st.argv]
            if planned.role == "mount":
                await runner._clear_mountpoint(run, umount, argv[-1], log)
            code, lines = await runner._step(run, st, argv, log)
            if planned.role == "mount":
                if code != 0:
                    raise Refused(Message(code="mount_failed", params={"target": target.name, "exit_code": code}))
                mounted = True
            elif code != 0 or not lines:
                raise Refused(Message(code="target_not_found", params={"target": target.name,
                                                                       "label": target.ident or ""}))
            else:
                device = lines[-1].strip()
        if jobs:
            tmp.mkdir(mode=0o700, parents=True)  # tar gives the staging folder the source's mode: this one stays closed
            if target.kind == "cloud":
                if s.targets.get(run.item_id) != target:  # edited meanwhile: the plan may be for another place
                    raise Refused(STALE)
                if error := runner._cloud_config(target, tmp, log):
                    raise Refused(error)
        for item_id in dict.fromkeys(p.item_id for p in steps if p.item_id is not None):
            job = jobs[item_id]
            row = job.row
            mine = [(p.role, r) for p, r in zip(steps, run.steps, strict=True) if p.item_id == item_id]
            try:
                row.message = await _item(runner, run, job, mine, target, log)
                row.status = "warning" if row.message else "success"
            except Exception as e:  # noqa: BLE001 - one item that goes wrong never stops the others
                row.status = "failure"
                if isinstance(e, Refused):
                    row.message = e.message
                elif isinstance(e, ArchiveError):
                    row.message = Message(code=e.code, params=e.params)
                else:
                    n = next((r.n for _, r in mine if r.exit_code is None), mine[-1][1].n)
                    row.message = Message(code="step_failed", params={"step": n, "exit_code": -1})
                log("ERROR", f"{job.item.name}: {row.message.code} {row.message.params}"
                             + (f" ({e.__cause__ or e})" if e.__cause__ or row.message.code == "step_failed" else ""))
            finally:
                await off(shutil.rmtree, paths(s, run.id, job.item)[1], True)
            s.history.save(run)
    except asyncio.CancelledError:
        failure = Message(code="cancelled")
        if row and row.status is None:
            row.status, row.message = "failure", failure
        log("WARN", "Cancelled by the user")
    except Refused as e:
        failure = e.message
    except Exception as e:  # noqa: BLE001 - whatever goes wrong: end the run, never hang
        failure = Message(code="step_failed", params={"step": st.n if st else 0, "exit_code": -1})
        log("ERROR", f"{type(e).__name__}: {e}")
    finally:
        runner._cancellable = False
        try:
            await off(shutil.rmtree, tmp, True)
            if mounted:
                try:
                    code = await runner._umount(run, umount, log)
                except Exception as e:  # noqa: BLE001 - the record must still get its result
                    code = -1
                    log("ERROR", f"{type(e).__name__}: {e}")
                if code != 0 and not failure and not any(r.status == "failure" for r in run.restore):
                    failure = Message(code="umount_failed", params={"exit_code": code})
            if run.undo:
                try:
                    run.undo_bytes = await off(_tidy_undo, Path(run.undo))
                    if run.undo_bytes is None:
                        run.undo = None
                except OSError as e:  # the size is unknown; the folder is still named
                    log("WARN", f"Cannot read the undo folder: {e}")
        finally:
            _finish(s, run, failure)
            try:
                s.history.save(run)
            finally:
                runner.current = runner.progress = None
    log("ERROR" if run.status == "failure" else "WARN" if run.status == "warning" else "INFO",
        f"Result: {run.status}" + (f" · {run.message.code}" if run.message else ""))
    return run


def _finish(s, run: RunDetail, failure: Message | None):
    """The run is as bad as its worst item."""
    count = lambda status: sum(r.status == status for r in run.restore)
    run.ended, run.status, run.message = s.clock(), "success", None
    if failure:
        run.status, run.message = "failure", failure
    elif n := count("failure"):
        run.status, run.message = "failure", Message(code="restore_items_failed",
                                                     params={"failed": n, "total": len(run.restore)})
    elif n := count("warning"):
        run.status, run.message = "warning", Message(code="restore_items_warning",
                                                     params={"warned": n, "total": len(run.restore)})
