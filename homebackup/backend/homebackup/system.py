"""Talking to the host: allow-listed commands (never through a shell) and parsers for their output."""

import asyncio
import contextlib
import json
import os
import re
from collections.abc import Callable
from pathlib import Path
from typing import Protocol

from .models import Device

# tar: core only (policy.TYPE_PROGRAMS)
ALLOWED = ("mount", "umount", "blkid", "df", "rsync", "find", "tar", "rclone")


class NotAllowed(Exception):
    pass


class Exec(Protocol):
    async def __call__(self, argv: list[str], on_line: Callable[[str], None],
                       stdout_to: str | int | None = None, stdin: bytes | None = None) -> int: ...


def check_argv(argv: list[str]):
    if not argv or argv[0] not in ALLOWED:
        raise NotAllowed(argv[0] if argv else "")


def _create_exclusive(path: str) -> int:
    """A new file, mode 0600; an existing file or link at `path` is FileExistsError (never truncated or followed)."""
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
    return os.open(path, flags, 0o600)


async def real_exec(argv: list[str], on_line: Callable[[str], None], stdout_to: str | int | None = None,
                    stdin: bytes | None = None) -> int:
    """Runs one allow-listed program; cancelling the awaiting task terminates it.

    With `stdout_to` the program's stdout goes, as raw bytes (e.g. `find -print0`), to that open fd (left open
    for the caller) or to a new file created at that path, and only stderr is read line by line.
    `stdin` is written to the program's stdin, which is then closed."""
    check_argv(argv)
    if argv[0] == "rclone":
        # reads settings from RCLONE_* and proxies from the environment: it gets none of ours, SUPERVISOR_TOKEN included
        env = {"PATH": os.environ.get("PATH", os.defpath), "HOME": "/nonexistent"}
        child_in = asyncio.subprocess.DEVNULL  # never waits at a prompt
    else:
        env = {k: v for k, v in os.environ.items() if k != "TAR_OPTIONS"}  # GNU tar would read options from it
        child_in = None
    if stdin is not None:
        child_in = asyncio.subprocess.PIPE
    if stdout_to is not None:
        out = stdout_to if isinstance(stdout_to, int) else _create_exclusive(stdout_to)
        try:
            proc = await asyncio.create_subprocess_exec(
                *argv, stdin=child_in, stdout=out, stderr=asyncio.subprocess.PIPE, env=env)
        finally:
            if not isinstance(stdout_to, int):
                os.close(out)  # the child holds its own copy
        stream = proc.stderr
    else:
        proc = await asyncio.create_subprocess_exec(
            *argv, stdin=child_in, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT, env=env)
        stream = proc.stdout
    if stdin is not None:
        with contextlib.suppress(BrokenPipeError):  # it ended without reading: its exit code tells
            proc.stdin.write(stdin)
            proc.stdin.close()
    return await _pump(proc, stream, on_line)


async def _pump(proc: asyncio.subprocess.Process, stream, on_line: Callable[[str], None]) -> int:
    try:
        assert stream
        buf = b""
        while chunk := await stream.read(4096):
            # rsync --info=progress2 ends progress updates with \r, not \n
            buf += chunk
            *lines, buf = re.split(rb"[\r\n]", buf)
            for raw in lines:
                if raw.strip():
                    on_line(raw.decode(errors="replace"))
        if buf.strip():
            on_line(buf.decode(errors="replace"))
        return await proc.wait()
    except asyncio.CancelledError:
        proc.terminate()
        try:
            await asyncio.wait_for(proc.wait(), 10)
        except TimeoutError:
            proc.kill()
        raise


# --- parsers -----------------------------------------------------------------------------

def parse_blkid_export(text: str) -> list[Device]:
    """`blkid -o export`: KEY=value blocks separated by blank lines."""
    devices = []
    for block in re.split(r"\n\s*\n", text.strip()):
        kv = dict(line.split("=", 1) for line in block.splitlines() if "=" in line)
        if "DEVNAME" in kv:
            devices.append(Device(device=kv["DEVNAME"], uuid=kv.get("UUID"), label=kv.get("LABEL"),
                                  filesystem=kv.get("TYPE")))
    return devices


_UNITS = {"": 1, "B": 1, "K": 1024, "M": 1024**2, "G": 1024**3, "T": 1024**4}
PROGRESS = re.compile(r"^\s*([\d,.]+)\s+(\d+)%\s+([\d.]+)([KMGT]?)B/s\s+(\d+):(\d+):(\d+)")


