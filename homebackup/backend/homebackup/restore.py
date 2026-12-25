"""What a restore may put back, the plan that does it, and what the plan's dry run says. Nothing here writes."""

import os
import posixpath
import re
import shutil
import stat
from dataclasses import dataclass
from pathlib import Path

from .entities import slug
from .models import Item, Message, Plan, RestoreItem, RestoreSpace, Step, Target
from .overlap import Dest, footprint, related
from .plans import ARCHIVE_ID, _core_before, mountpoint
from .policy import restore_error, restore_tar_error, under
from .system import ALLOWED
from .typeload import BUILTIN_IDS

GIB = 1024**3
# rsync --out-format="%i %l %n", only what changes something: >f a file, cL a link, hf a hard link, cd a new folder
ENTRY = re.compile(rb"([>ch])([fLd])\S{9} (\d+) (.+)")
ESCAPED = re.compile(rb"\\#([0-3][0-7]{2})")  # rsync writes an unprintable byte, and a literal \#ddd, in octal
TRANSFERRED = re.compile(rb"Number of regular files transferred: ([\d,.]+)")
# tar -tv --numeric-owner: mode, owner/group, size (a device: major,minor), date, time, name
MEMBER = re.compile(rb"([-dlhcbps])[-rwxsStT]{9} \d+/\d+ +(\d+|\d+,\d+) \d+-\d\d-\d\d \d\d:\d\d(?::\d\d)? .+")


# --- what can be restored --------------------------------------------------------------------------------------------
def _copied(steps: list[Step]) -> tuple[str, str, str] | None:
    """What a backup's steps copied: archive or mirror, from which folder, to which folder on the target."""
    if verify := next((s for s in steps if s.role == "verify"), None):
        write = next(s.argv for s in steps if s.role == "archive")
        how, pair = "archive", (write[write.index("-C") + 1], posixpath.dirname(verify.argv[-1]))
    elif last := next((s for s in reversed(steps) if s.argv[:1] == ["rsync"]), None):
        if last.origin not in BUILTIN_IDS:  # the item had a user type then: its layout is not known
            return None
        how, pair = "mirror", last.argv[-2:]
    else:
        return None
    return how, *map(posixpath.normpath, pair)


def _overlap(store, item: Item, prints: dict[str, list[Dest]]) -> Message | None:
    """Another item that also writes where this mirror item is read back from: its files would be restored too."""
    # shortcut: two target definitions for one physical drive are not seen, upgrade when targets know their drive
    for other_id, theirs in prints.items():
        if other_id == item.id:
            continue
        other = store.items[other_id]
        for mine in prints[item.id]:
            for t in theirs:
                # an archive is one file in its folder: strictly above this item's folder it does no harm
                if related(mine.parts, t.parts) and not (other.compress and len(t.parts) < len(mine.parts)):
                    return Message(code="restore_overlap", params={"item": other.name, "path": "/" + "/".join(t.parts)})
    return None


def _refusal(store, item: Item, prints: dict[str, list[Dest]]) -> Message | None:
    if item.type not in BUILTIN_IDS:
        return Message(code="restore_by_hand", params={"type": item.type})
    good = store.history.newest(item.id, good=True)
    if good is None:
        return Message(code="restore_never_backed_up")
    if item.compress and store.archive_problem:
        return store.archive_problem
    plan = store.plan_for(item)  # refuses a source that resolves outside its root; a missing folder is fine
    if plan.error:
        return plan.error
    then = _copied(store.history.get(good.id).steps)
    if then is None or then != _copied(plan.steps):
        return Message(code="restore_item_changed")
    return None if item.compress else _overlap(store, item, prints)


def _notes(store, target: Target, item: Item) -> list[Message]:
    notes = []
    if under(item.source, "/homeassistant"):
        notes.append(Message(code="restore_note_ha"))
    if item.type == "immich":
        notes.append(Message(code="restore_note_immich"))
        if item.immich_mode != "full":
            notes.append(Message(code="restore_note_recent"))
    if "-o" not in flags(target, item.compress):
        notes.append(Message(code="restore_note_owners"))
    if not Path(*destination(store, item)).exists():
        notes.append(Message(code="restore_note_creates", params={"path": item.source}))
    if item.delete:  # its next scheduled run deletes on the target what is missing in the source
        notes.append(Message(code="restore_note_delete"))
    elif not item.compress:  # what the source lost since earlier backups is still on the target
        notes.append(Message(code="restore_note_old_files"))
    return notes


