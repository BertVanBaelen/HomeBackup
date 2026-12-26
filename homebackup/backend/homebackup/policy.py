"""What a type's steps may do. One policy for every type, built-in or not (design 6.6).

Guard rails against honest mistakes (including an AI's): rsync options are default-deny, rsync sources stay inside the
item's source, the source stays inside the folders HA maps, and types may only run rsync and find.
A restore writes the other way round, so it has its own, narrower rules (restore_error, restore_tar_error),
and so has rclone, which sends data to the Internet (rclone_error).
"""

import os
import posixpath
import re

from .models import Message

SOURCE_ROOTS = ("/homeassistant", "/backup", "/media", "/share")
TYPE_PROGRAMS = ("rsync", "find")
FIND_FORBIDDEN = {"-exec", "-execdir", "-ok", "-okdir", "-delete", "-fprint", "-fprint0", "-fprintf", "-fls"}

RSYNC_SHORT = set("artlpogDHAXnviuWxcqz")
RSYNC_FLAGS = {
    "archive", "recursive", "times", "links", "perms", "owner", "group", "hard-links", "acls", "xattrs", "dry-run",
    "verbose", "itemize-changes", "update", "whole-file", "one-file-system", "checksum", "compress", "quiet",
    "delete", "delete-before", "delete-during", "delete-after", "delete-delay", "delete-excluded",
    "ignore-missing-args", "ignore-existing", "size-only", "prune-empty-dirs", "relative", "from0", "stats",
    "mkpath", "numeric-ids", "no-motd",
}
RSYNC_NEGATABLE = {"archive", "recursive", "times", "links", "perms", "owner", "group", "hard-links", "acls", "xattrs",
                   "whole-file", "one-file-system", "checksum", "compress", "relative", "motd"}
RSYNC_VALUED = {"exclude", "include", "filter", "modify-window", "info", "outbuf", "bwlimit"}
RESTORE_FLAGS = {"-r", "-t", "-l", "-p", "-o", "-g", "-H", "--safe-links", "--numeric-ids", "--chmod=ug-s", "--dry-run",
                 "--out-format=%i %l %n", "--stats", "--info=progress2", "--outbuf=L", "--backup"}
RESTORE_ALWAYS = {"-r", "-t", "-l", "--safe-links"}
RESTORE_OWNERS = {"-p", "-o", "-g", "--numeric-ids", "--chmod"}  # all or none: -p without --chmod=ug-s keeps setuid
RESTORE_PATTERNS = re.compile(r"--modify-window=(?:-1|[0-9]{1,4})|--exclude=/[A-Za-z0-9_-]{1,64}\.tar\.zst\*")


def under(path: str, root: str) -> bool:
    p, r = posixpath.normpath(path), posixpath.normpath(root)
    return p == r or p.startswith(r.rstrip("/") + "/")


def source_ok(source: str) -> bool:
    return any(under(source, r) for r in SOURCE_ROOTS)


def find_error(argv: list[str], source: str) -> Message | None:
    """`find` may only look below the item's source and may never run, delete or write anything."""
    args = argv[1:]
    starts = []
    for a in args:
        if a.startswith("-") or a in ("(", ")", "!", ","):
            break
        starts.append(a)
    if not starts or not all(under(p, source) for p in starts):
        return Message(code="find_outside_source")
    bad = sorted((FIND_FORBIDDEN | {"-files0-from"}) & set(args))
    return Message(code="find_not_allowed", params={"option": bad[0]}) if bad else None


def _bad(option: str, target_flags: list[str], target: str, hint: str = "") -> Message:
    if option in target_flags:
        return Message(code="target_flags_not_allowed", params={"option": option, "target": target, "hint": hint})
    return Message(code="argv_not_allowed", params={"program": "rsync", "option": option, "hint": hint})


def _option_error(tok: str, nxt: str | None, flags: list[str], target: str) -> tuple[Message | None, bool]:
    """Judges one option token. Returns (error, consumed_next_word)."""
    if tok.startswith("--"):
        name, eq, _ = tok[2:].partition("=")
        if name == "files-from" and not eq:
            return (None, True) if nxt and nxt.startswith("{file:") else (_bad(tok, flags, target, "files_from"), False)
        if name in RSYNC_VALUED:
            if not eq:
                return _bad(tok, flags, target, "equals"), False
            rule = tok.split("=", 1)[1].lstrip()
            if name == "filter" and rule.startswith((".", ":", "merge", "dir-merge")):
                return _bad(tok, flags, target, "filter_file"), False  # a rule that reads another file
            return None, False
        if eq or name == "":
            return _bad(tok, flags, target), False
        if name in RSYNC_FLAGS or (name.startswith("no-") and name[3:] in RSYNC_NEGATABLE):
            return None, False
        return _bad(tok, flags, target), False
    bad = next((c for c in tok[1:] if c not in RSYNC_SHORT), None)
    return (_bad(f"-{bad}", flags, target), False) if bad else (None, False)


