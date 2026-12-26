"""Real rclone against `rclone serve s3` and `rclone serve sftp` on loopback, through the real plan and runner."""

import asyncio
import os
import shutil
import socket
import stat
import subprocess
import threading
import time
from dataclasses import dataclass, field
from email.utils import formatdate
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit

import pytest
from helpers import backed_up
from test_cloud_run import log
from test_cloud_target import BOX, R2, target
from test_cloud_target import item as new_item

from homebackup import cloud, policy, restore
from homebackup.models import Item, Message, Target, TargetIn, TargetTest
from homebackup.system import real_exec

pytestmark = pytest.mark.skipif(os.name == "nt" or shutil.which("rclone") is None, reason="needs POSIX and rclone")

SECRET = "Right-s3cret-value0"
WRONG = "Wrong-s3cret-value0"
OLD = 1_600_000_000


class RealExec:
    """rclone and rsync are real, on the argv as planned, except that /share is a folder of the test."""

    def __init__(self, share: Path):
        self.share, self.calls = share, []
        self.extra: list[str] = []  # e.g. a bandwidth limit, to have time to do something meanwhile
        self.meanwhile = None  # called once, as soon as the copy says that bytes are on their way

    async def __call__(self, argv, on_line, stdout_to=None, stdin=None):
        assert argv[0] in ("rclone", "rsync")
        self.calls.append(argv)
        if argv[1] != "copy":
            return await real_exec(argv, on_line, stdout_to, stdin)

        def line(text: str):
            on_line(text)
            if self.meanwhile and '"stats"' in text and '"bytes":0,' not in text:
                act, self.meanwhile = self.meanwhile, None
                act()

        real = [f"{self.share}{a.removeprefix('/share')}" if a.startswith("/share/") else a for a in argv]
        return await real_exec(real + self.extra, line, stdout_to, stdin)


@dataclass
class Cloud:
    """A provider on loopback, a target with its secret, and the folder of the server where that target points."""
    target: Target
    folder: Path
    argv: list[str]
    port: int
    process: subprocess.Popen | None = field(default=None)

    def start(self):
        self.process = subprocess.Popen(self.argv, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        for _ in range(200):
            with socket.socket() as s:
                if s.connect_ex(("127.0.0.1", self.port)) == 0:
                    return
            time.sleep(0.05)
        pytest.fail("the server did not start")

    def stop(self):
        if self.process:
            self.process.terminate()
            self.process.wait(10)
            self.process = None


@pytest.fixture(scope="module")
def host_keys(tmp_path_factory):
    """The SFTP server's cache folder: it makes its host keys there once."""
    return tmp_path_factory.mktemp("host-keys")


def short_budget(m, time="1s"):
    real = cloud.copy_argv
    m.setattr("homebackup.plans.copy_argv",
              lambda *args: [a if a != "--max-duration=6h" else f"--max-duration={time}" for a in real(*args)])
    m.setattr(policy, "RCLONE_BUDGET", policy.re.compile(f"--max-duration={time}"))


@pytest.fixture(params=["s3", "sftp"])
def remote(request, tmp_path, monkeypatch, store, host_keys):
    """A running server with an empty bucket or base folder; `store` has its target and runs real rclone."""
    served = tmp_path / "served"
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    serve = ["rclone", "serve", request.param, str(served), f"--addr=127.0.0.1:{port}", f"--config={tmp_path}/none"]
    if request.param == "s3":
        t = target(R2, id="tg_real")
        c = Cloud(t, served / t.bucket, [*serve, f"--auth-key={t.username},{SECRET}"], port)
        monkeypatch.setattr(cloud, "s3_url", lambda t: f"http://127.0.0.1:{port}")
    else:
        t = target(BOX, id="tg_real", host="127.0.0.1", username="u1")
        c = Cloud(t, served / t.folder, [*serve, "--user=u1", f"--pass={SECRET}", f"--cache-dir={host_keys}"], port)
        monkeypatch.setattr(cloud, "SFTP_PORT", port)
        # Test target validates what it is given, and a storage box host is never an address
        monkeypatch.setitem(cloud.FIELDS, t.provider,
                            (("host", r"127\.0\.0\.1", "cloud_host"), *cloud.FIELDS[t.provider][1:]))
    c.folder.mkdir(parents=True)
    c.start()
    if request.param == "sftp":
        c.target = t.model_copy(update={"host_key": (host_keys / "serve-sftp/id_ed25519.pub").read_text().strip()})
    store.exec = RealExec(store.sources["/share"])
    store.cfg.config.targets.append(c.target)
    set_secret(store, c.target, SECRET)
    yield c
    c.stop()


def set_secret(store, t: Target, secret: str):
    if t.provider == "hetzner_storagebox":
        secret = asyncio.run(cloud.obscure(real_exec, secret))
    store.cfg.set_password(t, secret)


def add(store, remote, **fields) -> tuple[Item, Path, Path]:
    """An item on the target -> (item, its real source folder, where its files land on the server)."""
    it = new_item(remote.target.id, id="it_real", source="/share/src", target_path="deep/docs", **fields)
    store.cfg.config.items.append(it)
    source = store.sources["/share"] / "src"
    source.mkdir()
    return it, source, remote.folder / "deep" / "docs"


def write(path: Path, content: str | bytes, mtime: int = OLD):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content.encode() if isinstance(content, str) else content)
    os.utime(path, (mtime, mtime))


