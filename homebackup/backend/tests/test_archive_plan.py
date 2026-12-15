"""A compressed item plans as core archive steps around the mount; the tools are checked once at start-up."""

import asyncio
import re
from pathlib import Path

import pytest
from helpers import load_approved

from homebackup import plans
from homebackup.models import Device, Item, Message, Target
from homebackup.plans import BUILTIN_TYPES, build_plan, load_types
from homebackup.policy import TYPE_PROGRAMS
from homebackup.system import ALLOWED, FakeExec

TYPES = load_types([(BUILTIN_TYPES, True)])
DRIVE = Target(id="tg1", name="usb-stick", kind="drive", filesystem="exfat", find_by="uuid", ident="3E4F-91AB",
               rsync_flags="-rt --no-perms", min_free_bytes=0)
SMB = Target(id="tg3", name="nas", kind="share", protocol="smb", host="nas.local", share="backup", username="hb",
             rsync_flags="-rt", min_free_bytes=0)
NFS = Target(id="tg4", name="nfs", kind="share", protocol="nfs", host="nas.local", share="/export", rsync_flags="-rt",
             min_free_bytes=0)
ITEM = Item(id="it5", name="ha-config", source="/homeassistant/", target_id="tg1", target_path="/homeassistant/",
            schedule="30 1 * * *", compress=True)
PARTIAL = re.compile(r"^it5\.tar\.zst\.partial-[0-9a-f]{8}$")
ARCHIVE_ROLES = ["sweep", "archive", "verify", "replace"]


def plan(item=ITEM, target=DRIVE, types=TYPES, **kw):
    return build_plan(item, target, types, Path("/mnt/hb"), "/data/secrets/tg.cred", **kw)


def assert_archive_steps(steps, mp):
    sweep, archive, verify, replace = steps
    assert [s.role for s in steps] == ARCHIVE_ROLES and {s.origin for s in steps} == {"core"}
    assert [(s.title.code, s.why.code) for s in steps] == [(f"step_{r}", f"why_{r}") for r in ARCHIVE_ROLES]
    assert sweep.argv == [] and replace.argv == [] and not sweep.skipped and not replace.skipped
    assert archive.argv == ["tar", "--force-local", "-c", "--zstd", "--totals", "-f", "-", "-C", "/homeassistant", "."]
    assert verify.argv[:-1] == ["tar", "--force-local", "--zstd", "-t", "-f"]
    folder, name = verify.argv[-1].rsplit("/", 1)
    assert folder == f"{mp}/homeassistant" and PARTIAL.match(name)


def test_drive_plans_the_archive_steps_instead_of_the_copy():
    p = plan()
    assert p.error is None
    assert [s.role for s in p.steps] == [None, "mount", None, *ARCHIVE_ROLES, "umount"]
    assert [s.argv[:1] for s in p.steps] == [["blkid"], ["mount"], ["df"], [], ["tar"], ["tar"], [], ["umount"]]
    assert_archive_steps(p.steps[3:7], "/mnt/hb/tg1")
    assert "tar" in p.programs


def test_each_plan_gets_a_new_partial_name():
    assert plan().steps[5].argv[-1] != plan().steps[5].argv[-1]


def test_a_drive_of_unknown_filesystem_gets_its_type_read_after_mounting():
    for fs in ("auto", ""):
        p = plan(target=DRIVE.model_copy(update={"filesystem": fs}))
        assert [s.role for s in p.steps] == [None, "mount", "fstype", None, *ARCHIVE_ROLES, "umount"]
        fstype = p.steps[2]
        assert fstype.argv == ["blkid", "-s", "TYPE", "-o", "value", "{device}"] and fstype.origin == "core"
        assert (fstype.title.code, fstype.why.code) == ("step_fstype", "why_fstype") and not fstype.skipped


def test_shares_plan_the_same_archive_steps_without_fstype():
    for target in (SMB, NFS):
        p = plan(target=target)
        assert p.error is None
        assert [s.role for s in p.steps] == ["mount", None, *ARCHIVE_ROLES, "umount"]
        assert_archive_steps(p.steps[2:6], f"/mnt/hb/{target.id}")


def test_a_mirror_item_plans_as_before():
    p = plan(ITEM.model_copy(update={"compress": False}))
    assert [s.argv[0] for s in p.steps] == ["blkid", "mount", "df", "rsync", "umount"]
    assert [s.role for s in p.steps] == [None, "mount", None, None, "umount"]
    assert plan(ITEM.model_copy(update={"compress": False}), target=DRIVE.model_copy(update={"filesystem": "auto"})
                ).steps[2].argv[0] == "df"


def test_dry_run_skips_the_four_archive_steps_only():
    p = plan(dry_run=True)
    assert [s.skipped for s in p.steps] == [False, False, False, True, True, True, True, False]


