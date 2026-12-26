import re
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field, field_validator, model_validator

from . import ha

Result = Literal["success", "warning", "failure", "running"]
Trigger = Literal["scheduled", "manual", "dry_run"]


def _script_or_empty(v: str | None) -> str | None:
    if v and not re.fullmatch(ha.SCRIPT_ID, v):
        raise ValueError("must be a Home Assistant script (script.<name>)")
    return v


class Hooks(BaseModel):
    # None = use the default from Settings, "" = no hook
    on_success: str | None = None
    on_warning: str | None = None
    on_failure: str | None = None

    _scripts = field_validator("on_success", "on_warning", "on_failure")(_script_or_empty)


class Message(BaseModel):
    """Language-neutral message: the UI translates `code` and fills in `params`."""
    code: str
    params: dict[str, str | int] = {}


class Ack(BaseModel):
    """The user agreed that this item's `source` goes to `where`; `at` None = pending: the item is older than the
    question."""
    target_id: str
    source: str
    where: str
    at: datetime | None = None


class Item(BaseModel):
    id: str = ""  # assigned by the server on create
    name: str = Field(min_length=1, max_length=64)
    enabled: bool = True
    type: str = "rsync"  # a loaded backup type id
    source: str = Field(pattern=r"^/")
    target_id: str
    target_path: str = Field(min_length=1)
    immich_mode: Literal["recent", "full"] | None = None
    window: int | None = None
    window_unit: Literal["months", "days"] | None = None
    include_thumbs: bool = False
    delete: bool = False
    compress: bool = False  # store the source as one tar.zst archive instead of mirroring it (rsync only)
    schedule: str
    hooks: Hooks = Hooks()
    ack: Ack | None = None  # set by the server only: a value in a request body is ignored

    @field_validator("target_path")
    @classmethod
    def stays_inside_target(cls, v: str) -> str:
        if ".." in v.replace("\\", "/").split("/"):
            raise ValueError("may not contain '..'")
        return v


class RunSummary(BaseModel):
    id: str
    item_id: str  # a restore: the target's id
    kind: Literal["backup", "restore"] = "backup"
    trigger: Trigger
    status: Result
    started: datetime
    ended: datetime | None = None
    files: int | None = None
    bytes: int | None = None  # a compressed run: the archive's size
    source_bytes: int | None = None  # a compressed run: the uncompressed tar stream, as tar reports it
    stored_bytes: int | None = None  # what this run left on the target: the archive's size, or rsync's total file size
    deleted: int | None = None
    exit_code: int | None = None
    message: Message | None = None


class Capture(BaseModel):
    """A `find` step whose stdout becomes a validated file list for a later rsync `--files-from {file:name}`."""
    name: str = Field(pattern=r"^\w+$")
    root: str  # every listed path must be below it; must equal the item's source


class Step(BaseModel):
    n: int
    origin: str  # "core" or the type id
    # core steps the runner and Test target look for; set by core only. sweep and replace run inside the runner (no argv)
    role: Literal["mount", "umount", "fstype", "sweep", "archive", "verify", "replace",
                  "compare", "list", "extract", "copy", "fetch"] | None = None
    item_id: str | None = None  # a restore's steps: the item this one is for
    title: Message
    why: Message | None = None
    argv: list[str] = []  # empty = no command (skipped step)
    skipped: bool = False
    capture: Capture | None = None
    # deleting steps: the type's preflight runs again right before them; these note codes also stop the run
    guard: list[str] | None = None


class StepResult(Step):
    exit_code: int | None = None
    duration_s: float | None = None
    output: list[str] = []  # last lines


class RestoreSpace(BaseModel):
    """What a restore of one item needs in one folder; `fs` tells which folders share their free bytes."""
    folder: Literal["destination", "undo", "staging"]
    path: str
    fs: int
    need: int
    free: int


class RestoreItem(BaseModel):
    """One item of a restore or its dry run, with what was found for it."""
    item_id: str
    name: str
    source: str
    archive: bool
    ticked: bool
    backup_at: datetime | None = None
    last_run: RunSummary | None = None
    notes: list[Message] = []
    message: Message | None = None  # why it cannot be restored, or its warning or failure
    status: Result | None = None
    create: int | None = None
    replace: int | None = None
    files: int | None = None
    bytes: int | None = None
    space: list[RestoreSpace] = []
    copy_started: bool = False  # its source may have changed


class RunDetail(RunSummary):
    steps: list[StepResult] = []
    # a restore only
    restore: list[RestoreItem] = []
    dry_run_id: str | None = None
    undo: str | None = None  # the folder that holds the replaced files
    undo_bytes: int | None = None


class LogLine(BaseModel):
    t: datetime
    level: Literal["INFO", "CMD", "WARN", "ERROR"]
    msg: str


class Check(BaseModel):
    level: Literal["ok", "warning", "error"]
    message: Message


class Leaving(BaseModel):
    """Data that leaves the network (leaving.look); `needed` keeps the schedule from starting the item."""
    where: str
    warnings: list[Check]  # strongest first
    state: Literal["note", "acknowledged", "pending", "needed"]
    at: datetime | None = None  # when it was acknowledged