def parse_progress(line: str) -> tuple[int, float, int, int] | None:
    """`--info=progress2` line -> (bytes done, percent, bytes/s, eta seconds)."""
    m = PROGRESS.match(line)
    if not m:
        return None
    done = int(m[1].replace(",", "").replace(".", ""))
    speed = int(float(m[3]) * _UNITS[m[4]])
    return done, float(m[2]), speed, int(m[5]) * 3600 + int(m[6]) * 60 + int(m[7])


def parse_stats(lines: list[str]) -> dict[str, int]:
    """Counts from `rsync --stats`; `total` is "Total file size" (everything rsync looked at), not what it moved."""
    want = {"files": r"Number of regular files transferred: ([\d,.]+)",
            "bytes": r"Total transferred file size: ([\d,.]+)",
            "total": r"Total file size: ([\d,.]+)",
            "deleted": r"Number of deleted files: ([\d,.]+)"}
    out = {}
    for key, rx in want.items():
        for line in lines:
            if m := re.search(rx, line):
                out[key] = int(re.sub(r"[,.]", "", m[1]))
    return out


def rclone_line(line: str) -> tuple[dict | None, dict | None, str, str]:
    """One `--use-json-log` line -> (statistics, skipped object, "INFO" or "ERROR", text)."""
    try:
        entry = json.loads(line)
    except ValueError:
        entry = None
    if not isinstance(entry, dict):
        return None, None, "INFO", line
    msg = entry.get("msg", "")
    return (entry.get("stats"), entry if "skipped" in entry else None,
            "ERROR" if entry.get("level") in ("error", "critical") else "INFO",
            f"{entry['object']}: {msg}" if "object" in entry else msg)


def rclone_stats(lines: list[str]) -> dict[str, int]:
    """Counts from the last statistics line of an rclone run; {} when it printed none."""
    for line in reversed(lines):
        if stats := rclone_line(line)[0]:
            return {"files": stats.get("transfers", 0), "bytes": stats.get("bytes", 0),
                    "listed": stats.get("listed", 0)}
    return {}


async def port_open(host: str, port: int, timeout: float = 2) -> bool:
    try:
        _, w = await asyncio.wait_for(asyncio.open_connection(host, port), timeout)
        w.close()
        return True
    except (OSError, TimeoutError):
        return False


# --- demo / test executor ------------------------------------------------------------------

def _write_out(stdout_to: str | int | None, data: bytes):
    """What a program would print to `stdout_to`: an open fd (left open) or a new file at that path."""
    if stdout_to is None:
        return
    fd = stdout_to if isinstance(stdout_to, int) else _create_exclusive(stdout_to)
    try:
        os.write(fd, data)
    finally:
        if not isinstance(stdout_to, int):
            os.close(fd)