def test_ineligible_items_are_refused():
    assert plan(ITEM.model_copy(update={"type": "immich", "immich_mode": "full"})).error.code == "compress_type"
    assert plan(ITEM.model_copy(update={"delete": True})).error.code == "compress_delete"
    assert plan(target=DRIVE.model_copy(update={"filesystem": "vfat"})).error.code == "compress_vfat"
    p = plan(ITEM.model_copy(update={"id": "a b"}))
    assert p.error == Message(code="compress_item_id", params={"id": "a b"}) and p.steps == []


def test_a_tar_step_the_policy_refuses_is_the_plan_error(monkeypatch):
    real = plans._archive_steps

    def bad(*a):
        steps = real(*a)
        steps[1]["argv"] = [*steps[1]["argv"][:-1], "/etc"]
        return steps

    monkeypatch.setattr(plans, "_archive_steps", bad)
    p = plan()
    assert p.error.code == "tar_shape" and p.steps == []


def test_a_type_can_never_run_tar(tmp_path):
    assert "tar" in ALLOWED and "tar" not in TYPE_PROGRAMS
    (tmp_path / "tarry").mkdir()
    (tmp_path / "tarry" / "type.json").write_text('{"id": "tarry", "name": "Tarry"}')
    (tmp_path / "tarry" / "plan.py").write_text(
        "def steps(item, ctx):\n    return [{'title': 'x', 'argv': ['tar', '--force-local', '--zstd', '-t', '-f',"
        " ctx['mount'] + '/x.tar.zst']}]\n")
    p = plan(ITEM.model_copy(update={"type": "tarry", "compress": False}), types=load_approved(tmp_path))
    assert p.error == Message(code="program_not_allowed_for_type", params={"program": "tar"})


def test_a_type_cannot_claim_a_role_or_an_internal_step(tmp_path):
    (tmp_path / "sly").mkdir()
    (tmp_path / "sly" / "type.json").write_text('{"id": "sly", "name": "Sly"}')
    (tmp_path / "sly" / "plan.py").write_text(
        "def steps(item, ctx):\n    return [{'title': 'x', 'argv': [], 'role': 'replace'}]\n")
    p = plan(ITEM.model_copy(update={"type": "sly", "compress": False}), types=load_approved(tmp_path))
    own = next(s for s in p.steps if s.origin == "sly")
    assert own.role is None and own.skipped


# --- start-up check and the store --------------------------------------------------------------

@pytest.fixture
def posix_store(store):
    """The demo store with a POSIX mount root: tar's read-back path must be absolute, also on Windows."""
    store.mount_root = Path("/mnt/hb")
    return store


def test_a_missing_tool_refuses_compressed_items_only(posix_store):
    store = posix_store
    assert store.plan_for(store.items["it5"].model_copy(update={"compress": True})).error is None
    store.archive_problem = Message(code="archive_tools_missing", params={"tool": "zstd"})
    item = store.items["it5"].model_copy(update={"compress": True})
    p = store.plan_for(item)
    assert p.error == Message(code="archive_tools_missing", params={"tool": "zstd"}) and p.steps == []
    assert store.plan_for(store.items["it5"]).error is None


def test_a_compressed_plan_notes_media_sources(posix_store):
    store = posix_store
    item = store.items["it2"].model_copy(update={"compress": True})
    p = store.plan_for(item, notes=True)
    assert p.error is None and ("warning", "compress_media") in [(c.level, c.message.code) for c in p.notes]
    assert "compress_media" not in [c.message.code for c in store.plan_for(store.items["it2"], notes=True).notes]


def test_gnu_tar_and_zstd_pass_the_check(store, monkeypatch):
    monkeypatch.setattr("shutil.which", lambda name: f"/usr/bin/{name}")
    store.archive_problem = Message(code="x")
    asyncio.run(store.check_archive_tools())
    assert store.archive_problem is None
    assert ["tar", "--version"] in store.exec.calls


def test_busybox_tar_fails_the_check(store, monkeypatch):
    monkeypatch.setattr("shutil.which", lambda name: f"/usr/bin/{name}")

    async def busybox(argv, on_line, stdout_to=None):
        on_line("tar (busybox) 1.37.0")
        return 0

    store.exec = busybox
    asyncio.run(store.check_archive_tools())
    assert store.archive_problem == Message(code="archive_tools_missing", params={"tool": "tar"})


def test_no_tar_at_all_fails_the_check(store, monkeypatch):
    monkeypatch.setattr("shutil.which", lambda name: f"/usr/bin/{name}")

    async def missing(argv, on_line, stdout_to=None):
        raise FileNotFoundError(argv[0])

    store.exec = missing
    asyncio.run(store.check_archive_tools())
    assert store.archive_problem == Message(code="archive_tools_missing", params={"tool": "tar"})