class Plan(BaseModel):
    steps: list[Step]
    programs: list[str]
    error: Message | None = None
    notes: list[Check] = []  # findings that do not stop the plan: type notes, preflight errors, overlap
    leaving: Leaving | None = None  # for the preview's banner


class Folder(BaseModel):
    path: str
    tag: Literal["full", "window", "skipped"]


class ItemCheck(BaseModel):
    checks: list[Check]
    schedule_valid: bool
    next_runs: list[datetime]
    folders: list[Folder]
    leaving: Leaving | None = None


class Stored(BaseModel):
    """What the item's newest good run left on the target, as that run saw it (not read from the target again)."""
    kind: Literal["archive", "synced"]
    bytes: int
    source_bytes: int | None = None  # an archive: the uncompressed size, for the percentage
    at: datetime


class ItemView(Item):
    next_run: datetime | None
    last_run: RunSummary | None
    recent: list[Result]  # oldest first, at most 14
    last_success: datetime | None
    stored: Stored | None = None
    leaving: Leaving | None = None


class Progress(BaseModel):
    run_id: str
    percent: float
    bytes_done: int
    bytes_total: int
    speed: int  # bytes per second
    eta_s: int


class Attention(BaseModel):
    item_id: str
    days_since_success: int
    last_run: RunSummary


class Status(BaseModel):
    now: datetime  # server clock; the UI computes Today/Tomorrow from this, not the browser clock
    time_zone: str
    queue: list[str]  # item ids waiting, first runs next
    running: list[Progress]
    attention: list[Attention]


class TargetStatus(BaseModel):
    ok: bool
    problem: Message | None = None
    device: str | None = None
    free_bytes: int | None = None


class Target(BaseModel):
    id: str = ""  # assigned by the server on create
    name: str = Field(min_length=1, max_length=64)
    kind: Literal["drive", "share", "cloud"]
    filesystem: str | None = None  # drive: exfat|ext4|ntfs|vfat|auto
    find_by: Literal["uuid", "label"] | None = None
    ident: str | None = None
    protocol: Literal["smb", "nfs"] | None = None
    host: str | None = None
    share: str | None = None
    username: str | None = None  # cloudflare: the access key id
    mount_options: str = ""
    rsync_flags: str = ""
    min_free_bytes: int = Field(0, ge=0)
    # cloud only; a storage box also uses host and username
    provider: Literal["cloudflare", "hetzner_storagebox"] | None = None
    account_id: str | None = None
    jurisdiction: Literal["default", "eu", "fedramp"] | None = None  # None = default
    bucket: str | None = None
    host_key: str | None = None
    folder: str | None = None
    budget_hours: int | None = Field(None, ge=1, le=168)  # None = 6

    @model_validator(mode="after")
    def mounted_targets_need_their_mount_fields(self):
        if self.kind != "cloud":
            for name in ("rsync_flags", "min_free_bytes"):
                if name not in self.model_fields_set:
                    raise ValueError(f"{name} is required")
        return self


class TargetIn(Target):
    password: str | None = None  # write-only: stored in /data/secrets, never returned


class TargetView(Target):
    password_set: bool
    status: TargetStatus
    used_by: list[str]  # item ids


class TargetTest(BaseModel):
    ok: bool
    problem: Message | None = None
    device: str | None = None
    free_bytes: int | None = None


class Device(BaseModel):
    device: str
    uuid: str | None = None
    label: str | None = None
    filesystem: str | None = None


class Settings(BaseModel):
    hook_success: str | None = None
    hook_warning: str | None = None
    hook_failure: str | None = None
    _scripts = field_validator("hook_success", "hook_warning", "hook_failure")(_script_or_empty)
    overdue_days: int = Field(7, ge=1)
    keep_runs: int = Field(30, ge=1)
    keep_days: int = Field(90, ge=1)
    language: Literal["auto", "en", "nl"] = "auto"  # auto = follow HA
    time_zone: str = "UTC"  # read-only: always HA's time zone
    log_level: Literal["info", "warning", "debug"] = "info"


class ConfigStatus(BaseModel):
    path: str
    valid: bool
    items: int
    targets: int
    error: str | None = None
    message: Message | None = None  # the error's translatable reason, when it has one (config_newer)


class BackupType(BaseModel):
    id: str
    name: str
    version: str = "1"
    description: str = ""
    builtin: bool = True
    state: Literal["ok", "error", "needs_approval"] = "ok"
    error: Message | None = None  # why a type is not usable; detail is raw technical text
    fingerprint: str | None = None  # user types: sha256 of type.json + plan.py, what the admin approves
    approved: bool | None = None  # user types only


class Entry(BaseModel):
    name: str
    path: str  # as the add-on sees it, e.g. /media/music
    dir: bool
    size: int | None = None  # files only


class Listing(BaseModel):
    path: str | None  # None = the list of source roots
    parent: str | None
    entries: list[Entry]
    truncated: bool = False