def tree(folder: Path) -> dict[str, bytes]:
    return {p.relative_to(folder).as_posix(): p.read_bytes() for p in folder.rglob("*") if p.is_file()}


def run(store, it, trigger="manual"):
    r = asyncio.run(asyncio.wait_for(store.runner.execute(it.id, trigger), 100))
    text = (store.history.logs / f"{r.id}.log").read_text(encoding="utf-8") + r.model_dump_json()
    secret = store.cfg.secret(store.targets[it.target_id])
    assert not [s for s in (SECRET, WRONG, secret) if s in text]
    assert not (store.data_dir / "tmp" / r.id).exists()
    return r


def test_first_run_then_nothing_then_only_what_changed(store, remote):
    it, source, there = add(store, remote)
    files = {"a.txt": b"one", "sub/b.txt": b"two", "sub/é ü.txt": b"three", "empty": b"", "-L": b"dash"}
    for name, content in files.items():
        write(source / name, content)
    r = run(store, it)
    assert (r.status, r.files, r.deleted, r.stored_bytes) == ("success", 5, 0, None), log(store, r)
    # not ==: rclone also counts what it sent again, and `serve s3` now and then refuses one of two first files in a folder
    assert r.bytes >= 15
    assert tree(there) == files
    listing = subprocess.run(["rclone", "lsf", "-R", "--files-only", "--format=t", str(there)], check=True,
                             capture_output=True, text=True, env={**os.environ, "TZ": "UTC"}).stdout.split("\n")[:-1]
    assert set(listing) == {"2020-09-13 12:26:40"}  # OLD

    r = run(store, it)
    assert (r.status, r.files, r.bytes) == ("success", 0, 0)

    write(source / "a.txt", "ONE", OLD + 60)  # as long as it was
    write(source / "new.txt", "four")
    (source / "empty").unlink()
    r = run(store, it)
    assert (r.status, r.files, r.bytes) == ("success", 2, 7)
    assert tree(there) == {**files, "a.txt": b"ONE", "new.txt": b"four"}  # what the source lost stays


def test_nothing_is_read_through_a_link(store, remote, tmp_path):
    it, source, there = add(store, remote)
    write(tmp_path / "outside" / "secret", "SECRET")
    write(source / "a.txt", "one")
    (source / "folder").symlink_to(tmp_path / "outside")
    (source / "file").symlink_to(tmp_path / "outside" / "secret")
    r = run(store, it)
    assert (r.status, r.exit_code, r.files) == ("success", 0, 1) and tree(remote.folder) == {"deep/docs/a.txt": b"one"}
    assert there.is_dir()


def test_a_source_that_is_a_link_inside_its_root_is_followed(store, remote):
    it, source, there = add(store, remote)
    write(store.sources["/share"] / "elsewhere" / "a.txt", "one")
    source.rmdir()
    source.symlink_to(store.sources["/share"] / "elsewhere")
    assert run(store, it).status == "success" and tree(there) == {"a.txt": b"one"}


def test_an_empty_source_changes_nothing(store, remote):
    it, _, there = add(store, remote)
    write(there / "kept", "x")
    r = run(store, it)
    assert (r.status, r.files, r.bytes) == ("success", 0, 0) and tree(there) == {"kept": b"x"}


def test_a_missing_source_is_not_called_a_missing_bucket(store, remote):
    it, source, _ = add(store, remote)
    source.rmdir()
    r = run(store, it)
    assert r.status == "failure" and r.message.code == "cloud_source_missing" and tree(remote.folder) == {}


