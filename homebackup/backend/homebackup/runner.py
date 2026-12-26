"""Executes plans: one run at a time from a FIFO queue, always unmounting, with live rsync progress."""

import asyncio
import os
import posixpath
import re
import shutil
import time
import uuid
from collections import deque
from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING

from . import archive, cloud
from .archive import ArchiveError
from .leaving import look
from .models import Message, Progress, RunDetail, StepResult, Target
from .overlap import overlaps
from .plans import FILE_PLACEHOLDER, PlanError, mountpoint
from .system import parse_progress, parse_stats, rclone_line, rclone_stats

# a password typed into a target's mount options (the Password field is the place for it) never reaches a log
SECRET_OPTION = re.compile(r"(?i)\b(pass(?:word)?)=[^,\s]*")

if TYPE_CHECKING:
    from .store import Store

WARNING_EXITS = {23, 24}  # rsync: partial transfer / files vanished while copying
TOTALS = re.compile(r"Total bytes written: (\d+)")  # tar --totals, on stderr
UMOUNT_TRIES, UMOUNT_RETRY_S = 5, 1.0  # a busy target gets a few seconds before it counts as stuck


class Conflict(Exception):
    pass


class InvalidCapture(Exception):
    pass


def clean_list(raw: Path, out: Path, root: str) -> int:
    """Streams a NUL-separated `find` list, keeps only paths below `root` (made relative) and returns how many.
    A path outside the root, empty, absolute or containing `..` is refused: the list is never trusted."""
    prefix = os.fsencode(root.rstrip("/") + "/")
    count, tail = 0, b""

    def check(entry: bytes, dst) -> int:
        if not entry.startswith(prefix):
            raise InvalidCapture(os.fsdecode(entry))
        rel = entry[len(prefix):]
        if not rel or rel.startswith(b"/") or b".." in rel.split(b"/"):
            raise InvalidCapture(os.fsdecode(entry))
        dst.write(rel + b"\0")
        return 1

    with open(raw, "rb") as src, open(out, "wb") as dst:
        while chunk := src.read(1 << 20):
            *entries, tail = (tail + chunk).split(b"\0")
            count += sum(check(e, dst) for e in entries)
        if tail:
            count += check(tail, dst)
    return count