def rsync_error(argv: list[str], source: str, mount: str, target_flags: str, target: str) -> Message | None:
    """Options are an allow-list (valued long options use `=`; `--files-from {file:name}` is the one two-word option);
    sources are the item's source or below; the target is never a source; nothing looks like host:path."""
    flags = target_flags.split()
    operands: list[str] = []
    i = 1
    while i < len(argv):
        tok = argv[i]
        if tok.startswith("-") and tok != "-":
            err, consumed = _option_error(tok, argv[i + 1] if i + 1 < len(argv) else None, flags, target)
            if err:
                return err
            i += 2 if consumed else 1
            continue
        operands.append(tok)
        i += 1
    if len(operands) < 2:
        return Message(code="rsync_operands")
    *sources, _dest = operands
    for s in sources:
        if under(s, mount):
            return Message(code="rsync_target_as_source", params={"path": s})
        if ":" in s.split("/", 1)[0] or not s.startswith("/") or not under(s, source):
            return Message(code="rsync_source_outside_item", params={"path": s})
    return None


TAR_FLAGS = {"--force-local", "--zstd", "--totals", "--numeric-owner", "--one-file-system", "-c", "-t"}
TAR_CREATE_ONLY = {"--totals", "--numeric-owner", "--one-file-system"}


def tar_error(argv: list[str], source: str, mount: str) -> Message | None:
    """Exact tokens only (tar accepts abbreviations and bundles, so no prefix matching): write the source as one stream
    to stdout, or list one file below the mount."""
    if argv[:1] != ["tar"]:
        return Message(code="program_not_allowed", params={"program": argv[0] if argv else ""})
    seen: set[str] = set()
    files: list[str | None] = []
    dirs: list[str | None] = []
    operands: list[str] = []
    i = 1
    while i < len(argv):
        tok = argv[i]
        if tok in ("-f", "-C"):
            (files if tok == "-f" else dirs).append(argv[i + 1] if i + 1 < len(argv) else None)
            i += 2
            continue
        if tok in TAR_FLAGS or (tok.startswith("--exclude=") and tok != "--exclude="):
            seen.add(tok.partition("=")[0])
        elif tok.startswith("-"):
            return Message(code="argv_not_allowed", params={"program": "tar", "option": tok, "hint": ""})
        else:
            operands.append(tok if dirs else "")  # -C is positional: an operand before it is read from the cwd
        i += 1

    def shape(reason: str) -> Message:
        return Message(code="tar_shape", params={"reason": reason})

    if "--force-local" not in seen:
        return shape("force-local")
    if "--zstd" not in seen:
        return shape("zstd")
    if ("-c" in seen) == ("-t" in seen):
        return shape("mode")
    if len(files) != 1:
        return shape("file")
    f = files[0]
    if "-c" in seen:
        if f != "-":
            return shape("file")
        if [posixpath.normpath(d or "") for d in dirs] != [posixpath.normpath(source)]:
            return shape("directory")
        return None if operands == ["."] else shape("operands")
    if seen & (TAR_CREATE_ONLY | {"--exclude"}):
        return shape("mode")
    if not (f and f.startswith("/") and ":" not in f and under(f, mount)) or under(mount, f):
        return shape("file")  # absolute, strictly below the mount, never host:path
    if dirs:
        return shape("directory")
    return shape("operands") if operands else None


def _path_ok(path: str) -> bool:
    """Absolute, tidy, not the root and not `//x`: a caller's mistake must never become `/` or another machine."""
    if os.name == "nt" and re.match(r"[A-Za-z]:/", path):  # the Windows demo and tests; Linux rsync reads "C:" as a host
        path = path[2:]
    return path.startswith("/") and path != "/" and not path.startswith("//") and posixpath.normpath(path) == path


def restore_error(argv: list[str], source: str, dest: str, undo: str) -> Message | None:
    """The rsync of a restore, default-deny with exact tokens: from `source/` to `dest/` only, and either a dry run or a
    copy that keeps every replaced file in `undo`."""
    if argv[:1] != ["rsync"]:
        return Message(code="program_not_allowed", params={"program": argv[0] if argv else ""})
    seen: set[str] = set()
    operands: list[str] = []
    for tok in argv[1:]:
        if not tok.startswith("-"):
            operands.append(tok)
        elif tok in RESTORE_FLAGS or tok == f"--backup-dir={undo}" or RESTORE_PATTERNS.fullmatch(tok):
            seen.add(tok.partition("=")[0])
        else:
            return Message(code="argv_not_allowed", params={"program": "rsync", "option": tok, "hint": ""})

    def shape(reason: str) -> Message:
        return Message(code="restore_shape", params={"reason": reason})

    if not all(map(_path_ok, (source, dest, undo))):
        return shape("path")
    if not RESTORE_ALWAYS <= seen:
        return shape("flags")
    if seen & RESTORE_OWNERS and not RESTORE_OWNERS <= seen:
        return shape("owners")
    if ("--dry-run" in seen) == ("--backup" in seen):
        return shape("mode")
    if ("--backup" in seen) != ("--backup-dir" in seen):
        return shape("backup-dir")
    return None if operands == [f"{source}/", f"{dest}/"] else shape("operands")


