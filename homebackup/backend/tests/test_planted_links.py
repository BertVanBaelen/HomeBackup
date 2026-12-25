"""The target is untrusted and the sources are writable: a link planted on the target never lets a backup out of it."""

import asyncio
import os
import shutil

import pytest

from homebackup import archive
from homebackup.archive import ArchiveError
from homebackup.models import Message
from homebackup.system import real_exec

posix = pytest.mark.skipif(os.name == "nt", reason="making a link needs a privilege on Windows")
real_rsync = pytest.mark.skipif(os.name == "nt" or not shutil.which("rsync"), reason="needs POSIX and rsync")
HA_CONFIG, IMMICH_FULL, IMMICH_RECENT = "it5", "it3", "it4"


@pytest.fixture
def outside(tmp_path):
    """Another source folder, with the only copy of a file."""
    d = tmp_path / "outside"
    d.mkdir()
    (d / "only-copy.txt").write_text("keep me")
    return d


def configure(store, item_id, **fields):
    items = store.cfg.config.items
    i = next(n for n, item in enumerate(items) if item.id == item_id)
    items[i] = items[i].model_copy(update=fields)


def plant(store, item_id, rel, outside):
    """The folder `rel` of the item's target is a link to `outside`."""
    shutil.rmtree(store.mount_root, ignore_errors=True)  # the demo already has a copy there
    link = store.mount_root / store.items[item_id].target_id / rel
    link.parent.mkdir(parents=True, exist_ok=True)
    link.symlink_to(outside)


def use_real_rsync(store):
    fake = store.exec

    async def hybrid(argv, on_line, stdout_to=None):
        if argv[0] != "rsync":
            return await fake(argv, on_line, stdout_to)
        real = str(store.sources["/homeassistant"])
        return await real_exec([a.replace("/homeassistant/", f"{real}/", 1) if a == "/homeassistant/" else a for a in argv],
                               on_line)

    store.exec = hybrid


def run(store, item_id, trigger="manual"):
    return asyncio.run(store.runner.execute(item_id, trigger))


@posix
@pytest.mark.parametrize("trigger", ["manual", "dry_run"])
@pytest.mark.parametrize("item_id, target_path, link", [
    (HA_CONFIG, "homeassistant", "homeassistant"),
    (HA_CONFIG, "a/b/c", "a"),
    (HA_CONFIG, "a/b/c", "a/b"),
    (IMMICH_FULL, "immich", "immich"),
    (IMMICH_FULL, "immich", "immich/backups"),
    (IMMICH_RECENT, "recent", "recent"),
    (IMMICH_RECENT, "recent", "recent/backups"),
    (IMMICH_RECENT, "recent", "recent/profile"),  # only the second rsync writes there: the first must not run either
])
def test_a_link_in_the_way_stops_the_run_before_any_copy(store, outside, trigger, item_id, target_path, link):
    configure(store, item_id, target_path=target_path)
    plant(store, item_id, link, outside)
    r = run(store, item_id, trigger)
    assert r.status == "failure" and r.message == Message(code="archive_folder_unsafe", params={"path": link})
    calls = [c[0] for c in store.exec.calls]
    assert "rsync" not in calls and calls[-1] == "umount"
    assert next(s for s in r.steps if s.argv[0] == "rsync").exit_code == -1  # shown as failed, not as "not run"
    assert [p.name for p in outside.iterdir()] == ["only-copy.txt"]


@real_rsync
@pytest.mark.parametrize("target_path, link", [("homeassistant", "homeassistant"), ("a/b", "a")])
def test_real_rsync_with_delete_leaves_the_linked_folder_alone(store, outside, target_path, link):
    configure(store, HA_CONFIG, target_path=target_path, delete=True)
    (outside / "b").mkdir()
    (outside / "b" / "deep.txt").write_text("keep me")
    plant(store, HA_CONFIG, link, outside)
    use_real_rsync(store)
    r = run(store, HA_CONFIG)
    assert sorted(p.relative_to(outside).as_posix() for p in outside.rglob("*")) == ["b", "b/deep.txt", "only-copy.txt"]
    assert r.message.code == "archive_folder_unsafe"


@real_rsync
def test_real_rsync_replaces_a_link_inside_the_item_folder(store, outside):
    """Below the item's folder rsync itself never follows: the check does not have to look there."""
    (store.sources["/homeassistant"] / "sub").mkdir(parents=True)
    (store.sources["/homeassistant"] / "sub" / "new.txt").write_text("new")
    configure(store, HA_CONFIG, delete=True)
    plant(store, HA_CONFIG, "homeassistant/sub", outside)
    use_real_rsync(store)
    assert run(store, HA_CONFIG).status == "success"
    assert [p.name for p in outside.iterdir()] == ["only-copy.txt"]
    copy = store.mount_root / "tg3" / "homeassistant" / "sub"
    assert not copy.is_symlink() and (copy / "new.txt").read_text() == "new"


def test_a_missing_folder_is_fine_and_is_not_created(tmp_path):
    (tmp_path / "a").mkdir()
    mount = tmp_path.as_posix()
    for path in ("a/", "a/b/c/", "x/y"):
        archive.refuse_links(mount, f"{mount}/{path}")
    assert [p.name for p in tmp_path.rglob("*")] == ["a"]


@pytest.mark.parametrize("path", ["{mount}/a/../b/", "{mount}/../other/", "/elsewhere/"])
def test_a_path_that_climbs_or_starts_elsewhere_is_refused(tmp_path, path):
    with pytest.raises(ArchiveError) as e:
        archive.refuse_links(tmp_path.as_posix(), path.format(mount=tmp_path.as_posix()))
    assert e.value.code == "archive_folder_unsafe"


@posix
def test_the_test_target_probe_never_writes_through_a_link(client, store, outside):
    victim = outside / "only-copy.txt"

    def plant_probe(argv):
        if argv[0] == "mount":
            os.symlink(victim, os.path.join(argv[-1], ".homebackup-probe"))

    store.exec.on_call = plant_probe
    client.post("/api/v1/targets/test", json={"id": "tg1", "name": "usb-stick", "kind": "drive", "find_by": "uuid",
                                              "ident": "3E4F-91AB", "filesystem": "exfat", "rsync_flags": "-rt",
                                              "min_free_bytes": 0})
    assert victim.read_text() == "keep me"