def test_files_that_vanish_and_one_that_shrinks_meanwhile(store, remote):
    it, source, there = add(store, remote)
    for n in range(60):
        write(source / f"{n:02}", os.urandom(100_000))

    def change():
        for n in range(17, 60):
            (source / f"{n:02}").unlink()
        write(source / "16", "short", OLD + 60)

    store.exec.extra, store.exec.meanwhile = ["--bwlimit=500k"], change
    r = run(store, it)
    assert store.exec.meanwhile is None and any(level == "ERROR" for level, _ in log(store, r))  # it did go wrong first
    assert r.status == "success", log(store, r)
    after = tree(source)
    assert len(after) == 17 and after.items() <= tree(there).items()


def test_a_dry_run_counts_what_a_run_would_copy(store, remote):
    it, source, there = add(store, remote)
    for name in ("a", "sub/b", "sub/c"):
        write(source / name, "xyz")
    dry = run(store, it, "dry_run")
    assert (dry.status, dry.files, dry.bytes) == ("success", 3, 9) and list(remote.folder.iterdir()) == []
    real = run(store, it)
    assert real.files == dry.files and real.bytes >= dry.bytes and len(tree(there)) == 3  # >=: see the first test
    write(source / "a", "changed")
    assert run(store, it, "dry_run").files == 1 and tree(there)["a"] == b"xyz"


def test_a_wrong_secret(store, remote):
    it, source, _ = add(store, remote)
    write(source / "a", "x")
    set_secret(store, remote.target, WRONG)
    r = run(store, it)
    # over S3 a copy only says "is a file not a directory": Test target finds the reason
    code = "rclone_failed" if remote.target.provider == "cloudflare" else "cloud_credentials"
    assert r.status == "failure" and r.message.code == code and tree(remote.folder) == {}


def test_a_stopped_server(store, remote):
    it, source, _ = add(store, remote)
    write(source / "a", "x")
    remote.stop()
    r = run(store, it)
    code = "rclone_failed" if remote.target.provider == "cloudflare" else "host_unreachable"
    assert r.status == "failure" and r.message.code == code and tree(remote.folder) == {}


def test_the_time_budget_ends_a_run_and_the_next_one_goes_on(store, remote, monkeypatch):
    it, source, there = add(store, remote)
    for n in range(20):  # nested: rclone then also fails to set the times of folders it has not made yet
        write(source / f"d{n:02}" / "sub" / "f", os.urandom(200_000))
    with monkeypatch.context() as m:
        short_budget(m)
        store.exec.extra = ["--bwlimit=1M"]
        r = run(store, it)
    assert (r.status, r.exit_code) == ("warning", 10), log(store, r)
    assert r.message.code == "cloud_budget" and r.message.params == {"hours": 6}
    done = tree(there)
    assert 0 < len(done) < 20 and done.items() <= tree(source).items() and r.files == len(done)
    store.exec.extra = []
    r = run(store, it)
    assert (r.status, r.files) == ("success", 20 - len(done)) and tree(there) == tree(source)


def test_the_time_budget_ends_a_run_that_only_compares(store, remote, monkeypatch):
    it, source, _ = add(store, remote)
    for n in range(4000):
        write(source / f"d{n // 4}" / f"s{n % 4}" / "f", "x")
    assert run(store, it).files == 4000
    short_budget(monkeypatch, "100ms")
    for _ in range(3):  # in some runs it cuts off the listing of a folder, which rclone calls an error
        r = run(store, it)
        assert (r.status, r.exit_code, r.files, r.message.code) == ("warning", 10, 0, "cloud_budget"), log(store, r)


def test_the_time_budget_does_not_hide_that_every_upload_failed(store, remote, monkeypatch):
    remote.stop()
    remote.argv.append("--read-only")
    remote.start()
    it, source, _ = add(store, remote)
    for n in range(6000):
        (source / str(n)).write_text("x")
    short_budget(monkeypatch)
    r = run(store, it)
    assert (r.status, r.exit_code, r.files) == ("failure", 10, 0) and tree(remote.folder) == {}
    assert r.message.code == "rclone_failed" and store.history.newest(it.id, good=True) is None


def test_cancel_during_an_upload(store, remote):
    it, source, there = add(store, remote)
    for n in range(8):
        write(source / f"{n}", os.urandom(1_000_000))
    store.exec.extra = ["--bwlimit=500k"]
    store.exec.meanwhile = lambda: store.runner.cancel(store.runner.current.id)

    async def go():
        store.runner._task = asyncio.create_task(store.runner.execute(it.id, "manual"))
        return await asyncio.wait_for(store.runner._task, 30)

    r = asyncio.run(go())
    assert (r.status, r.message.code) == ("failure", "cancelled") and tree(there) != tree(source)
    assert not (store.data_dir / "tmp" / r.id).exists()
    store.exec.extra = []
    assert run(store, it).status == "success"
    assert tree(source).items() <= tree(there).items()