def test_a_broken_exec_fails_the_check_without_raising(store, monkeypatch):
    monkeypatch.setattr("shutil.which", lambda name: f"/usr/bin/{name}")

    async def broken(argv, on_line, stdout_to=None):
        raise RuntimeError("exec is broken")

    store.exec = broken
    asyncio.run(store.check_archive_tools())
    assert store.archive_problem == Message(code="archive_tools_missing", params={"tool": "tar"})


def test_missing_zstd_fails_the_check(store, monkeypatch):
    monkeypatch.setattr("shutil.which", lambda name: None if name == "zstd" else f"/usr/bin/{name}")
    asyncio.run(store.check_archive_tools())
    assert store.archive_problem == Message(code="archive_tools_missing", params={"tool": "zstd"})


def test_the_check_runs_at_start_up(store, monkeypatch):
    from fastapi.testclient import TestClient

    from homebackup.main import create_app
    monkeypatch.setattr("shutil.which", lambda name: None)
    with TestClient(create_app(store=store, extra_clients=("testclient",))):
        assert store.archive_problem == Message(code="archive_tools_missing", params={"tool": "zstd"})


# --- FakeExec -------------------------------------------------------------------------------------

def run(fake, argv, stdout_to=None):
    lines: list[str] = []
    code = asyncio.run(fake(argv, lines.append, stdout_to))
    return code, lines


def test_fake_tar_writes_an_archive_and_reports_totals(tmp_path):
    fake = FakeExec([])
    assert run(fake, ["tar", "--version"]) == (0, ["tar (GNU tar) 1.35"])
    out = tmp_path / "a.partial"
    code, lines = run(fake, ITEM_WRITE, str(out))
    assert code == 0 and out.read_bytes() == b"FAKE-TAR-ZST" and lines == ["Total bytes written: 10240 (10KiB, 1MiB/s)"]
    assert run(fake, ["tar", "--force-local", "--zstd", "-t", "-f", str(out)])[0] == 0
    fake.exit_codes = {"tar": 2}
    assert run(fake, ["tar", "--force-local", "--zstd", "-t", "-f", str(out)])[0] == 2


def test_fake_tar_writes_to_an_open_fd(tmp_path):
    import os
    fd = os.open(tmp_path / "b", os.O_WRONLY | os.O_CREAT | getattr(os, "O_BINARY", 0))
    try:
        assert run(FakeExec([]), ITEM_WRITE, fd)[0] == 0
    finally:
        os.close(fd)
    assert (tmp_path / "b").read_bytes() == b"FAKE-TAR-ZST"


def test_fake_blkid_reads_the_filesystem_type():
    fake = FakeExec([Device(device="/dev/sda1", uuid="U", label="L", filesystem="vfat")])
    assert run(fake, ["blkid", "-s", "TYPE", "-o", "value", "/dev/sda1"]) == (0, ["vfat"])
    assert run(fake, ["blkid", "-s", "TYPE", "-o", "value", "/dev/sdz9"])[0] == 2
    fake.on_call = lambda argv: 7
    assert run(fake, ["blkid", "-s", "TYPE", "-o", "value", "/dev/sda1"]) == (7, [])


ITEM_WRITE = ["tar", "--force-local", "-c", "--zstd", "--totals", "-f", "-", "-C", "/homeassistant", "."]


# --- overlap --------------------------------------------------------------------------------------

def add(store, **kw) -> Item:
    base = {"id": "x1", "name": "extra", "type": "rsync", "source": "/media/music", "target_id": "tg3",
            "target_path": "music", "schedule": "0 1 * * *", "compress": True}
    item = Item(**{**base, **kw})
    store.cfg.config.items.append(item)
    return item


def codes(store, item):
    return [(c.level, c.message.code) for c in store.check_item(item).checks if c.message.code.startswith("overlap")]


def archived(store, item):
    """The footprint really comes from the archive step, not the fallback."""
    assert [s.role for s in store.plan_for(item).steps if s.role == "archive"] == ["archive"]
    return item


def test_an_archive_and_a_mirror_in_one_folder_warn_like_two_mirrors(posix_store):
    store = posix_store
    assert codes(store, archived(store, add(store, source="/media/other"))) == [("warning", "overlap_shared")]


def test_an_archive_of_the_same_source_into_the_same_folder_is_a_duplicate(posix_store):
    store = posix_store
    assert codes(store, archived(store, add(store))) == [("warning", "overlap_duplicate")]


def test_an_archive_never_deletes(posix_store):
    store = posix_store
    assert codes(store, archived(store, add(store, target_path="music/classical"))) == [("warning", "overlap_shared")]
    # refused (compress with delete): the fallback footprint does not delete either
    assert codes(store, add(store, id="x2", delete=True)) == [("warning", "overlap_duplicate"),
                                                              ("warning", "overlap_shared")]