def restore_tar_error(argv: list[str], archive: str, staging: str) -> Message | None:
    """The two tar reads of a restore and nothing else: list the archive, or extract it into the staging folder."""
    if not (_path_ok(archive) and _path_ok(staging)):
        return Message(code="restore_shape", params={"reason": "path"})
    read = ["tar", "--force-local", "--zstd"]
    allowed = ([*read, "-t", "-v", "--numeric-owner", "-f", archive],
               [*read, "-x", "--numeric-owner", "-f", archive, "-C", staging])
    return None if argv in allowed else Message(code="restore_shape", params={"reason": "tar"})


TEXT = r"[^\x00-\x1f\x7f-\x9f\ud800-\udfff]+"  # any text without control characters or half characters (not UTF-8)
RCLONE_REMOTE = "hb"  # the one section of the generated config
RCLONE_CONFIG = "--config={rclone_config}"  # the runner fills in the path (cloud.with_config)
RCLONE_PROBE_FILE = ".homebackup-probe"
RCLONE_COPY = {RCLONE_CONFIG, "--use-json-log", "--stats=1s", "--stats-log-level=NOTICE", "--contimeout=10s",
               "--timeout=60s", "--low-level-retries=3"}
# a name of our own for an upload that is not finished: a user's own `x.partial` is an ordinary file
RCLONE_PARTIAL, RCLONE_NO_PARTIALS = "--partial-suffix=.hb-partial", "--exclude=*.hb-partial"
RCLONE_BACKUP = RCLONE_COPY | {"--local-no-check-updated", "--cutoff-mode=soft", RCLONE_PARTIAL}  # and one RCLONE_BUDGET
RCLONE_BUDGET = re.compile(r"--max-duration=([1-9][0-9]?|1[0-5][0-9]|16[0-8])h")  # 1 to 168 hours
RCLONE_FETCH = RCLONE_COPY | {"--no-update-dir-modtime", RCLONE_NO_PARTIALS}  # and --compare-dest=<source>/
RCLONE_PROBE = {RCLONE_CONFIG, "--use-json-log", "--contimeout=10s", "--retries=1", "--low-level-retries=1"}
RCLONE_OPTIONS = RCLONE_BACKUP | RCLONE_FETCH | RCLONE_PROBE | {"--dry-run"}


def _remote_ok(remote: str, depth: int) -> bool:
    """`hb:` and at least `depth` plain segments: no other remote, connection string, local path or way up."""
    name, _, path = remote.partition(":")
    parts = path.split("/")
    return name == RCLONE_REMOTE and len(parts) >= depth and all(
        s not in (".", "..") and re.fullmatch(TEXT, s) for s in parts)


def rclone_error(argv: list[str], remote: str, source: str | None = None, staging: str | None = None) -> Message | None:
    """Exact tokens only, each exactly once (rclone reads options anywhere, also after the operands). With `source`:
    copy it to `remote`. With `source` and `staging`: copy `remote` to `staging`, except what `source` already has.
    With neither: Test target lists `remote`, or writes or deletes the probe file that `remote` names."""
    if argv[:1] != ["rclone"]:
        return Message(code="program_not_allowed", params={"program": argv[0] if argv else ""})
    # the slash: rclone strips blanks from the end of the value, so "/share/docs " would become its neighbour "/share/docs"
    compare = None if source is None else f"--compare-dest={source}/"
    options: list[str] = []
    operands: list[str] = []
    for tok in argv[1:]:
        if not tok.startswith("-"):
            operands.append(tok)
        elif tok in RCLONE_OPTIONS or tok == compare:
            options.append(tok)
        elif RCLONE_BUDGET.fullmatch(tok):
            options.append("--max-duration")
        else:
            return Message(code="argv_not_allowed", params={"program": "rclone", "option": tok, "hint": ""})

    def shape(reason: str) -> Message:
        return Message(code="rclone_shape", params={"reason": reason})

    command = argv[1] if len(argv) > 1 else ""
    probe = source is None and staging is None
    if command not in (("lsf", "touch", "deletefile") if probe else ("copy",)):
        return shape("command")
    if not probe and "--dry-run" in options:
        options.remove("--dry-run")  # once: a second one is refused below
    if probe:
        needed, paths = RCLONE_PROBE, [remote]
    elif staging is None:
        needed, paths = RCLONE_BACKUP | {"--max-duration"}, [source, remote]
    else:
        needed, paths = RCLONE_FETCH | {compare}, [remote, staging]
    if len(options) != len(needed) or set(options) != needed:
        return shape("options")
    if not _remote_ok(remote, 1 if command == "lsf" else 2):
        # never a whole bucket; a base folder of several segments is not recognised here: plans.item_error wants a prefix
        return shape("remote")
    if command in ("touch", "deletefile") and not remote.endswith(f"/{RCLONE_PROBE_FILE}"):
        return shape("remote")
    if not probe and not _path_ok(source):
        return shape("path")
    if staging is None:
        if not probe and not source_ok(source):  # never /data or /config, whatever the caller says
            return shape("path")
    elif not _path_ok(staging) or source_ok(staging) or under(staging, source) or under(source, staging):
        return shape("path")  # rclone follows a folder link in its destination: it never writes into a source
    return None if operands == [command, *paths] else shape("operands")