def test_a_killed_upload_leaves_nothing_that_a_restore_would_bring_back(store, remote, monkeypatch):
    if remote.target.provider == "cloudflare" or not shutil.which("rsync"):
        pytest.skip("S3 shows no unfinished file; the restore needs rsync")
    monkeypatch.setattr(restore, "_measure", lambda path: (1, 10**15))
    it, source, there = add(store, remote)
    write(source / "mine.partial", "mine")
    assert run(store, it).status == "success"
    write(source / "sub" / "big", os.urandom(3_000_000))
    store.exec.extra = ["--bwlimit=500k"]
    store.exec.meanwhile = lambda: store.runner.cancel(store.runner.current.id)

    async def go():
        store.runner._task = asyncio.create_task(store.runner.execute(it.id, "manual"))
        return await asyncio.wait_for(store.runner._task, 30)

    assert asyncio.run(go()).message.code == "cancelled"
    (left,) = there.glob("sub/*")
    assert left.name.endswith(".hb-partial") and left.stat().st_size < 3_000_000
    store.exec.extra = []
    shutil.rmtree(source)
    dry, r = bring_back(store, remote)
    assert row(dry) == row(r) == ("success", None, 1, 0), log(store, r)
    assert tree(source) == {"mine.partial": b"mine"}


# --- Test target ------------------------------------------------------------------------------
def check(store, remote, password: str | None = None, **fields) -> TargetTest:
    """Test target as the UI asks for it: with the saved secret, unless one is typed."""
    t = TargetIn(**{**remote.target.model_dump(), **fields}, password=password)
    result = asyncio.run(asyncio.wait_for(store.test_target(t), 100))
    assert not list((store.data_dir / "tmp").glob("test-*"))
    return result


def test_test_target_succeeds_and_leaves_nothing_behind(store, remote):
    write(remote.folder / "kept", "x")
    assert check(store, remote) == TargetTest(ok=True)
    assert check(store, remote, password=SECRET) == TargetTest(ok=True)
    assert tree(remote.folder) == {"kept": b"x"}


def test_test_target_names_what_is_wrong(store, remote, tmp_path):
    t = remote.target
    assert check(store, remote, password=WRONG) == TargetTest(ok=False, problem=Message(code="cloud_credentials"))
    if t.provider == "hetzner_storagebox":
        subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", str(tmp_path / "other")], check=True)
        other = " ".join((tmp_path / "other.pub").read_text().split()[:2])
        assert check(store, remote, host_key=other).problem == Message(code="cloud_host_key_refused")
    shutil.rmtree(remote.folder)  # the bucket, or the base folder
    missing = Message(code="cloud_place_missing", params={"place": "/".join(cloud.place(t))})
    assert check(store, remote).problem == missing
    remote.stop()
    assert check(store, remote).problem == Message(code="host_unreachable", params={"host": cloud.address(t)})


def test_test_target_fails_where_it_cannot_write(store, remote):
    remote.stop()
    remote.argv.append("--read-only")
    remote.start()
    result = check(store, remote)
    assert not result.ok and result.problem.code == "rclone_failed"
    assert [a[1] for a in store.exec.calls] == ["lsf", "touch"]


@pytest.mark.parametrize("accepts", [False, True], ids=["swallows", "silent"])
def test_test_target_answers_when_the_provider_does_not(store, remote, monkeypatch, accepts):
    """swallows: the queue of the listening socket is full, so a connect gets no answer at all. silent: it connects and
    then nothing comes, which rclone alone would wait minutes for (the deadline is shortened here)."""
    remote.stop()
    if accepts:
        monkeypatch.setattr("homebackup.store.PROBE_SECONDS", 3)
    with socket.socket() as server, socket.socket() as filler:
        server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        server.bind(("127.0.0.1", remote.port))
        server.listen(50 if accepts else 0)
        if not accepts:
            filler.connect(("127.0.0.1", remote.port))  # the one connection that queue holds
        began = time.monotonic()
        result = check(store, remote)
        took = time.monotonic() - began
    problem = Message(code="host_unreachable", params={"host": cloud.address(remote.target)})
    assert result == TargetTest(ok=False, problem=problem) and took < 60, took


# --- restore ----------------------------------------------------------------------------------
needs_rsync = pytest.mark.skipif(shutil.which("rsync") is None, reason="needs rsync")


