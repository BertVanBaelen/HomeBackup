"""The one façade the API talks to: config file, run history, runner, backup types and the host."""

import asyncio
import contextlib
import logging
import os
import shutil
import tempfile
import threading
import time
import uuid
from collections.abc import Awaitable, Callable
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from croniter import croniter

from . import cloud, ha
from . import fixtures as fx
from .config import ConfigFile, new_id
from .entities import Publisher, item_states
from .history import History
from .leaving import look
from .models import (
    Ack,
    Attention,
    BackupType,
    Check,
    ConfigStatus,
    Device,
    Entry,
    Folder,
    Item,
    ItemCheck,
    ItemView,
    Leaving,
    Listing,
    Message,
    Plan,
    RestoreItem,
    RunDetail,
    Settings,
    Status,
    StepResult,
    Stored,
    Target,
    TargetIn,
    TargetStatus,
    TargetTest,
    TargetView,
)
from .overlap import overlaps, related
from .plans import BUILTIN_TYPES, PlanError, build_plan, item_error, load_types, mountpoint, type_ctx
from .policy import RCLONE_PROBE_FILE, SOURCE_ROOTS, rclone_error, under
from .restore import restorable, space_error
from .runner import Conflict, Runner
from .system import Exec, FakeExec, parse_blkid_export, port_open, real_exec
from .typeload import Approvals, fingerprint, read_files

__all__ = ["Conflict", "InUse", "Store"]


class InUse(Exception):
    pass


class BadPath(Exception):
    pass


def _identity(t: Target) -> tuple:
    """A saved secret belongs to this: a NAS password never goes to a provider, or the other way round."""
    return t.kind, t.provider, t.protocol


class Refused(Exception):
    """A save or a restore the rules refuse; `message` is the reason the UI translates."""

    def __init__(self, message: Message):
        super().__init__(message.code)
        self.message = message


BROWSE_LIMIT = 500
# Test target of a cloud target, all of it: --contimeout covers connecting only, and a server that accepts and then says
# nothing would hold rclone for minutes
PROBE_SECONDS = 50
LOG_LEVELS = {"info": logging.INFO, "warning": logging.WARNING, "debug": logging.DEBUG}


def apply_log_level(level: str):
    """Settings' log level for the add-on's own log (the `homebackup` loggers); run logs are never filtered."""
    logging.getLogger("homebackup").setLevel(LOG_LEVELS[level])


def _prepare_types_dir(folder: Path):
    """The folder users drop types into: created with a pointer to the authoring guide (rewritten at every start)."""
    try:
        folder.mkdir(parents=True, exist_ok=True)
        doc = Path(os.environ.get("HOMEBACKUP_AUTHORING_DOC") or Path(__file__).parents[2] / "TYPES_AUTHORING.md")
        (folder / "README.txt").write_text(
            "Your own backup types go here: one folder per type with type.json and plan.py.\n"
            "A type only runs after you approve its exact code in HomeBackup > Settings > Backup types.\n"
            "See TYPES_AUTHORING.md in this folder.\n", encoding="utf-8")
        if doc.is_file():
            (folder / "TYPES_AUTHORING.md").write_bytes(doc.read_bytes())
    except OSError:
        logging.getLogger("homebackup.types").warning("cannot prepare %s", folder)


