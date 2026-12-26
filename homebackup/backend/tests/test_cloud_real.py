"""Real rclone against `rclone serve s3` and `rclone serve sftp` on loopback, through the real plan and runner."""

import asyncio
import os
import shutil
import socket
import subprocess
import time
from dataclasses import dataclass, field
from pathlib import Path

import pytest
from test_cloud_run import log
from test_cloud_target import BOX, R2, target
from test_cloud_target import item as new_item

from homebackup import cloud, policy
from homebackup.models import Item, Message, Target, TargetIn, TargetTest
from homebackup.system import real_exec

pytestmark = pytest.mark.skipif(os.name == "nt" or shutil.which("rclone") is None, reason="needs POSIX and rclone")

SECRET = "Right-s3cret-value0"
WRONG = "Wrong-s3cret-value0"
OLD = 1_600_000_000


class RealExec:
    """rclone is real, on the argv as planned, except that /share is a folder of the test."""

    def __init__(self, share: Path):
        self.share, self.calls = share, []
        self.extra: list[str] = []  # e.g. a bandwidth limit, to have time to do something meanwhile
        self.meanwhile = None  # called once, as soon as the copy says that bytes are on their way

    async def __call__(self, argv, on_line, stdout_to=None, stdin=None):
        assert argv[0] == "rclone"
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