async def restored(store, t: Target, item_ids=("it_real",), between=None):
    """The dry run and the restore, as the UI starts them -> both records (the second None when none is offered)."""
    worker = asyncio.create_task(store.runner.worker())

    async def finished(run_id):
        while store.runner.busy():
            await asyncio.sleep(0.01)
        return store.history.get(run_id)

    try:
        dry = await finished(store.start_restore(t.id))
        if between:
            between()
        if not any(r.status in ("success", "warning") for r in dry.restore):
            return dry, None
        return dry, await finished(store.start_restore(t.id, dry.id, list(item_ids)))
    finally:
        worker.cancel()


def bring_back(store, remote, between=None):
    r = asyncio.run(asyncio.wait_for(restored(store, remote.target, between=between), 100))
    assert not [p for p in (store.data_dir / "tmp").glob("*")]
    for run in filter(None, r):
        text = (store.history.logs / f"{run.id}.log").read_text(encoding="utf-8") + run.model_dump_json()
        assert not [s for s in (SECRET, store.cfg.secret(remote.target)) if s in text]
    return r


def row(r):
    x = r.restore[0]
    return x.status, x.message and x.message.code, x.create, x.replace


def undone(r) -> dict[str, bytes]:
    return tree(Path(r.undo) / "it_real") if r.undo else {}


@pytest.fixture
def backed(store, remote, monkeypatch):
    """The item with a real backup of these files."""
    monkeypatch.setattr(restore, "_measure", lambda path: (1, 10**15))
    it, source, there = add(store, remote)
    for name, content in FILES.items():
        write(source / name, content)
    assert run(store, it).status == "success" and tree(there) == FILES
    return it, source, there


FILES = {"a.txt": b"one", "sub/b.txt": b"two", "sub/deep/c": b"three", "keep": b"same", "-L": b"dash", "empty": b"",
         "line\nbreak": b"n", "lit\\#012": b"l", "n" * 250: b"long"}


@needs_rsync
def test_restore_replaces_creates_keeps_and_then_finds_nothing(store, remote, backed):
    _, source, _ = backed
    write(source / "a.txt", "edited later", OLD + 9999)
    write(source / "sub/b.txt", "TWO", OLD - 9999)
    write(source / "line\nbreak", "changed", OLD + 5)
    (source / "sub/deep/c").unlink()
    write(source / "mine", "mine", OLD + 1)
    (source / "a.txt").chmod(0o600)
    before = {n: (source / n).stat().st_mtime_ns for n in ("keep", "mine", "-L", "empty")}
    dry, r = bring_back(store, remote)
    assert row(dry) == ("success", None, 1, 3) and row(r) == ("success", None, 1, 3), log(store, r)
    assert (dry.restore[0].bytes, r.files, r.bytes) == (12, 4, 12)
    assert tree(source) == {**FILES, "mine": b"mine"}
    assert undone(r) == {"a.txt": b"edited later", "sub/b.txt": b"TWO", "line\nbreak": b"changed"}
    assert {n: (source / n).stat().st_mtime_ns for n in before} == before
    assert stat.S_IMODE((source / "a.txt").stat().st_mode) == 0o600
    assert (source / "a.txt").stat().st_mtime == OLD

    dry, r = bring_back(store, remote)
    assert row(dry) == ("success", None, 0, 0) and row(r) == ("success", None, 0, 0)
    assert (r.files, r.bytes, r.undo) == (0, 0, None) and tree(source) == {**FILES, "mine": b"mine"}


@needs_rsync
def test_restore_a_missing_source_folder(store, remote, backed):
    _, source, _ = backed
    shutil.rmtree(source)
    dry, r = bring_back(store, remote)
    assert row(dry) == row(r) == ("success", None, len(FILES), 0) and tree(source) == FILES and r.undo is None


@needs_rsync
def test_restore_a_file_changed_within_the_same_second(store, remote, backed):
    """rclone (over S3) sees it by its hash; rsync looks at size and whole seconds, unless it is told otherwise."""
    if remote.target.provider != "cloudflare":
        pytest.skip("SFTP keeps whole seconds: rclone cannot see this change")
    _, source, _ = backed
    (source / "a.txt").write_bytes(b"ONE")
    os.utime(source / "a.txt", ns=(OLD * 10**9 + 500, OLD * 10**9 + 500))
    dry, r = bring_back(store, remote)
    assert row(dry) == row(r) == ("success", None, 0, 1) and tree(source) == FILES
    assert undone(r) == {"a.txt": b"ONE"}