class Store:
    def __init__(self, data_dir: Path, config_path: Path, mount_root: Path, exec: Exec,
                 port_check: Callable[[str, int], Awaitable[bool]] = port_open,
                 clock: Callable[[], datetime] | None = None, time_zone: str | None = None,
                 scripts: Callable[[], list[str] | None] = ha.scripts, type_dirs: list[tuple[Path, bool]] | None = None,
                 call_script: Callable[[str, dict], str | None] = ha.call_script, scheduler: bool = True,
                 publish: Callable[[str, dict | None], None] = ha.set_state):
        self.data_dir = data_dir
        self.cfg = ConfigFile(config_path, data_dir / "secrets")
        self.cfg.load()
        apply_log_level(self.cfg.config.settings.log_level)
        self.history = History(data_dir / "history.db", data_dir / "logs")
        self.history.mark_interrupted()
        # a crash mid-run leaves that run's temp folder (the runner removes it only in `finally`); rmtree does not
        # follow links inside it, and refuses if tmp itself is a link
        shutil.rmtree(data_dir / "tmp", ignore_errors=True)
        self.mount_root, self.exec, self.port_check, self.list_scripts = mount_root, exec, port_check, scripts
        self.call_script, self.scheduler_enabled = call_script, scheduler
        self.tz = time_zone or ha.time_zone()
        self.clock = clock or (lambda: datetime.now(ZoneInfo(self.tz)))
        self.type_dirs = type_dirs or [(BUILTIN_TYPES, True)]
        self.approvals = Approvals(data_dir / "approved_types.json")
        self.types = load_types(self.type_dirs, self.approvals.load())
        self.last_free: dict[str, int | None] = {}
        self.archive_problem: Message | None = None  # set by check_archive_tools: compressed items cannot run
        # the source folders HA maps into the add-on: visible path -> real path
        self.sources = {p: Path(p) for p in SOURCE_ROOTS}
        self.runner = Runner(self)
        self._starting_restore = threading.Lock()
        self.publisher = Publisher(self, publish)

    # --- construction ----------------------------------------------------------------------
    @classmethod
    def from_env(cls) -> "Store":
        if os.environ.get("HOMEBACKUP_DEMO"):
            return cls.demo(Path(os.environ.get("HOMEBACKUP_DATA") or tempfile.mkdtemp(prefix="homebackup-demo-")))
        data = Path(os.environ.get("HOMEBACKUP_DATA", "/data"))
        config = Path(os.environ.get("HOMEBACKUP_CONFIG", "/config/homebackup.yaml"))
        user_types = Path(os.environ.get("HOMEBACKUP_TYPES") or config.parent / "types")
        _prepare_types_dir(user_types)
        return cls(data, config, Path(os.environ.get("HOMEBACKUP_MOUNT_ROOT", "/mnt/hb")), real_exec,
                   type_dirs=[(BUILTIN_TYPES, True), (user_types, False)])

    @classmethod
    def demo(cls, data: Path, rsync_seconds: float = 600, start_running: bool = True) -> "Store":
        """The design's sample data on a frozen clock, with simulated commands (no root, no Linux needed)."""
        t0 = time.monotonic()
        fake_now = os.environ.get("HOMEBACKUP_FAKE_NOW")
        base = datetime.fromisoformat(fake_now) if fake_now and fake_now != "live" else fx.SAMPLE_NOW
        clock = (lambda: datetime.now(fx.TZ)) if fake_now == "live" else (
            lambda: base + timedelta(seconds=time.monotonic() - t0))
        fresh = not (data / "homebackup.yaml").exists()
        store = cls(data, data / "homebackup.yaml", data / "mnt",
                    FakeExec(fx.DEVICES, rsync_seconds=rsync_seconds, rsync_bytes=int(45.6 * fx.GB)),
                    port_check=lambda host, port: _true(), clock=clock, time_zone="Europe/Brussels",
                    scripts=lambda: fx.SCRIPTS, call_script=lambda entity, variables: None, scheduler=False,
                    publish=lambda entity, state: None)
        if fresh:
            store.cfg.config.targets, store.cfg.config.items = list(fx.TARGETS), list(fx.ITEMS)
            store.cfg.config.settings = fx.SETTINGS.model_copy()
            store.cfg.save()
            store.cfg.set_password(fx.TARGETS[2], "demo")
            for r in fx.build_runs(base):
                store.history.save(RunDetail(**r.model_dump()))
        store.sources = {p: data / "fs" / p.strip("/") for p in SOURCE_ROOTS}
        if fresh:
            _demo_files(data / "fs")
            _demo_restorable(store)
        if start_running:
            store.runner.request(next(i.id for i in fx.ITEMS if i.name == fx.RUNNING["item"]), "scheduled")
        return store

    # --- config views ------------------------------------------------------------------------
    @property
    def items(self) -> dict[str, Item]:
        return {i.id: i for i in self.cfg.config.items}

    @property
    def targets(self) -> dict[str, Target]:
        return {t.id: t for t in self.cfg.config.targets}

    @property
    def settings(self) -> Settings:
        return self.cfg.config.settings.model_copy(update={"time_zone": self.tz})

    def config_status(self) -> ConfigStatus:
        c = self.cfg.config
        return ConfigStatus(path=str(self.cfg.path), valid=self.cfg.error is None, items=len(c.items),
                            targets=len(c.targets), error=self.cfg.error, message=self.cfg.message)

    def reload_config(self) -> ConfigStatus:
        self.cfg.load()
        apply_log_level(self.cfg.config.settings.log_level)
        return self.config_status()

    def save_settings(self, s: Settings) -> Settings:
        self.cfg.check_writable()
        self.cfg.config.settings = s
        self.cfg.save()
        apply_log_level(s.log_level)
        return self.settings

    # --- items ---------------------------------------------------------------------------------
    def save_item(self, item: Item, item_id: str | None = None) -> Item:
        if item.target_id not in self.targets:
            raise KeyError(item.target_id)
        stored = self.items.get(item_id) if item_id else None
        # the server owns the id and the consent, whatever the body says
        item = item.model_copy(update={"id": item_id or new_id("it"), "ack": stored.ack if stored else None})
        if e := item_error(item, self.targets[item.target_id]):
            raise Refused(e)
        self.cfg.check_writable()
        items = self.cfg.config.items
        if item_id is None:
            items.append(item)
        else:
            items[next(i for i, x in enumerate(items) if x.id == item_id)] = item  # StopIteration -> 404
        self.cfg.save()
        return item

    def leaving(self, item: Item) -> Leaving | None:
        """What leaves the network with this item, saved or not, judged by the consent that is stored."""
        target = self.targets.get(item.target_id)
        saved = self.items.get(item.id)
        return look(item.model_copy(update={"ack": saved.ack if saved else None}), target) if target else None

    def held(self, item: Item) -> bool:
        """Data would leave and nobody agreed: no schedule may start this item."""
        found = self.leaving(item)
        return found is not None and found.state == "needed"

    def acknowledge(self, item_id: str, source: str, where: str) -> Item:
        """Records the user's yes to `source` going to `where`; raises Refused when the item is no longer that."""
        self.cfg.check_writable()
        items = self.cfg.config.items
        i = next(i for i, x in enumerate(items) if x.id == item_id)
        item = items[i]
        found = self.leaving(item)
        if found is None or (source, where) != (item.source, found.where):
            raise Refused(Message(code="leaving_changed"))
        ack = Ack(target_id=item.target_id, source=source, where=where, at=self.clock())
        items[i] = item.model_copy(update={"ack": ack})
        self.cfg.save()
        return items[i]

    def delete_item(self, item_id: str):
        if self.runner.current and self.runner.current.item_id == item_id:
            raise InUse(item_id)
        self.cfg.check_writable()
        self.cfg.config.items = [i for i in self.cfg.config.items if i.id != item_id]
        self.cfg.save()

    def item_views(self) -> list[ItemView]:
        return [self._view(i) for i in self.items.values()]

    def _view(self, item: Item) -> ItemView:
        # dry runs say nothing about the backup: they never hide the last real or good run, however many there are
        finished = [r for r in self.history.for_item(item.id, 15, real=True) if r.status != "running"]
        ok = self.history.newest(item.id, good=True)
        stored = None
        if ok and ok.stored_bytes is not None:
            # rsync runs always set `files` and archive runs never do: that is what tells the two apart
            stored = Stored(kind="archive" if ok.files is None else "synced", bytes=ok.stored_bytes,
                            source_bytes=ok.source_bytes, at=ok.started)
        return ItemView(**item.model_dump(), next_run=self._next_run(item),
                        last_run=next(iter(self.history.for_item(item.id, 1)), None),
                        recent=[r.status for r in finished[:14]][::-1], last_success=ok.started if ok else None,
                        stored=stored, leaving=self.leaving(item))

    def entity_states(self) -> dict[str, dict]:
        """What Home Assistant shows for every item: entity id -> {"state", "attributes"}."""
        out: dict[str, dict] = {}
        for item in self.items.values():
            out |= item_states(item, self.history.newest(item.id), self.history.newest(item.id, good=True),
                               self._next_run(item))
        return out

    def _next_run(self, item: Item) -> datetime | None:
        if not item.enabled or not croniter.is_valid(item.schedule) or self.held(item):
            return None
        return self._next_runs(item.schedule, 1)[0]

    def _next_runs(self, cron: str, n: int) -> list[datetime]:
        it = croniter(cron, self.clock().astimezone(ZoneInfo(self.tz)))
        return [it.get_next(datetime) for _ in range(n)]

    def check_item(self, item: Item) -> ItemCheck:
        checks: list[Check] = []
        folders: list[Folder] = []
        valid = croniter.is_valid(item.schedule)
        if not valid:
            checks.append(Check(level="error", message=Message(code="cron_invalid")))
        target = self.targets.get(item.target_id)
        if target is None:
            checks.append(Check(level="error", message=Message(code="target_unknown")))
        else:
            if e := item_error(item, target):
                checks.append(Check(level="error", message=e))
            if item.compress and any(under(item.source, r) for r in ("/media", "/backup")):  # barely compressible
                checks.append(Check(level="warning", message=Message(code="compress_media")))
            loaded = self.types.get(item.type)
            if loaded is None:
                checks.append(Check(level="error", message=Message(code="type_not_installed", params={"type": item.type})))
            elif loaded.steps is None:
                m = loaded.meta
                if m.state == "needs_approval":
                    checks.append(Check(level="error", message=Message(code="type_not_approved", params={"type": item.type})))
                else:
                    reason = {"reason": m.error.code, **m.error.params} if m.error else {}
                    checks.append(Check(level="error", message=Message(code="type_broken", params={"type": item.type, **reason})))
            free = None if target.kind == "cloud" else self.last_free.get(target.id)  # it may have been a share
            if free is not None:
                checks.append(Check(level="ok" if free >= target.min_free_bytes else "warning",
                                    message=Message(code="free_space", params={"free": free, "min": target.min_free_bytes})))
            checks += overlaps(self, item)
            if loaded is not None and loaded.steps is not None:
                plan = self.plan_for(item)
                if plan.error and (err := Check(level="error", message=plan.error)) not in checks:  # item_error
                    checks.append(err)
                try:
                    if pre := self.preflight(item):
                        checks += [Check(level="error", message=Message(**m)) for m in pre["errors"]]
                        checks += [Check(level="warning", message=Message(**m)) for m in pre["notes"]]
                    if loaded.folders:
                        ctx = type_ctx(target, mountpoint(self.mount_root, target), False, self.type_ctx())
                        folders = [Folder(**f) for f in loaded.folders(item.model_dump(exclude={"ack"}), ctx)]
                except PlanError as e:
                    checks.append(Check(level="error", message=Message(code=e.code, params=e.params)))
        return ItemCheck(checks=checks, schedule_valid=valid, leaving=self.leaving(item),
                         next_runs=self._next_runs(item.schedule, 5) if valid else [],
                         folders=folders or [Folder(path=item.source.rstrip("/") + "/", tag="full")])

    def plan_for(self, item: Item, dry_run: bool = False, notes: bool = False) -> Plan:
        target = self.targets[item.target_id]
        plan = build_plan(item, target, self.types, self.mount_root, str(self.cfg.cred_path(target.id)), dry_run,
                          self.type_ctx())
        if plan.error is None:
            try:  # the source as it really is: a link in /share to /data passes build_plan's path check
                real = self._resolve(item.source)
            except BadPath:
                return Plan(steps=[], programs=plan.programs,
                            error=Message(code="source_resolves_outside_roots", params={"source": item.source}))
            if target.kind == "cloud" and os.path.exists(real) and not os.path.isdir(real):
                # rclone would copy one file as <prefix>/<name>; a missing folder is left to the run
                return Plan(steps=[], programs=plan.programs,
                            error=Message(code="cloud_source_file", params={"source": item.source}))
        if plan.error is None and item.compress and self.archive_problem:
            return Plan(steps=[], programs=plan.programs, error=self.archive_problem)
        if notes and plan.error is None:
            try:
                pre = self.preflight(item)
            except PlanError as e:
                plan.notes = [Check(level="error", message=Message(code=e.code, params=e.params))]
            else:
                if pre:
                    plan.notes = ([Check(level="error", message=Message(**m)) for m in pre["errors"]]
                                  + [Check(level="warning", message=Message(**m)) for m in pre["notes"]])
            if item.compress and any(under(item.source, r) for r in ("/media", "/backup")):
                plan.notes.append(Check(level="warning", message=Message(code="compress_media")))
            plan.notes += overlaps(self, item)
            plan.leaving = self.leaving(item)
        return plan

    async def check_archive_tools(self):
        """Once at start-up: GNU tar (busybox tar lacks what the archive steps use) and zstd, or archive_problem."""
        lines: list[str] = []
        try:
            code = await self.exec(["tar", "--version"], lines.append)
        except Exception as e:  # noqa: BLE001 - a broken exec means no usable tar; the add-on must still start
            logging.getLogger("homebackup").warning("tar --version failed: %s: %s", type(e).__name__, e)
            code = -1
        tool = ("tar" if code != 0 or not lines or "GNU tar" not in lines[0]
                else "zstd" if shutil.which("zstd") is None else None)
        self.archive_problem = Message(code="archive_tools_missing", params={"tool": tool}) if tool else None
        if tool:
            logging.getLogger("homebackup").warning("%s not found: items with compress on cannot run", tool)

    def type_ctx(self) -> dict:
        """What types get beyond the plan basics: the store clock and read-only, source-mapped file access."""
        return {"now": self.clock(), "list_dir": self.list_source, "first_file": self.first_source_file}

    def preflight(self, item: Item) -> dict | None:
        """The type's read-only source gate: {"errors": [...], "notes": [...]} as message dicts, or None."""
        t = self.types.get(item.type)
        if t is None or t.preflight is None:
            return None
        target = self.targets.get(item.target_id)
        if target is None:
            return None
        ctx = type_ctx(target, mountpoint(self.mount_root, target), False, self.type_ctx())
        return t.preflight(item.model_dump(exclude={"ack"}), ctx)

    # --- targets -------------------------------------------------------------------------------
    async def save_target(self, t: TargetIn, target_id: str | None = None) -> Target:
        """Raises KeyError when the target was deleted meanwhile."""
        self.cfg.check_writable()
        secret = t.password
        if e := cloud.target_error(t) or (cloud.secret_error(t, secret) if secret else None):
            raise Refused(e)
        if secret and t.kind == "cloud" and t.provider == "hetzner_storagebox":
            secret = await cloud.obscure(self.exec, secret)
            if secret is None:
                raise Refused(Message(code="cloud_secret_failed"))
            self.cfg.check_writable()  # the config may have been reloaded meanwhile
        data = t.model_dump(exclude={"password", "id"})
        targets = self.cfg.config.targets
        if target_id is None:
            target = Target(**data, id=new_id("tg"))
            targets.append(target)
        else:
            idx = next((i for i, x in enumerate(targets) if x.id == target_id), None)
            if idx is None:
                raise KeyError(target_id)
            target = Target(**data, id=target_id)
            if _identity(targets[idx]) != _identity(target):  # before the save: it may fail halfway
                self.cfg.delete_password(target_id)
            targets[idx] = target
        self.cfg.save()
        if secret:
            self.cfg.set_password(target, secret)
        return target

    def _stored_secret(self, t: Target) -> str | None:
        """The saved secret, if it was saved for the same kind of target as `t` is (now, perhaps unsaved)."""
        saved = self.targets.get(t.id)
        return self.cfg.secret(t) if saved and _identity(saved) == _identity(t) else None

    def delete_target(self, target_id: str):
        if any(i.target_id == target_id for i in self.items.values()):
            raise InUse(target_id)
        self.cfg.check_writable()
        self.cfg.config.targets = [t for t in self.cfg.config.targets if t.id != target_id]
        self.cfg.save()
        self.cfg.delete_password(target_id)

    async def devices(self) -> list[Device]:
        lines: list[str] = []
        await self.exec(["blkid", "-o", "export"], lines.append)
        return parse_blkid_export("\n".join(lines))

    async def target_status(self, t: Target, devices: list[Device]) -> TargetStatus:
        if t.kind == "cloud":  # no connection, on a page load or for a due item: an unreachable provider fails the run
            return TargetStatus(ok=True)
        if t.kind == "drive":
            dev = next((d for d in devices if (d.uuid if t.find_by == "uuid" else d.label) == t.ident), None)
            if dev is None:
                return TargetStatus(ok=False, problem=Message(code="drive_not_found"))
            return TargetStatus(ok=True, device=dev.device, free_bytes=self.last_free.get(t.id))
        if await self.port_check(t.host or "", 445 if t.protocol == "smb" else 2049):
            return TargetStatus(ok=True, free_bytes=self.last_free.get(t.id))
        return TargetStatus(ok=False, problem=Message(code="host_unreachable", params={"host": t.host or ""}))

    async def target_views(self) -> list[TargetView]:
        devices = await self.devices()
        return [TargetView(**t.model_dump(), password_set=self.cfg.has_password(t),
                           status=await self.target_status(t, devices),
                           used_by=[i.id for i in self.items.values() if i.target_id == t.id])
                for t in self.targets.values()]

    async def test_target(self, t: TargetIn) -> TargetTest:
        """Find, mount read/write at a mount point of its own, write a probe file, check free space, always unmount.
        A cloud target has no mount: see _test_cloud.
        Raises InUse while a run uses or has queued this target: refused, not queued."""
        if t.id and any(self.items[i].target_id == t.id for i in self.runner.busy() if i in self.items):
            raise InUse(t.id)
        if t.kind == "cloud":  # before set_password below: a typed cloud secret is never written as a credentials file
            return await self._test_cloud(t)
        # never the saved target's mount point (a run may use it at any moment); a typed (unsaved) password goes in a
        # temporary credentials file, never over the saved one
        probe = Target(**t.model_dump(exclude={"password", "id"}), id=f"test-{uuid.uuid4().hex[:6]}")
        if t.password:
            self.cfg.set_password(probe, t.password)
        cred = self.cfg.cred_path(t.id if not t.password and self._stored_secret(t) is not None else probe.id)
        mp = mountpoint(self.mount_root, probe)
        sink: list[str] = []
        device, mounted = None, False

        async def probe_it() -> TargetTest:
            nonlocal device, mounted
            if probe.kind == "drive":
                code = await self.exec(["blkid", "-U" if probe.find_by == "uuid" else "-L", probe.ident or ""], sink.append)
                if code != 0 or not sink:
                    return TargetTest(ok=False, problem=Message(code="drive_not_found"))
                device = sink[-1].strip()
            dummy = Item(id="test", name="test", source="/media", target_id=probe.id, target_path="x", schedule="0 0 * * *")
            plan = self.plan_for_target(dummy, probe, str(cred))
            if plan.error:  # e.g. rsync flags the policy refuses: say so instead of failing with a 500
                return TargetTest(ok=False, device=device, problem=plan.error)
            argv = next(s.argv for s in plan.steps if s.role == "mount")
            Path(mp).mkdir(parents=True, exist_ok=True)  # mount needs an existing mount point
            if await self.exec([device if a == "{device}" else a for a in argv], sink.append) != 0:
                return TargetTest(ok=False, device=device, problem=Message(code="mount_failed", params={"target": probe.name}))
            mounted = True
            try:
                p = Path(mp) / ".homebackup-probe"
                p.unlink(missing_ok=True)  # a leftover, or a planted link: the link goes, not what it points to
                # O_EXCL: created here or not at all, never written through a link
                fd = os.open(p, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0), 0o600)
                try:
                    os.write(fd, b"ok")
                finally:
                    os.close(fd)
                p.unlink()
            except OSError:
                return TargetTest(ok=False, device=device, problem=Message(code="not_writable"))
            out: list[str] = []
            await self.exec(["df", "--output=avail", "-B1", mp], out.append)
            free = int(out[-1]) if out and out[-1].strip().isdigit() else None
            if t.id:
                self.last_free[t.id] = free
            return TargetTest(ok=True, device=device, free_bytes=free)

        umount = 0
        try:
            result = await probe_it()
        finally:
            if mounted:
                umount = await self.exec(["umount", mp], sink.append)
            if umount == 0:  # an empty folder now; never removed while something may still be mounted on it
                with contextlib.suppress(OSError):
                    Path(mp).rmdir()
            if t.password:
                self.cfg.delete_password(probe.id)
        if umount != 0 and result.problem is None:  # the first problem is the one reported, as in a run
            return TargetTest(ok=False, device=device,
                              problem=Message(code="umount_failed", params={"exit_code": umount}))
        return result

    async def _test_cloud(self, t: TargetIn) -> TargetTest:
        """List the target folder, write a probe object and delete it, with a config of its own that goes afterwards.
        A typed secret is used for this test only."""
        def failed(code: str) -> TargetTest:
            return TargetTest(ok=False, problem=Message(code=code))

        target = Target(**t.model_dump(exclude={"password"}))
        if e := cloud.target_error(target) or (cloud.secret_error(target, t.password) if t.password else None):
            return TargetTest(ok=False, problem=e)
        secret = t.password or self._stored_secret(target)
        if t.password and target.provider == "hetzner_storagebox":
            secret = await cloud.obscure(self.exec, t.password)
            if secret is None:
                return failed("cloud_secret_failed")
        if secret is None:
            return failed("cloud_secret_missing")
        folder = self.data_dir / "tmp" / f"test-{uuid.uuid4().hex[:6]}"
        folder.mkdir(mode=0o700, parents=True)
        try:
            try:
                cloud.write_config(target, secret, folder)
            except ValueError:  # a control character in a secret file edited by hand
                return failed("cloud_secret")
            root, probe = cloud.remote_path(target), cloud.remote_path(target, RCLONE_PROBE_FILE)
            async with asyncio.timeout(PROBE_SECONDS):
                for command, remote in (("lsf", root), ("touch", probe), ("deletefile", probe)):
                    argv = cloud.probe_argv(command, remote)
                    if e := rclone_error(argv, remote):
                        return TargetTest(ok=False, problem=e)
                    lines: list[str] = []
                    code = await self.exec(cloud.with_config(argv, folder), lines.append)
                    if code != 0:
                        return TargetTest(ok=False, problem=cloud.problem(target, lines, code))
            return TargetTest(ok=True)
        except TimeoutError:
            unreachable = Message(code="host_unreachable", params={"host": cloud.address(target)})
            return TargetTest(ok=False, problem=unreachable)
        finally:
            shutil.rmtree(folder, ignore_errors=True)

    def plan_for_target(self, item: Item, target: Target, cred: str) -> Plan:
        return build_plan(item, target, self.types, self.mount_root, cred)

    # --- source browser ------------------------------------------------------------------------
    def _resolve(self, path: str) -> Path:
        """Maps a visible source path to the real one; refuses anything outside the mapped source folders."""
        root = next((r for r in self.sources if path == r or path.startswith(r + "/")), None)
        if root is None or ".." in path.split("/"):
            raise BadPath(path)
        base = self.sources[root].resolve()
        real = (base / path[len(root):].lstrip("/")).resolve()
        if real != base and base not in real.parents:  # a symlink pointing out of the source folder
            raise BadPath(path)
        return real

    def list_source(self, path: str) -> list[tuple[str, str]]:
        """(name, kind) for the types, read-only; kind is dir, file or other. Raises OSError if it cannot be listed."""
        try:
            real = self._resolve(path)
        except BadPath as e:
            raise OSError(f"not a source path: {path}") from e
        with os.scandir(real) as it:
            return [(e.name, "dir" if e.is_dir(follow_symlinks=False)
                     else "file" if e.is_file(follow_symlinks=False) else "other") for e in it]

    def first_source_file(self, path: str, cap: int = 1000) -> bool:
        """Is there a non-hidden regular file below path? Looks at no more than `cap` entries (then: no)."""
        queue, seen = [self._resolve(path)], 0
        while queue:
            with os.scandir(queue.pop(0)) as it:
                for e in it:
                    seen += 1
                    if seen > cap:
                        return False
                    if e.name.startswith("."):
                        continue
                    if e.is_file(follow_symlinks=False):
                        return True
                    if e.is_dir(follow_symlinks=False):
                        queue.append(Path(e.path))
        return False

    def browse(self, path: str | None) -> Listing:
        """Read-only listing for the folder picker, limited to the mapped source folders."""
        if not path:
            return Listing(path=None, parent=None, entries=[Entry(name=p.strip("/"), path=p, dir=True)
                                                            for p, real in self.sources.items() if real.is_dir()])
        root = next((r for r in self.sources if path == r or path.startswith(r + "/")), None)
        real = self._resolve(path)
        if not real.is_dir():
            raise KeyError(path)
        entries = []
        with os.scandir(real) as it:
            for e in it:
                is_dir = e.is_dir(follow_symlinks=False)
                entries.append(Entry(name=e.name, path=f"{path.rstrip('/')}/{e.name}", dir=is_dir,
                                     size=None if is_dir else _size(e)))
        entries.sort(key=lambda e: (not e.dir, e.name.lower()))
        parent = None if path == root else path.rsplit("/", 1)[0] or None
        return Listing(path=path, parent=parent, entries=entries[:BROWSE_LIMIT], truncated=len(entries) > BROWSE_LIMIT)

    # --- runs and status -------------------------------------------------------------------------
    def status(self) -> Status:
        now = self.clock()
        attention = []
        for v in self.item_views():
            if not v.enabled or v.last_success is None or not croniter.is_valid(v.schedule):
                continue
            # overdue = the first scheduled run after the last good one is more than overdue_days late
            due = croniter(v.schedule, v.last_success).get_next(datetime)
            if (now - due).days >= self.settings.overdue_days:
                last = self.history.newest(v.id)  # exists: the last good run is finished and real
                attention.append(Attention(item_id=v.id, days_since_success=(now - v.last_success).days, last_run=last))
        r = self.runner
        return Status(now=now, time_zone=self.tz, queue=[i for i, trigger in r.queue if trigger != "restore"],
                      running=[r.progress] if r.current and r.progress else [], attention=attention)

    def backup_types(self) -> list[BackupType]:
        return [t.meta for t in self.types.values()]

    def _user_type(self, type_id: str):
        t = self.types.get(type_id)
        if t is None or t.meta.builtin or t.folder is None:
            raise KeyError(type_id)
        return t

    def type_source(self, type_id: str) -> dict:
        """The exact bytes a user type's approval covers, with their fingerprint; only those two files are ever served."""
        t = self._user_type(type_id)
        files = read_files(t.folder)
        return {"fingerprint": fingerprint(files),
                "files": {k: v.decode("utf-8", "replace") for k, v in files.items()}}

    def approve_type(self, type_id: str, fp: str) -> list[BackupType]:
        """Approve only if the folder still is what the user looked at; otherwise refuse and let the UI reload."""
        t = self._user_type(type_id)
        if fingerprint(read_files(t.folder)) != fp:
            raise Conflict("changed")
        self.approvals.approve(t.meta.id, fp)
        return self.refresh_types()

    def revoke_type(self, type_id: str) -> list[BackupType]:
        self._user_type(type_id)
        self.approvals.revoke(type_id)
        return self.refresh_types()

    def refresh_types(self) -> list[BackupType]:
        self.types = load_types(self.type_dirs, self.approvals.load())
        return self.backup_types()

    def scripts(self) -> list[str]:
        return self.list_scripts() or []

    # --- restore -------------------------------------------------------------------------------
    def start_restore(self, target_id: str, dry_run_id: str | None = None, item_ids: list[str] | None = None) -> str:
        """Queues a dry run of all that can be restored on the target, or with `dry_run_id` the restore of `item_ids`
        as that dry run found them. Returns the run id; raises Refused. Locked: of two presses only one gets through."""
        with self._starting_restore:
            target = self.targets[target_id]
            needs_dry_run = Refused(Message(code="restore_needs_dry_run"))
            dry = None
            if dry_run_id is not None:
                dry = self.history.get(dry_run_id)
                if (dry is None or (dry.kind, dry.trigger, dry.item_id) != ("restore", "dry_run", target_id)
                        or dry.status == "running"):
                    raise needs_dry_run
            if any(r.item_id == target_id for r in list(self.runner.restores.values())):
                raise Refused(Message(code="target_busy", params={"target": target.name}))
            if dry is None:
                rows = [r for r in restorable(self, target) if r.message is None]
            else:
                rows = [r for r in dry.restore if r.item_id in (item_ids or []) and r.status in ("success", "warning")]
                # a restore that was started from this dry run is a newer record: one dry run, at most one restore
                if self.history.newest_restore(target_id).id != dry_run_id or len(rows) != len(set(item_ids or [])):
                    raise needs_dry_run
                space = [x for r in rows for x in r.space]
                # each archive item's staging folder is removed before the next one's: only the largest counts
                largest = max((x for x in space if x.folder == "staging"), key=lambda x: x.need, default=None)
                if error := space_error([x for x in space if x.folder != "staging" or x is largest]):
                    raise Refused(error)
            if not rows:
                raise needs_dry_run
            # what the dry run found goes: a restore that is cancelled while it waits must not show items as restored
            found = {"status", "message", "create", "replace", "files", "bytes", "space", "copy_started"}
            now = self.clock()
            run = RunDetail(id=f"restore-{now:%Y%m%d%H%M%S}-{uuid.uuid4().hex[:4]}", item_id=target_id, kind="restore",
                            trigger="manual" if dry else "dry_run", status="running", started=now, dry_run_id=dry_run_id,
                            restore=[RestoreItem(**r.model_dump(exclude=found)) for r in rows])
            self.runner.request_restore(run)
            return run.id

    def half_restored(self, item: Item) -> str | None:
        """The folder that an unfinished restore of this item, or of one whose folder is the same, above or below it,
        left incomplete: a scheduled backup of it could delete the missing files from the target."""
        for i in sorted(self.items.values(), key=lambda i: i.id != item.id):  # its own restore first
            folder = self.history.unfinished_restore(i.id)
            if folder and (i.id == item.id or self._nested(folder, item.source)):
                return folder
        return None

    def _nested(self, a: str, b: str) -> bool:
        try:
            return related(self._resolve(a).parts, self._resolve(b).parts)
        except (BadPath, OSError, RuntimeError):  # a link that now leads outside, or in a circle: go by the names
            return under(a, b) or under(b, a)

    def hook_for(self, item: Item, result: str) -> str | None:
        """The item's hook for this result, else the Settings default; an empty item hook means none."""
        own = getattr(item.hooks, f"on_{result}")
        return (getattr(self.settings, f"hook_{result}") if own is None else own) or None