def restorable(store, target: Target) -> list[RestoreItem]:
    """Every item of the target, disabled ones too, in config order; `message` says why one cannot be restored.
    Mounts nothing."""
    items = [i for i in store.items.values() if i.target_id == target.id]
    prints = {i.id: footprint(store, i, target) for i in items}
    out = []
    for item in items:
        good = store.history.newest(item.id, good=True)
        refusal = _refusal(store, item, prints)
        out.append(RestoreItem(
            item_id=item.id, name=item.name, source=item.source, archive=item.compress, message=refusal,
            ticked=refusal is None and item.type != "immich" and not under(item.source, "/homeassistant"),
            backup_at=good.started if good else None, last_run=store.history.newest(item.id),
            notes=[] if refusal else _notes(store, target, item)))
    return out


# --- the plan --------------------------------------------------------------------------------------------------------
def flags(target: Target, compress: bool) -> list[str]:
    """The rsync flags of a restore, built here and never copied wholesale from the target."""
    own = target.rsync_flags.split()
    keeps = (any(f == "--archive" or re.fullmatch(r"-[^-]*a.*", f) for f in own)
             and not {"--no-perms", "--no-owner", "--no-group"} & set(own))
    out = ["-r", "-t", "-l", "--safe-links"]
    if keeps or compress:
        out += ["-p", "-o", "-g", "--numeric-ids", "--chmod=ug-s"]
    if compress:
        return [*out, "-H"]
    # without it nearly every file on FAT/exFAT would count as replaced
    return out + [f for f in own if f.startswith("--modify-window=")]


def destination(store, item: Item) -> tuple[Path, str]:
    """The real source root and the path below it ("" for the root itself). Raises BadPath."""
    real = store._resolve(item.source)
    root = next(p for r, p in store.sources.items() if under(item.source, r)).resolve()
    rel = real.relative_to(root).as_posix()
    return root, "" if rel == "." else rel


def paths(store, run_id: str, item: Item) -> tuple[Path, Path]:
    """The item's undo folder and staging folder. An item id is hand-editable, so it never becomes a path as it is."""
    name = slug(item.id)
    return store.cfg.path.parent / "restore-undo" / run_id / name, store.data_dir / "tmp" / run_id / name


def _item_steps(store, target: Target, item: Item, run_id: str,
                dry_run: bool) -> list[tuple[str, list[str], Message | None]]:
    """(role, argv, the policy's refusal) for each step of one item."""
    # target_path is hand-editable ("/", "./docs", "a//b"); the policy takes tidy paths only
    folder = posixpath.normpath(f"{mountpoint(store.mount_root, target)}/{item.target_path}")
    dest = posixpath.normpath(Path(*destination(store, item)).as_posix())
    undo, staging = (posixpath.normpath(p.as_posix()) for p in paths(store, run_id, item))
    steps = []

    def tar(role: str, *args: str):
        argv = ["tar", "--force-local", "--zstd", *args]
        steps.append((role, argv, restore_tar_error(argv, archive, staging)))

    def rsync(role: str, *args: str):
        argv = ["rsync", *flags(target, item.compress), *args, *leftovers, f"{src}/", f"{dest}/"]
        steps.append((role, argv, restore_error(argv, src, dest, undo)))

    src, leftovers = folder, []
    if item.compress:
        archive, src = posixpath.join(folder, f"{item.id}.tar.zst"), staging
        if dry_run:
            tar("list", "-t", "-v", "--numeric-owner", "-f", archive)
            return steps
        tar("extract", "-x", "--numeric-owner", "-f", archive, "-C", staging)
    elif ARCHIVE_ID.fullmatch(item.id):  # an archive left from when Compress was on
        leftovers = [f"--exclude=/{item.id}.tar.zst*"]
    rsync("compare", "--dry-run", "--out-format=%i %l %n", "--stats")
    if not dry_run:
        rsync("copy", "--info=progress2", "--outbuf=L", "--stats", "--backup", f"--backup-dir={undo}")
    return steps


def restore_plan(store, target: Target, items: list[Item], run_id: str, dry_run: bool) -> Plan:
    """The items must be ones `restorable` has no message for. The oldest backup goes first: with nested sources the
    newest one is written last."""
    mp = mountpoint(store.mount_root, target)
    steps = [Step(n=0, origin="core", role="mount" if s["argv"][0] == "mount" else None, **s)
             for s in _core_before(target, mp, str(store.cfg.cred_path(target.id)), read_only=True)]
    for item in sorted(items, key=lambda i: store.history.newest(i.id, good=True).started):
        for role, argv, error in _item_steps(store, target, item, run_id, dry_run):
            if error:
                return Plan(steps=[], programs=list(ALLOWED), error=error)
            code, params = "restore_copy" if role == "copy" else role, {"item": item.name}
            steps.append(Step(n=0, origin="core", role=role, item_id=item.id, argv=argv,
                              title=Message(code=f"step_{code}", params=params),
                              why=Message(code=f"why_{code}", params=params)))
    steps.append(Step(n=0, origin="core", role="umount", title=Message(code="step_umount"),
                      why=Message(code="why_umount"), argv=["umount", mp]))
    for n, step in enumerate(steps, 1):
        step.n = n
    return Plan(steps=steps, programs=list(ALLOWED))