class FakeExec:
    """Simulates the allow-listed programs, for demo mode and tests (no root, no Linux needed)."""

    def __init__(self, devices: list[Device], free: int = 412 * 1024**3, rsync_seconds: float = 0,
                 rsync_bytes: int = 6 * 1024**3, exit_codes: dict[str, int] | None = None):
        self.devices, self.free = devices, free
        self.rsync_seconds, self.rsync_bytes = rsync_seconds, rsync_bytes
        self.rsync_total = 4 * rsync_bytes  # "Total file size": every file in the transfer, not just the ones moved
        self.exit_codes = exit_codes or {}
        self.calls: list[list[str]] = []
        # tests: called with every argv before it is simulated; an int return value is the exit code
        self.on_call: Callable[[list[str]], int | None] | None = None
        self.find_output: list[bytes] | None = None  # what `find` lists; None = a believable sample

    async def __call__(self, argv: list[str], on_line: Callable[[str], None],
                       stdout_to: str | int | None = None, stdin: bytes | None = None) -> int:
        check_argv(argv)
        self.calls.append(argv)
        prog = argv[0]
        forced = self.on_call(argv) if self.on_call else None
        if prog == "find":
            root = argv[1].rstrip("/").encode()
            files = self.find_output if self.find_output is not None else [
                root + b"/library/admin/2026/11/IMG_2214.HEIC", root + b"/upload/family/2026/10/PXL_20261031.jpg"]
            _write_out(stdout_to, b"".join(p + b"\0" for p in files))
            return self.exit_codes.get("find", 0) if forced is None else forced
        if prog == "tar" and "-c" in argv:  # like real tar: the output exists whatever the exit code
            _write_out(stdout_to, b"FAKE-TAR-ZST")
            on_line("Total bytes written: 10240 (10KiB, 1MiB/s)")
            return self.exit_codes.get("tar", 0) if forced is None else forced
        # a restore's programs, consistent with each other: one small file, new in the source
        if argv[:2] == ["rclone", "copy"] and any(a.startswith("--compare-dest=") for a in argv):
            code = self.exit_codes.get("rclone", 0) if forced is None else forced
            if "--dry-run" in argv:
                on_line(json.dumps({"level": "notice", "msg": "Skipped copy as --dry-run is set (size 8)",
                                    "skipped": "copy", "size": 8, "object": "restored.txt"}))
            elif code == 0:
                (Path(argv[3]) / "restored.txt").write_bytes(b"restored")
            on_line(json.dumps({"level": "notice", "msg": "\nTransferred: ...", "stats": {
                "bytes": 8, "totalBytes": 8, "transfers": 1, "listed": 1, "speed": 0, "eta": 0}}))
            return code
        if prog == "rsync" and any(a.startswith("--backup-dir=") for a in argv):  # its copy: done at once
            on_line("Number of regular files transferred: 1")
            on_line("Total transferred file size: 8 bytes")
            return self.exit_codes.get("rsync", 0) if forced is None else forced
        if prog == "tar" and "-x" in argv:
            (Path(argv[argv.index("-C") + 1]) / "restored.txt").write_bytes(b"restored")
        if prog == "tar" and "-t" in argv and "-v" in argv:
            _write_out(stdout_to, b"drwxr-xr-x 0/0               0 2026-12-23 10:00 ./\n"
                                  b"-rw-r--r-- 0/0               8 2026-12-23 10:00 ./restored.txt\n")
        if prog == "rsync" and any(a.startswith("--out-format=") for a in argv):
            _write_out(stdout_to, b">f+++++++++ 8 restored.txt\n\nNumber of regular files transferred: 1\n"
                                  b"Total file size: 8 bytes\nTotal transferred file size: 8 bytes\n")
            return self.exit_codes.get("rsync", 0) if forced is None else forced
        if forced is not None:
            return forced
        if prog in self.exit_codes:
            return self.exit_codes[prog]
        if prog == "tar":
            if argv[1:] == ["--version"]:
                on_line("tar (GNU tar) 1.35")
            return 0
        if prog == "blkid":
            if argv[1:3] == ["-s", "TYPE"]:
                dev = next((d for d in self.devices if d.device == argv[-1]), None)
                if dev:
                    on_line(dev.filesystem or "")
                return 0 if dev else 2
            if argv[1:3] == ["-o", "export"]:
                for d in self.devices:
                    on_line(f"DEVNAME={d.device}\nUUID={d.uuid or ''}\nLABEL={d.label or ''}\nTYPE={d.filesystem or ''}\n")
                return 0
            key = {"-U": "uuid", "-L": "label"}[argv[1]]
            dev = next((d for d in self.devices if getattr(d, key) == argv[2]), None)
            if dev:
                on_line(dev.device)
            return 0 if dev else 2
        if argv == ["rclone", "obscure", "-"]:
            on_line(f"OBSCURED-0000000000000000-{len(stdin or b'')}")
            return 0
        if prog == "mount":
            return 0 if Path(argv[-1]).is_dir() else 32  # like real mount: the mount point must exist
        if prog == "df":
            on_line("Avail")
            on_line(str(self.free))
            return 0
        if prog == "rsync" or argv[:2] == ["rclone", "copy"]:
            steps = 20
            for i in range(1, steps + 1):
                if self.rsync_seconds:
                    await asyncio.sleep(self.rsync_seconds / steps)
                done = self.rsync_bytes * i // steps
                left = int(self.rsync_seconds * (steps - i) / steps)
                if prog == "rclone":
                    on_line(json.dumps({"level": "notice", "msg": "\nTransferred: ...", "stats": {
                        "bytes": done, "totalBytes": self.rsync_bytes, "transfers": 1204 * i // steps, "listed": 1204,
                        "speed": 38 * 1024**2, "eta": left}}))
                    continue
                on_line(f"{done:,} {100 * i // steps}%  38.00MB/s  0:{left // 60:02d}:{left % 60:02d}")
            if prog == "rclone":
                return 0
            on_line("Number of regular files transferred: 1,204")
            on_line(f"Total file size: {self.rsync_total:,} bytes")
            on_line(f"Total transferred file size: {self.rsync_bytes:,} bytes")
            on_line("Number of deleted files: 0")
            return 0
        return 0