async def _true() -> bool:
    return True


def _size(e: os.DirEntry) -> int | None:
    try:
        return e.stat(follow_symlinks=False).st_size
    except OSError:
        return None


def _demo_restorable(store: Store):
    """What a restore looks for: each item's newest good run with the plan it ran, and its folder on the target."""
    for item in store.items.values():
        run = store.history.get(store.history.newest(item.id, good=True).id)
        run.steps = [StepResult(**st.model_dump(), exit_code=run.exit_code if st.argv[0] == "rsync" else 0)
                     for st in store.plan_for(item).steps]
        store.history.save(run)
        (store.mount_root / item.target_id / item.target_path).mkdir(parents=True, exist_ok=True)


def _demo_files(fs: Path):
    tree = {
        "homeassistant": ["configuration.yaml", "automations.yaml", "secrets.yaml", "custom_components/hacs/manifest.json",
                          "blueprints/automation/motion_light.yaml", ".storage/core.config_entries"],
        "backup": ["a1b2c3d4.tar", "e5f6a7b8.tar"],
        "media": ["music/Daft Punk/Discovery/01 One More Time.flac", "music/Nina Simone/Pastel Blues/01 Be My Husband.flac",
                  "immich/library/admin/2026/11/IMG_2214.HEIC", "immich/library/family/2026/10/PXL_20261031.jpg",
                  "immich/upload/.immich", "immich/backups/immich-db-backup-1731200000.sql.gz", "immich/profile/admin.jpg"],
        "share": ["documents/taxes-2025.pdf", "scans/receipt-0412.pdf"],
    }
    for root, files in tree.items():
        for f in files:
            p = fs / root / f
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text("demo " * (len(f) * 37))