@needs_rsync
@pytest.mark.parametrize("inside", [False, True])
def test_restore_a_folder_link_in_the_source(store, remote, backed, tmp_path, inside):
    """Inside: the folder was moved and linked. rclone sees through the link that sub/b.txt is there, so putting a
    folder with only deep/c in the place of the link would lose it."""
    _, source, _ = backed
    away = source / "moved" if inside else tmp_path / "outside"
    shutil.move(source / "sub", away)
    (away / "deep" / "c").write_bytes(b"mine")
    (source / "sub").symlink_to("moved" if inside else away)
    before = tree(tmp_path / "outside"), tree(source)
    dry, r = bring_back(store, remote)
    assert row(dry)[:2] == ("failure", "restore_link_in_way") and r is None
    assert dry.restore[0].message.params == {"path": f"{source.resolve()}/sub"}
    assert (tree(tmp_path / "outside"), tree(source)) == before and (source / "sub").is_symlink()


@needs_rsync
def test_restore_a_folder_that_became_a_link_after_the_dry_run(store, remote, backed, tmp_path):
    _, source, _ = backed
    (source / "sub/b.txt").write_bytes(b"changed")

    def swap():
        shutil.move(source / "sub", tmp_path / "outside")
        (source / "sub").symlink_to(tmp_path / "outside")

    _, r = bring_back(store, remote, between=swap)
    assert row(r)[:2] == ("failure", "restore_link_in_way") and r.undo is None
    assert tree(tmp_path / "outside") == {"b.txt": b"changed", "deep/c": b"three"} and (source / "sub").is_symlink()


@needs_rsync
def test_restore_a_file_where_a_relative_link_to_a_folder_is_now(store, remote, backed):
    _, source, _ = backed
    (source / "a.txt").unlink()
    (source / "a.txt").symlink_to("sub/deep")  # not as long as the file: over S3 rclone would then read it, and refuse
    dry, r = bring_back(store, remote)
    assert row(dry) == row(r) == ("success", None, 0, 1), log(store, r)
    assert tree(source) == FILES and not (source / "a.txt").is_symlink()
    assert os.readlink(Path(r.undo) / "it_real" / "a.txt") == "sub/deep"


def swap_file_and_folder(source: Path, folder: bool):
    if folder:
        (source / "a.txt").unlink()
        write(source / "a.txt" / "mine", "mine")
    else:
        shutil.rmtree(source / "sub")
        (source / "sub").write_text("a file")


@needs_rsync
@pytest.mark.parametrize("folder", [False, True])
@pytest.mark.parametrize("when", ["before", "between"])
def test_restore_where_a_file_is_now_a_folder_or_the_other_way_round(store, remote, backed, folder, when):
    """rclone cannot compare the two, and a dry run of the fetch stops at it. The restore starts with one too, so it also
    refuses what changed after the user's dry run, and nothing is touched."""
    _, source, _ = backed
    swap = lambda: swap_file_and_folder(source, folder)
    if when == "before":
        swap()
    dry, r = bring_back(store, remote, between=swap if when == "between" else None)
    last = dry if when == "before" else r
    assert row(last)[:2] == ("failure", "restore_file_and_folder") and (r is None) == (when == "before")
    assert last.restore[0].message.params == {"path": "a.txt" if folder else "sub"}
    now = tree(source)
    if folder:
        assert now == {**{n: c for n, c in FILES.items() if n != "a.txt"}, "a.txt/mine": b"mine"}
    else:
        assert now == {**{n: c for n, c in FILES.items() if not n.startswith("sub/")}, "sub": b"a file"}


@needs_rsync
@pytest.mark.parametrize("folder", [False, True])
def test_restore_where_a_file_becomes_a_folder_or_the_other_way_round_right_before_the_fetch(store, remote, backed, folder):
    """The fetch itself does not refuse it: rclone's second attempt finds the files in staging and exits 0. The copy then
    keeps what is there now: a file goes to the undo folder, a folder stays where it is and the item is a Warning."""
    _, source, _ = backed
    real = store.exec

    async def late(argv, *args, **kw):
        if argv[:2] == ["rclone", "copy"] and "--dry-run" not in argv:
            swap_file_and_folder(source, folder)
        return await real(argv, *args, **kw)

    store.exec = late
    _, r = bring_back(store, remote)
    assert any("Attempt 2/3 succeeded" in m for _, m in log(store, r)), log(store, r)
    if folder:
        assert row(r)[:2] == ("warning", "rsync_partial") and undone(r) == {}
        assert tree(source) == {**{n: c for n, c in FILES.items() if n != "a.txt"}, "a.txt/mine": b"mine"}
    else:
        assert row(r) == ("success", None, 2, 1) and undone(r) == {"sub": b"a file"} and tree(source) == FILES


