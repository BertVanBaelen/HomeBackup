"""What a type's steps may do. One policy for every type, built-in or not (design 6.6).

Guard rails against honest mistakes (including an AI's): rsync options are default-deny, rsync sources stay inside the
item's source, the source stays inside the folders HA maps read-only, and types may only run rsync and find.
"""

import posixpath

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