# --- the dry run's output --------------------------------------------------------------------------------------------
@dataclass(frozen=True)
class Compare:
    create: int
    replace: int
    bytes: int  # of the files to copy
    old_bytes: int  # of the files they replace: what the undo folder will hold
    blocked: str | None  # a link in the destination that would be lost without an undo copy


def _lstat(path: bytes) -> os.stat_result | None:
    try:
        return os.lstat(path)
    except (FileNotFoundError, NotADirectoryError):
        return None


def read_compare(raw: Path, dest: str) -> Compare | None:
    """Reads the compare step's output against the files in `dest`; None = unknown, never a guess."""
    create = replace = size = old_size = files = 0
    blocked = total = None
    fresh: set[bytes] = set()  # folders that will be new: what is below them now (through a link) does not count
    try:
        with open(raw, "rb") as f:
            for line in f:
                line = line.removesuffix(b"\n")
                if m := TRANSFERRED.fullmatch(line):
                    total = int(re.sub(rb"[,.]", b"", m[1]))
                if not (m := ENTRY.fullmatch(line)):
                    continue
                name = ESCAPED.sub(lambda e: bytes([int(e[1], 8)]), m[4])
                if m[2] == b"d":
                    name = name.rstrip(b"/")
                path = os.fsencode(dest) + b"/" + name
                old = None if name.rpartition(b"/")[0] in fresh else _lstat(path)
                if old and stat.S_ISLNK(old.st_mode):
                    to = os.fsencode(os.readlink(path))
                    if to.startswith(b"/") or b".." in to.split(b"/"):
                        blocked = blocked or path.decode("utf-8", "replace")
                if m[2] == b"d":
                    if old and stat.S_ISDIR(old.st_mode):
                        continue
                    fresh.add(name)
                elif m[1] == b">":
                    files += 1
                    size += int(m[3])
                if old is None:
                    create += m[2] != b"d"  # a new folder is not counted, a file that makes way for one is replaced
                else:
                    replace += 1
                    old_size += old.st_size if stat.S_ISREG(old.st_mode) else 0
    except (OSError, ValueError):
        return None
    return Compare(create, replace, size, old_size, blocked) if total == files else None


def read_list(raw: Path) -> tuple[int, int] | None:
    """(files, bytes) of an archive from the list step's output; None = unknown."""
    files = size = 0
    try:
        with open(raw, "rb") as f:
            for line in f:
                if not (m := MEMBER.fullmatch(line.removesuffix(b"\n"))):
                    return None
                if m[1] in b"-h":
                    files += 1
                    size += int(m[2]) if m[1] == b"-" else 0
    except (OSError, ValueError):
        return None
    return files, size


# --- space -----------------------------------------------------------------------------------------------------------
def _measure(path: str) -> tuple[int, int]:
    """(file system, free bytes) of the folder, or of its nearest existing parent."""
    here = next(p for p in (Path(path), *Path(path).parents) if p.exists())
    return here.stat().st_dev, shutil.disk_usage(here).free


def spaces(store, dest: str, undo: str, staging: str | None, need: int, old_bytes: int,
           create: int) -> list[RestoreSpace]:
    """`need` bytes in `create` new files (for an archive: all its files) go to the destination and through staging."""
    need += create * 4096  # each new file rounds up to whole blocks
    # the undo folder needs its room on the destination's partition too: /share and /config are separate mounts of one
    # partition on HA OS, so rsync copies the old file there instead of moving it
    needs = [("destination", dest, need), ("undo", undo, old_bytes), ("staging", staging, need)]
    out = []
    for folder, path, wanted in needs:
        if path:
            fs, free = _measure(path)
            out.append(RestoreSpace(folder=folder, path=path, fs=fs, need=wanted, free=free))
    return out


def space_error(rows: list[RestoreSpace]) -> Message | None:
    """Folders on one file system share its free bytes, so their needs are summed, over all the items given."""
    for fs in dict.fromkeys(r.fs for r in rows):
        group = [r for r in rows if r.fs == fs]
        total, free = sum(r.need for r in group), min(r.free for r in group)
        wanted = total + max(GIB, total // 10)
        if total and free < wanted:
            return Message(code="restore_no_space", params={"path": group[0].path, "free": free, "min": wanted})
    return None