@needs_rsync
@pytest.mark.parametrize("what", ["gone", "file"])
@pytest.mark.parametrize("when", ["before", "between"])
def test_restore_from_a_folder_that_is_not_there(store, remote, backed, what, when):
    """rclone calls both a success over S3, and a file named like the folder over SFTP too."""
    _, source, there = backed
    (source / "a.txt").unlink()

    def spoil():
        shutil.rmtree(there)
        if what == "file":
            there.write_text("not a folder")
        remote.stop()  # it remembers its listings
        remote.start()

    before = tree(source)
    if when == "before":
        spoil()
    dry, r = bring_back(store, remote, between=spoil if when == "between" else None)
    assert row(dry if when == "before" else r)[:2] == ("failure", "restore_folder_missing")
    assert tree(source) == before


@needs_rsync
def test_the_staging_space_is_for_what_must_be_fetched_now(store, remote, backed, monkeypatch):
    _, source, _ = backed

    def lost():
        shutil.rmtree(source)
        monkeypatch.setattr(restore, "_measure", lambda path: (
            (2, restore.GIB) if path.startswith(f"{store.data_dir}/tmp/") else (1, 10**15)))

    dry, r = bring_back(store, remote, between=lost)
    assert row(dry) == ("success", None, 0, 0) and row(r)[:2] == ("failure", "restore_no_space")
    assert not source.exists()


@needs_rsync
def test_restore_from_a_stopped_server(store, remote, backed):
    _, source, _ = backed
    (source / "a.txt").unlink()
    _, r = bring_back(store, remote, between=remote.stop)
    assert row(r)[0] == "failure" and row(r)[1] in ("host_unreachable", "restore_fetch_failed")
    assert not (source / "a.txt").exists() and r.undo is None


@needs_rsync
def test_restore_applies_nothing_when_one_file_cannot_be_fetched(store, remote, backed):
    if remote.target.provider == "cloudflare":
        pytest.skip("the S3 client tries for a minute; test_cloud_restore covers what follows")
    _, source, there = backed
    write(source / "a.txt", "edited", OLD + 9)
    (source / "sub/b.txt").unlink()
    before = tree(source)

    def spoil():  # listed, and then it cannot be read
        served = there / "sub/b.txt"
        served.unlink()
        served.symlink_to("/proc/self/mem")

    _, r = bring_back(store, remote, between=spoil)
    assert row(r)[0] == "failure" and tree(source) == before and r.undo is None


@needs_rsync
def test_cancel_during_a_fetch(store, remote, backed):
    it, source, _ = backed
    write(source / "big", os.urandom(3_000_000))
    assert run(store, it).status == "success"
    full = tree(source)
    (source / "big").unlink()

    def slow():
        store.exec.extra = ["--bwlimit=500k"]
        store.exec.meanwhile = lambda: store.runner.cancel(store.runner.current.id)

    _, r = bring_back(store, remote, between=slow)
    assert store.exec.meanwhile is None and (r.status, r.message.code) == ("failure", "cancelled")
    assert not (source / "big").exists() and r.undo is None
    store.exec.extra = []
    assert row(bring_back(store, remote)[1]) == ("success", None, 1, 0) and tree(source) == full


class FakeS3:
    """An S3 server that lists and serves any names, which `rclone serve s3` cannot: `objects` maps a key to its content,
    and listing a prefix of `deny` fails once for each time it is in there."""

    def __init__(self):
        fake, self.objects, self.deny, self.listed = self, {}, [], 0

        class S3(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def answer(self, code, body, **headers):
                self.send_response(code)
                for k, v in {"Content-Length": len(body), **headers}.items():
                    self.send_header(k.replace("_", "-"), str(v))
                self.end_headers()
                if self.command != "HEAD":
                    self.wfile.write(body)

            def do_GET(self):
                url = urlsplit(self.path)
                query, key = parse_qs(url.query), unquote(url.path).split("/", 2)[2:]
                if key and key[0]:
                    found = fake.objects.get(key[0])
                    return self.answer(404 if found is None else 200, found or b"", ETag='"0"',
                                       Last_Modified=formatdate(OLD, usegmt=True))
                fake.listed += 1
                prefix = query.get("prefix", [""])[0]
                if prefix in fake.deny:
                    fake.deny.remove(prefix)
                    return self.answer(403, b"<Error><Code>AccessDenied</Code></Error>", Content_Type="application/xml")
                rows = "".join(f"<Contents><Key>{n}</Key><Size>{len(c)}</Size><ETag>&quot;0&quot;</ETag>"
                               "<LastModified>2020-09-13T12:26:40.000Z</LastModified></Contents>"
                               # names that climb out are in every listing
                               for n, c in fake.objects.items()
                               if not n.startswith(prefix) or "/" not in n[len(prefix):] or "//" in n or "/." in n)
                folders = {prefix + n[len(prefix):].split("/")[0] for n in fake.objects
                           if n.startswith(prefix) and "/" in n[len(prefix):] and "//" not in n and "/." not in n}
                rows += "".join(f"<CommonPrefixes><Prefix>{f}/</Prefix></CommonPrefixes>" for f in folders)
                body = f"<ListBucketResult><IsTruncated>false</IsTruncated>{rows}</ListBucketResult>"
                return self.answer(200, body.encode(), Content_Type="application/xml")

            do_HEAD = do_GET

            def log_message(self, *args):
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), S3)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()