class Runner:
    def __init__(self, store: "Store"):
        self.s = store
        self.queue: deque[tuple[str, str]] = deque()  # (item id, trigger), or (run id, "restore")
        self.restores: dict[str, RunDetail] = {}  # waiting and running restores, by run id
        self.current: RunDetail | None = None
        self.progress: Progress | None = None
        self._task: asyncio.Task | None = None
        self.current_item: str | None = None  # popped by the worker; set before `current` exists
        self._cancellable = False
        self._wake: asyncio.Event | None = None

    # --- requests from the API -------------------------------------------------------------
    def request(self, item_id: str, trigger: str = "manual"):
        if item_id not in self.s.items:
            raise KeyError(item_id)
        if item_id in self.busy():
            raise Conflict(item_id)
        self.queue.append((item_id, trigger))
        if self._wake:
            self._wake.set()

    def request_restore(self, run: RunDetail):
        """The record exists from here on, so a waiting restore can be polled and cancelled; a restart ends it."""
        run.status, run.message = "running", Message(code="restore_waiting")
        self.s.history.save(run)
        self.restores[run.id] = run
        self.queue.append((run.id, "restore"))
        if self._wake:
            self._wake.set()

    def busy(self) -> set[str]:
        """Item ids that are queued or running, as a backup or in a restore."""
        running = {self.current.item_id} if self.current and self.current.kind == "backup" else set()
        restoring = {r.item_id for run in list(self.restores.values()) for r in run.restore}
        return ({i for i, trigger in self.queue if trigger != "restore"} | running | restoring
                | ({self.current_item} if self.current_item else set()))

    def cancel(self, run_id: str):
        try:
            self.queue.remove((run_id, "restore"))
        except ValueError:
            pass  # not a waiting restore
        else:
            run = self.restores.pop(run_id)
            run.status, run.message, run.ended = "failure", Message(code="cancelled"), self.s.clock()
            self.s.history.save(run)
            return
        if not self.current or self.current.id != run_id or not self._task:
            raise Conflict(run_id)
        if self._cancellable:  # once unmounting has started, let it finish
            self._task.cancel()

    # --- worker --------------------------------------------------------------------------
    async def worker(self):
        self._wake = asyncio.Event()
        while True:
            if not self.queue:
                self._wake.clear()
                await self._wake.wait()
                continue
            item_id, trigger = self.queue.popleft()
            if trigger == "restore":
                from . import restore_run  # it imports this module
                self.current = self.restores[item_id]
                self._task = asyncio.create_task(restore_run.execute(self, self.current))
                await asyncio.gather(self._task, return_exceptions=True)
                self._task = None
                del self.restores[item_id]
                continue
            if item_id not in self.s.items:  # deleted while queued
                continue
            # looked at again: the item or its target may have been edited while it waited. Not run, so it stays due
            if trigger == "scheduled" and self.s.held(self.s.items[item_id]):
                continue
            self.current_item = item_id
            self._task = asyncio.create_task(self.execute(item_id, trigger))
            await asyncio.gather(self._task, return_exceptions=True)
            self._task, self.current_item = None, None

    async def execute(self, item_id: str, trigger: str) -> RunDetail:
        s = self.s
        item = s.items[item_id]
        target = s.targets[item.target_id]
        now = s.clock()
        plan = await asyncio.to_thread(s.plan_for, item, trigger == "dry_run")
        run = RunDetail(id=f"{item.id}-{now:%Y%m%d%H%M%S}-{uuid.uuid4().hex[:4]}", item_id=item.id, trigger=trigger, status="running",
                        started=now, steps=[StepResult(**st.model_dump()) for st in plan.steps])
        self.current, self.progress = run, Progress(run_id=run.id, percent=0, bytes_done=0, bytes_total=0,
                                                    speed=0, eta_s=0)
        s.history.save(run)
        log = lambda level, msg: s.history.log(run.id, level, msg, s.clock())
        log("INFO", f"Run started · {trigger} · {item.name}")
        if leaves := look(item, target):
            log("INFO" if leaves.state == "note" else "WARN",
                f"{item.source} leaves your network: to {target.name}, {leaves.where}")

        failure: Message | None = plan.error
        notes: list[Message] = []  # type findings that cap the result at Warning
        if not failure:
            failure, notes = await self._gate(item, trigger, log)
        warn_exit = 0
        vanished = 0
        mounted = False
        device = None
        lists: dict[str, str] = {}  # captured find lists: name -> cleaned file
        tmp = Path(s.data_dir) / "tmp" / run.id
        umount = next((st for st in run.steps if st.role == "umount"), None)
        # a compressed item: the folder's fd and the partial file live until `finally`
        mp, rel, final = mountpoint(s.mount_root, target), item.target_path.strip("/"), f"{item.id}.tar.zst"
        verify = next((st for st in run.steps if st.role == "verify"), None)
        dfd: int | None = None
        pfd: int | None = None
        partial: str | None = None
        size: int | None = None
        source_bytes: int | None = None
        total: int | None = None  # rsync's "Total file size", summed over the run's rsync steps
        self._cancellable = True
        st = None
        try:
            for st, planned in zip(run.steps, plan.steps, strict=True):
                if failure or st.skipped or st.role == "umount":
                    if st.role == "archive" and st.skipped and not failure:
                        log("INFO", self._would_write(posixpath.join(mp, rel, final)))
                    continue
                if planned.guard is not None:  # a deleting step: look at the source again right before it
                    failure, _ = await self._gate(item, trigger, log, fatal=planned.guard)
                    if failure:
                        continue
                shown = [device if a == "{device}" else a for a in st.argv]
                argv = [lists.get(m[1], a) if (m := FILE_PLACEHOLDER.match(a)) else a for a in shown]
                if st.role in ("sweep", "replace"):  # internal: no program runs
                    t0 = time.monotonic()
                    st.exit_code = 1  # until it succeeds: a step that raises shows as failed, not as not run
                    try:
                        if st.role == "sweep":
                            dfd = archive.open_folder(mp, rel, create=True)
                            for name in archive.sweep(dfd, item.id):
                                log("INFO", f"Removed leftover {name}")
                        else:
                            try:
                                archive.replace(dfd, partial, final)
                            except OSError as e:
                                failure = Message(code="archive_replace_failed", params={"reason": e.strerror or str(e)})
                            else:
                                partial = None  # renamed: nothing left to remove
                                run.bytes, run.source_bytes, run.stored_bytes = size, source_bytes, size
                                log("INFO", f"Replaced {posixpath.join(mp, rel, final)}")
                                try:
                                    archive.sync_folder(dfd)
                                except OSError as e:  # e.g. EIO on a flaky drive: the archive is in place, maybe not durable
                                    why = archive.reason(e)
                                    # first: it is the warning the user must act on, and notes[0] is the run's message
                                    notes.insert(0, Message(code="archive_not_synced", params={"reason": why}))
                                    log("WARN", f"The new archive is in place, but the folder could not be synced: {why}")
                        st.exit_code = 1 if failure else 0
                    finally:
                        st.duration_s = round(time.monotonic() - t0, 1)
                        s.history.save(run)
                    continue
                if st.role == "archive":
                    name = posixpath.basename(verify.argv[-1])
                    try:
                        pfd = archive.create_partial(dfd, name)
                    except ArchiveError:
                        st.exit_code = -1  # tar never ran: failed, not "not run"; 1 would read as tar's "files changed" warning
                        raise
                    partial = name  # ours from here on: every way out of the run removes it
                    code, lines = await self._step(run, st, argv, log, pfd, shown)
                    failure = self._tar_failure(code, lines)
                    if failure is None:
                        try:  # off the event loop: a multi-GB flush must not freeze the UI
                            await self._off_loop(os.fsync, pfd)
                        except OSError as e:  # e.g. a share that reports the full disk only when flushing
                            failure = self._flush_failure(e)
                    size = os.fstat(pfd).st_size  # reported only once the archive has replaced the previous one
                    fd, pfd = pfd, None  # Linux releases the fd even when close fails: never close it twice
                    try:
                        os.close(fd)
                    except OSError as e:  # CIFS/NFS report deferred write errors here
                        failure = failure or self._flush_failure(e)
                    run.exit_code = code
                    source_bytes = next((int(m[1]) for line in reversed(lines) if (m := TOTALS.search(line))), None)
                    if code == 1 and not failure:  # a file changed or vanished while tar read it: not an exact copy
                        notes.append(Message(code="archive_inexact", params={"exit_code": 1}))
                    continue
                if st.role == "verify":
                    null = os.open(os.devnull, os.O_WRONLY)
                    try:
                        code, _ = await self._step(run, st, argv, log, null, shown)
                    finally:
                        os.close(null)
                    if code != 0:
                        failure = Message(code="archive_verify_failed", params={"exit_code": code})
                        run.exit_code = code
                    continue
                if argv[0] == "mount":
                    await self._clear_mountpoint(run, umount, argv[-1], log)
                if argv[0] == "rsync":  # --delete through a planted link would empty a source folder
                    st.exit_code = -1  # a refusal shows as failed, not as "not run"
                    for step in plan.steps:  # all of the run's copies, so that a refusal leaves nothing half done
                        if step.argv[:1] == ["rsync"]:
                            await asyncio.to_thread(archive.refuse_links, mp, step.argv[-1])
                    st.exit_code = None
                if argv[0] == "rclone":
                    st.exit_code = -1  # until it starts: without its config it failed, it was not skipped
                    failure = self._cloud_config(target, tmp, log)
                    if failure:
                        continue
                    argv = cloud.with_config(argv, tmp)
                    st.exit_code = None
                raw = None
                if planned.capture:
                    tmp.mkdir(parents=True, exist_ok=True)
                    raw = str(tmp / f"{planned.capture.name}.raw")
                code, lines = await self._step(run, st, argv, log, raw, shown)
                prog = argv[0]
                if st.role == "fstype":  # not the device lookup: it reads the mounted drive's filesystem
                    if code != 0:
                        failure = Message(code="step_failed", params={"step": st.n, "exit_code": code})
                    elif lines and lines[0].strip() == "vfat":  # no file over 4 GiB
                        failure = Message(code="compress_vfat", params={"filesystem": "vfat", "target": target.name})
                elif prog == "blkid":
                    if code != 0 or not lines:
                        failure = Message(code="target_not_found", params={"target": target.name, "label": target.ident or ""})
                    else:
                        device = lines[-1].strip()
                elif prog == "mount":
                    if code != 0:
                        failure = Message(code="mount_failed", params={"target": target.name, "exit_code": code})
                    else:
                        mounted = True
                elif prog == "find":
                    if code == 1:  # something vanished or was unreadable while listing: copy what was found
                        notes.append(Message(code="list_partial", params={"exit_code": code}))
                    elif code != 0:
                        failure = Message(code="list_failed", params={"exit_code": code})
                    if not failure and planned.capture and raw:
                        try:
                            out = str(tmp / f"{planned.capture.name}.list")
                            n = await asyncio.to_thread(clean_list, Path(raw), Path(out), planned.capture.root)
                            lists[planned.capture.name] = out
                            st.output = [f"{n} files selected"]
                            log("INFO", f"{n} files selected")
                            self.s.history.save(run)
                        except InvalidCapture as e:
                            failure = Message(code="capture_invalid_path", params={"path": str(e)})
                            log("ERROR", f"Refused path from find: {e}")
                elif prog == "df":
                    free = int(lines[-1]) if code == 0 and lines and lines[-1].strip().isdigit() else None
                    s.last_free[target.id] = free
                    if free is None:
                        failure = Message(code="step_failed", params={"step": st.n, "exit_code": code})
                    elif free < target.min_free_bytes:
                        failure = Message(code="not_enough_space", params={"free": free, "min": target.min_free_bytes})
                elif prog == "rsync":
                    stats = parse_stats(lines)
                    run.files = (run.files or 0) + stats.get("files", 0)
                    run.bytes = (run.bytes or 0) + stats.get("bytes", 0)
                    run.deleted = (run.deleted or 0) + stats.get("deleted", 0)
                    # shortcut: a step with no total goes unnoticed (the sum understates), upgrade if a plan can omit --stats
                    if "total" in stats:
                        total = (total or 0) + stats["total"]
                    run.exit_code = code
                    vanished += sum("vanished" in line for line in lines)
                    if code in WARNING_EXITS:
                        warn_exit = code
                    elif code != 0:
                        failure = Message(code="rsync_failed", params={"exit_code": code})
                elif prog == "rclone":
                    stats = rclone_stats(lines)
                    # nothing is ever deleted, and what the target holds in total is not known: no stored_bytes
                    run.files, run.bytes, run.deleted = stats.get("files", 0), stats.get("bytes", 0), 0
                    run.exit_code = code
                    if code == 10 and not cloud.uploads_failed(lines):  # its exit code hides other errors
                        notes.insert(0, Message(code="cloud_budget", params={"hours": cloud.budget(target)}))
                    elif code in cloud.WARNING_EXITS and run.files:  # with nothing uploaded it is not partial
                        notes.insert(0, Message(code="rclone_partial", params={"exit_code": code}))
                    elif code != 0:
                        failure = cloud.problem(target, lines, code)
                elif code != 0:
                    failure = Message(code="step_failed", params={"step": st.n, "exit_code": code})
        except asyncio.CancelledError:
            failure = Message(code="cancelled")
            log("WARN", "Cancelled by the user")
        except ArchiveError as e:
            failure = Message(code=e.code, params=e.params)
            log("ERROR", f"Archive: {e.code} {e.params}")
        except Exception as e:  # noqa: BLE001 - e.g. a program missing on the host: fail the run, never hang
            failure = Message(code="step_failed", params={"step": st.n if st else 0, "exit_code": -1})
            log("ERROR", f"{type(e).__name__}: {e}")
        finally:
            self._cancellable = False
            shutil.rmtree(tmp, ignore_errors=True)
            if pfd is not None:
                try:
                    os.close(pfd)
                except OSError as e:  # the partial is removed and the target unmounted all the same
                    log("ERROR", f"Cannot close {partial}: {e}")
            if dfd is not None:  # closed before unmounting, or the mount stays busy
                try:
                    if partial:
                        archive.remove_partial(dfd, partial)
                        log("INFO", f"Removed {partial}")
                except OSError as e:
                    log("ERROR", f"Cannot remove {partial}: {e}")
                finally:
                    os.close(dfd)
            if umount and mounted:
                code = await self._umount(run, umount, log)
                if code != 0 and not failure:
                    failure = Message(code="umount_failed", params={"exit_code": code})

        run.ended = s.clock()
        if failure:
            run.status, run.message = "failure", failure
        elif warn_exit or notes:
            run.status = "warning"
            if warn_exit:
                run.message = Message(code="rsync_vanished" if warn_exit == 24 else "rsync_partial",
                                      params={"exit_code": warn_exit, "files": vanished})
            else:
                run.message = notes[0]
        else:
            run.status = "success"
        # Only a real, good run of a type that copies the whole source says what the target holds. Immich recent copies
        # a window, a user type may copy anything, and a compressed item has no rsync step (its archive set it above).
        if (total is not None and trigger != "dry_run" and run.status != "failure"
                and (item.type == "rsync" or (item.type == "immich" and item.immich_mode == "full"))):
            run.stored_bytes = total
        log("ERROR" if failure else "WARN" if warn_exit or notes else "INFO",
            f"Result: {run.status}" + (f" · {failure.code}" if failure else ""))
        s.history.save(run)
        s.history.prune(s.settings.keep_runs, s.settings.keep_days, s.clock(), s.items)
        self.current = self.progress = None
        s.publisher.refresh()  # never waits for Home Assistant
        await self._hook(run, item.name, s.hook_for(item, run.status))
        return run

    async def _hook(self, run: RunDetail, item_name: str, script: str | None):
        """Calls the HA script for this result. A failing hook is only logged: it never changes the run."""
        if not script or run.trigger == "dry_run" or (run.message and run.message.code == "cancelled"):
            return
        variables = {"item": item_name, "result": run.status, "files": run.files or 0, "bytes": run.bytes or 0,
                     "deleted": run.deleted or 0, "exit_code": run.exit_code,
                     "message": run.message.code if run.message else ""}
        try:
            error = await asyncio.to_thread(self.s.call_script, script, variables)
        except Exception as e:  # noqa: BLE001 - whatever the hook does, the run is already finished
            error = f"{type(e).__name__}: {e}"
        log = self.s.history.log
        if error:
            log(run.id, "WARN", f"Hook {script} failed: {error}", self.s.clock())
        else:
            log(run.id, "INFO", f"Hook {script} called", self.s.clock())

    async def _gate(self, item, trigger: str, log, fatal: list[str] | None = None):
        """The type's source check (read-only, before anything is mounted). Returns (failure, notes).
        Errors always fail the run; with `fatal`, a note whose code is listed fails it too."""
        s = self.s
        # an incompletely restored source must not go over the good backup; a manual run is the user's own decision
        if trigger not in ("manual", "dry_run") and (folder := await asyncio.to_thread(s.half_restored, item)):
            log("ERROR", f"The last restore to {folder} was not complete: only a manual run may back it up")
            return Message(code="restore_unfinished", params={"source": folder}), []
        if fatal is None:  # the first look only; the later per-step looks are about the source
            try:
                found = await asyncio.to_thread(overlaps, s, item)
            except Exception as e:  # noqa: BLE001 - the overlap check is advice; it must not stop a run by crashing
                log("WARN", f"Overlap check failed: {type(e).__name__}: {e}")
                found = []
            for c in found:
                log("WARN", f"Overlap: {c.message.code} {c.message.params}")
            if blocking := next((c for c in found if c.level == "error"), None):
                return blocking.message, []
        try:
            pre = await asyncio.to_thread(s.preflight, item)
        except PlanError as e:  # the type loader's choke point: failed, timed out, or malformed
            log("ERROR", f"Source check failed: {e.code}")
            return Message(code=e.code, params=e.params), []
        except Exception as e:  # noqa: BLE001 - whatever else goes wrong must stop the run, not crash it
            log("ERROR", f"Source check failed: {type(e).__name__}: {e}")
            return Message(code="type_failed", params={"type": item.type}), []
        if not pre:
            return None, []
        msgs = [Message(**m) for m in pre["errors"]]
        notes = [Message(**m) for m in pre["notes"]]
        for m in notes:
            log("WARN", f"Source check: {m.code}")
        if msgs:
            return msgs[0], []
        if fatal is not None and (bad := next((m for m in notes if m.code in fatal), None)):
            return bad, []
        return None, notes

    def _cloud_config(self, target: Target, tmp: Path, log) -> Message | None:
        """Writes the run's own rclone.conf into `tmp`, or says why it cannot."""
        secret = self.s._stored_secret(target)
        if secret is None:
            return Message(code="cloud_secret_missing")
        tmp.mkdir(mode=0o700, parents=True, exist_ok=True)
        try:
            cloud.write_config(target, secret, tmp)
        except ValueError as e:  # a control character, in a file edited by hand; the text names the key, not the value
            log("ERROR", str(e))
            return Message(code="cloud_secret")
        return None

    async def _clear_mountpoint(self, run: RunDetail, umount: StepResult | None, path: str, log):
        # off the loop: a stale mount of a dead share can block both calls (mount needs an existing mount point)
        await asyncio.to_thread(Path(path).mkdir, parents=True, exist_ok=True)
        if umount and await asyncio.to_thread(os.path.ismount, path):  # an earlier run could not unmount it
            log("WARN", "Target still mounted from an earlier run: unmounting")
            await self._umount(run, umount.model_copy(), log)  # a copy: the plan's last step keeps its own result

    async def _umount(self, run: RunDetail, st: StepResult, log) -> int:
        """A busy target gets a few tries (e.g. tar's zstd child holds the partial for up to ~1.5 s)."""
        code, _ = await self._step(run, st, st.argv, log)
        for _ in range(UMOUNT_TRIES - 1):
            if code == 0:
                break
            await asyncio.sleep(UMOUNT_RETRY_S)
            code, _ = await self._step(run, st, st.argv, log)
        return code

    @staticmethod
    def _tar_failure(code: int, lines: list[str]) -> Message | None:
        """tar write: 0 and 1 (a file changed while read) keep the archive; anything else fails the run."""
        if code in (0, 1):
            return None
        if any("No space left on device" in line for line in lines):
            return Message(code="archive_no_space")
        if any("File too large" in line for line in lines):
            return Message(code="archive_too_large")
        return Message(code="archive_failed", params={"exit_code": code})

    @staticmethod
    def _flush_failure(e: OSError) -> Message:
        err = archive.write_error(e)
        return Message(code=err.code, params=err.params)

    @staticmethod
    async def _off_loop(fn, *args):
        """`fn` in a thread. A cancel waits for it to finish (its fd must stay open until then), then re-raises."""
        fut = asyncio.ensure_future(asyncio.to_thread(fn, *args))
        cancelled = False
        while not fut.done():
            try:
                await asyncio.wait([fut])  # never cancels `fut`, never raises its error
            except asyncio.CancelledError:
                cancelled = True
        if cancelled:
            raise asyncio.CancelledError
        return fut.result()

    @staticmethod
    def _would_write(path: str) -> str:
        try:
            size = os.stat(path).st_size  # read-only: a dry run never touches the target
        except OSError:
            return f"Dry run: would write {path} (no previous archive)"
        return f"Dry run: would write {path} (replaces {size} bytes)"

    async def _step(self, run: RunDetail, st: StepResult, argv: list[str], log, stdout_to: str | int | None = None,
                    shown: list[str] | None = None,
                    on_skip: Callable[[str, int], None] | None = None) -> tuple[int, list[str]]:
        """Runs one program -> (exit code, its lines). rclone's last statistics line, as printed, comes last (for
        rclone_stats) and is not logged; `on_skip` gets each object, with its size, that a dry run would copy."""
        lines: list[str] = []
        last_stats: list[str] = []

        def on_rclone(line: str):
            stats, skipped, level, text = rclone_line(line)
            if stats is not None:
                last_stats[:] = [line]
                done, total = stats.get("bytes") or 0, stats.get("totalBytes") or 0  # the total grows while it lists
                self.progress = Progress(run_id=run.id, percent=min(100, 100 * done / total) if total else 0,
                                         bytes_done=done, bytes_total=total, speed=int(stats.get("speed") or 0),
                                         eta_s=int(stats.get("eta") or 0))
            elif skipped:
                if on_skip and skipped["skipped"] == "copy":
                    on_skip(skipped["object"], skipped["size"])
            else:
                for part in text.splitlines():
                    lines.append(part)
                    log(level, part)

        def on_line(line: str):
            if argv[0] == "rclone":
                on_rclone(line)
                return
            if argv[0] == "rsync" and (p := parse_progress(line)):
                done, pct, speed, eta = p
                total = int(done * 100 / pct) if pct else 0
                self.progress = Progress(run_id=run.id, percent=pct, bytes_done=done, bytes_total=total,
                                         speed=speed, eta_s=eta)
                return
            for part in line.splitlines():
                lines.append(part)
                level = "WARN" if ("vanished" in part or "warning" in part.lower()) else "INFO"
                log(level, part)

        log("CMD", SECRET_OPTION.sub(r"\1=***", " ".join(shown or argv)))
        t0 = time.monotonic()
        try:
            code = await (self.s.exec(argv, on_line, stdout_to=stdout_to) if stdout_to is not None else self.s.exec(argv, on_line))
        finally:
            st.duration_s = round(time.monotonic() - t0, 1)
            st.output = lines[-20:]
        st.exit_code = code
        log("INFO", f"exit {code} · {st.duration_s} s")
        self.s.history.save(run)
        return code, lines + last_stats
