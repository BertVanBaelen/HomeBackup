"""rclone as a child process (stdin, a closed environment) and its `--use-json-log` lines."""

import asyncio
import json
import os

import pytest

from homebackup import system
from homebackup.system import FakeExec, real_exec

posix = pytest.mark.skipif(os.name == "nt", reason="needs a shell script as the program")

# shortened from rclone 1.75.2 output
STATS = ('{"level":"notice","msg":"\\nTransferred: 9 B / 9 B","stats":{"bytes":9,"transfers":2,"listed":12,'
         '"totalBytes":9,"eta":null,"errors":1},"source":"accounting/stats.go:549"}')
SKIPPED = ('{"level":"notice","msg":"Skipped copy as --dry-run is set (size 9)","skipped":"copy","size":9,'
           '"object":"a.txt","objectType":"*local.Object"}')
ERROR = '{"level":"error","msg":"Failed to copy","object":"b.txt"}'


def test_rclone_line():
    stats = {"bytes": 9, "transfers": 2, "listed": 12, "totalBytes": 9, "eta": None, "errors": 1}
    assert system.rclone_line(STATS) == (stats, None, "INFO", "\nTransferred: 9 B / 9 B")
    assert system.rclone_line(SKIPPED) == (
        None, json.loads(SKIPPED), "INFO", "a.txt: Skipped copy as --dry-run is set (size 9)")
    assert system.rclone_line(ERROR) == (None, None, "ERROR", "b.txt: Failed to copy")
    assert system.rclone_line('{"level":"critical","msg":"Fatal"}') == (None, None, "ERROR", "Fatal")
    for line in ("plain text", "[1]"):
        assert system.rclone_line(line) == (None, None, "INFO", line)


def test_rclone_stats_takes_the_last_statistics_line():
    earlier = STATS.replace('"transfers":2', '"transfers":1')
    assert system.rclone_stats([earlier, STATS, ERROR]) == {"files": 2, "bytes": 9, "listed": 12, "errors": 1}
    assert system.rclone_stats([ERROR, "plain text"]) == {}


def test_fake_exec_takes_stdin():
    assert asyncio.run(FakeExec([])(["rclone", "obscure", "-"], print, stdin=b"s3cret")) == 0


def _program(folder, name: str, body: str):
    (folder / name).write_text(f"#!/bin/sh\n{body}\n")
    (folder / name).chmod(0o755)


@pytest.fixture
def programs(tmp_path, monkeypatch):
    """Shell scripts standing in for programs, first in PATH; `rclone` keeps what it reads in the file `stdin`."""
    _program(tmp_path, "rclone", f'env\ncat > "{tmp_path}/stdin"')
    _program(tmp_path, "df", "env")
    monkeypatch.setenv("PATH", f"{tmp_path}{os.pathsep}{os.environ['PATH']}")
    for name in ("SUPERVISOR_TOKEN", "RCLONE_CONFIG", "RCLONE_SFTP_PASS", "XDG_CONFIG_HOME", "HTTPS_PROXY"):
        monkeypatch.setenv(name, "from-the-parent")
    return tmp_path


def run(argv: list[str], **kw) -> list[str]:
    lines = []
    assert asyncio.run(asyncio.wait_for(real_exec(argv, lines.append, **kw), 5)) == 0
    return lines


@posix
def test_rclone_gets_path_and_home_only(programs):
    env = dict(line.split("=", 1) for line in run(["rclone", "version"]))
    for added_by_the_shell in ("PWD", "SHLVL", "_"):
        env.pop(added_by_the_shell, None)
    assert env == {"PATH": os.environ["PATH"], "HOME": "/nonexistent"}


@posix
def test_rclone_reads_stdin(programs):
    run(["rclone", "obscure", "-"], stdin=b"s3cret")
    assert (programs / "stdin").read_bytes() == b"s3cret"


@posix
def test_rclone_without_stdin_reads_end_of_file(programs):
    r, w = os.pipe()  # a stdin that never ends in the parent: a child that inherits it hangs
    old = os.dup(0)
    os.dup2(r, 0)
    try:
        run(["rclone", "version"])
    finally:
        os.dup2(old, 0)
        for fd in (old, r, w):
            os.close(fd)
    assert (programs / "stdin").read_bytes() == b""


@posix
def test_other_programs_keep_the_environment(programs):
    assert "SUPERVISOR_TOKEN=from-the-parent" in run(["df"])