@pytest.fixture
def s3(store, tmp_path, monkeypatch):
    """(the fake server, its target as a Cloud, the source folder of the item that has a good backup in `p`)"""
    fake = FakeS3()
    port = fake.server.server_address[1]
    monkeypatch.setattr(restore, "_measure", lambda path: (1, 10**15))
    monkeypatch.setattr(cloud, "s3_url", lambda t: f"http://127.0.0.1:{port}")
    t = target(R2, id="tg_real")
    store.exec = RealExec(store.sources["/share"])
    store.cfg.config.targets.append(t)
    set_secret(store, t, SECRET)
    it = new_item(t.id, id="it_real", source="/share/src", target_path="p")
    store.cfg.config.items.append(it)
    source = store.sources["/share"] / "src"
    source.mkdir()
    backed_up(store, it.id)
    yield fake, Cloud(t, tmp_path, [], port), source
    fake.server.shutdown()
    fake.server.server_close()


@needs_rsync
def test_restore_from_a_hostile_listing(store, tmp_path, s3):
    fake, remote, source = s3
    fake.objects = dict.fromkeys(["p/../evil", "/p/evil", "p/a/../../evil", "p//evil", "p/./evil", "p/ok"], b"EVIL")
    (source / "evil").write_text("mine")
    dry, r = bring_back(store, remote)
    assert fake.listed and row(r)[:2] == ("success", None), log(store, r)
    assert tree(source) == {"evil": b"mine", "ok": b"EVIL"} and row(dry)[2:] == (1, 0)
    assert [p for p in tmp_path.rglob("*") if p.is_file() and p.read_bytes() == b"EVIL"] == [source / "ok"]


@needs_rsync
@pytest.mark.parametrize("there", [{}, {"sub/x": b"XXXX", "z": b"ZZZZ"}, {"sub/x": b"XXXX"}, {"sub": b"FILE", "z": b"ZZZZ"}],
                         ids=["empty", "folder", "folder, z lost", "old file"])
def test_restore_a_name_that_is_a_file_and_a_folder_on_the_target(store, s3, there):
    """A file that became a folder leaves both: a backup deletes nothing."""
    fake, remote, source = s3
    fake.objects = {"p/sub": b"FILE", "p/sub/x": b"XXXX", "p/z": b"ZZZZ"}
    for name, content in there.items():
        write(source / name, content)
    dry, r = bring_back(store, remote)
    assert row(dry)[:2] == ("failure", "restore_file_and_folder") and r is None, log(store, dry)
    assert dry.restore[0].message.params == {"path": "sub"} and tree(source) == there
    del fake.objects["p/sub"]
    (source / "sub").unlink() if "sub" in there else None
    _, r = bring_back(store, remote)
    assert row(r)[:2] == ("success", None) and tree(source) == {"sub/x": b"XXXX", "z": b"ZZZZ"}


@needs_rsync
def test_restore_counts_each_object_once_when_rclone_tries_again(store, s3):
    fake, remote, source = s3
    fake.objects = {"p/a": b"aaaa", "p/d/x": b"XXXX", "p/e/y": b"YYYY"}
    fake.deny = ["p/d/"]
    dry, r = bring_back(store, remote)
    assert fake.deny == [] and any(level == "ERROR" for level, _ in log(store, dry))
    assert row(dry) == row(r) == ("success", None, 3, 0) and dry.restore[0].bytes == 12
    assert tree(source) == {"a": b"aaaa", "d/x": b"XXXX", "e/y": b"YYYY"}
