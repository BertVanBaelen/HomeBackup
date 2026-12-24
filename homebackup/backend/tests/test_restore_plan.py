"""What may be restored, the plan of a restore, and what its dry run says."""

import os
import shutil
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest
from helpers import backed_up, load_approved

from homebackup import restore
from homebackup.models import Item, Message, RestoreSpace, Target
from homebackup.restore import (
    Compare,
    destination,
    flags,
    paths,
    read_compare,
    read_list,
    restorable,
    restore_plan,
    space_error,
    spaces,
)

FIXTURES = Path(__file__).parent / "fixtures" / "types"
GIB = 1024**3
posix = pytest.mark.skipif(os.name == "nt", reason="POSIX file semantics")


@pytest.fixture
def s(store):
    """The demo store without items; tg1 = exFAT stick, tg2 = ext4 drive with -a, tg3 = SMB share."""
    store.cfg.config.items = []
    store.mount_root = Path("/mnt/hb")  # the backup policy takes no drive letter for an archive
    return store


def add(s, item_id="d", good=True, **kw) -> Item:
    item = Item(**{"id": item_id, "name": f"n-{item_id}", "source": "/share/documents", "target_id": "tg2",
                   "target_path": item_id, "schedule": "0 1 * * *"} | kw)
    s.cfg.config.items.append(item)
    if good:
        backed_up(s, item_id)
    return item


def change(s, item_id, **kw):
    s.cfg.config.items = [i.model_copy(update=kw) if i.id == item_id else i for i in s.cfg.config.items]


def rows(s, target_id="tg2"):
    return {r.item_id: r for r in restorable(s, s.targets[target_id])}


def code(s, item_id="d", target_id="tg2"):
    m = rows(s, target_id)[item_id].message
    return m and m.code


def notes(s, item_id="d", target_id="tg2"):
    return [n.code for n in rows(s, target_id)[item_id].notes]


# --- which items -----------------------------------------------------------------------------------------------------
def test_every_item_of_the_target_in_config_order_and_nothing_runs(s):
    add(s, "b")
    add(s, "a", enabled=False)
    add(s, "other", target_id="tg3")
    calls = len(s.exec.calls)
    assert [(r.item_id, r.ticked, r.message) for r in restorable(s, s.targets["tg2"])] == [
        ("b", True, None), ("a", True, None)]
    assert len(s.exec.calls) == calls


def test_a_user_type_is_restored_by_hand_even_when_never_backed_up(s):
    s.types |= load_approved(FIXTURES)
    add(s, type="copy-excluding", good=False)
    r = rows(s)["d"]
    assert r.message == Message(code="restore_by_hand", params={"type": "copy-excluding"}) and not r.ticked


def test_never_backed_up_comes_before_the_archive_tools(s):
    s.archive_problem = Message(code="archive_tools_missing", params={"tool": "tar"})
    add(s, compress=True, good=False)
    assert code(s) == "restore_never_backed_up"


def test_a_failure_or_a_dry_run_is_not_a_backup(s):
    add(s, good=False)
    backed_up(s, "d", status="failure")
    backed_up(s, "d", trigger="dry_run")
    assert code(s) == "restore_never_backed_up"


def test_missing_archive_tools_refuse_compressed_items_only(s):
    add(s, compress=True)
    add(s, "m")
    s.archive_problem = Message(code="archive_tools_missing", params={"tool": "tar"})
    change(s, "d", source="/share/other")  # also changed: the tools come first
    assert code(s) == "archive_tools_missing" and code(s, "m") is None


@posix
def test_a_source_that_resolves_outside_its_root(s, tmp_path):
    add(s, source="/share/link")
    (s.sources["/share"] / "link").symlink_to(tmp_path)
    change(s, "d", target_path="moved")  # also changed: the source comes first
    assert rows(s)["d"].message == Message(code="source_resolves_outside_roots", params={"source": "/share/link"})


@pytest.mark.parametrize("new", [{"source": "/share/scans"}, {"target_path": "e"}, {"compress": True},
                                 {"source": "/share"}])
def test_a_changed_item(s, new):
    add(s)
    change(s, "d", **new)
    assert code(s) == "restore_item_changed"


def test_moved_to_another_target_or_compress_turned_off(s):
    add(s)
    change(s, "d", target_id="tg3")
    assert code(s, target_id="tg3") == "restore_item_changed"
    add(s, "z", compress=True)
    assert code(s, "z") is None
    change(s, "z", compress=False)
    assert code(s, "z") == "restore_item_changed"


@pytest.mark.parametrize("new", [{"source": "/share/scans"}, {"target_path": "e"}])
def test_a_changed_compressed_item(s, new):
    add(s, compress=True)
    change(s, "d", **new)
    assert code(s) == "restore_item_changed"


def test_what_does_not_count_as_changed(s):
    add(s)
    change(s, "d", name="new", schedule="0 5 * * *", delete=True, target_path="./d", source="/share/documents/")
    add(s, "i", type="immich", source="/media/immich", immich_mode="full")
    change(s, "i", include_thumbs=True, delete=True)
    assert code(s) is None and code(s, "i") is None
    change(s, "i", immich_mode="recent", delete=False)
    assert code(s, "i") is None


def test_a_good_run_without_steps_and_only_the_newest_good_run_counts(s):
    add(s)
    backed_up(s, "d", status="failure", steps=[])
    assert code(s) is None
    backed_up(s, "d", status="warning", steps=[])
    assert code(s) == "restore_item_changed"


def test_a_backup_made_by_a_user_type_is_not_the_layout_of_a_built_in(s):
    s.types |= load_approved(FIXTURES)
    add(s, type="copy-excluding")
    change(s, "d", type="rsync")
    assert code(s) == "restore_item_changed"


def test_settings_that_make_no_plan_say_why(s):
    add(s, compress=True)
    change(s, "d", delete=True)
    assert code(s) == "compress_delete"


@pytest.mark.parametrize("compress", [False, True])
def test_a_deleted_source_folder_is_the_normal_case(s, compress):
    add(s, source="/share/documents", compress=compress)
    shutil.rmtree(s.sources["/share"] / "documents")
    r = rows(s)["d"]
    assert r.message is None and r.ticked
    assert Message(code="restore_note_creates", params={"path": "/share/documents"}) in r.notes
    assert restore_plan(s, s.targets["tg2"], [s.items["d"]], "r1", False).error is None


def test_a_deleted_immich_folder_too(s):
    add(s, type="immich", source="/media/immich", immich_mode="full", delete=True)
    shutil.rmtree(s.sources["/media"])
    assert code(s) is None and "restore_note_creates" in notes(s)


# --- overlap ---------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("folder", ["docs", "docs/x", "."])
@pytest.mark.parametrize("enabled", [True, False])
def test_overlapping_mirrors_are_both_refused(s, folder, enabled):
    add(s, "a", target_path="docs/x" if folder == "." else "docs")
    add(s, "b", target_path="docs" if folder == "." else folder, enabled=enabled)
    assert [(r.message.code, r.message.params["item"]) for r in rows(s).values()] == [
        ("restore_overlap", "n-b"), ("restore_overlap", "n-a")]
    assert rows(s)["a"].message.params["path"] == ("/docs" if folder == "." else f"/{folder}")


@pytest.mark.parametrize("target, refused", [("tg1", True), ("tg3", True), ("tg2", False)])
def test_overlap_follows_the_file_system_on_case(s, target, refused):
    add(s, "a", target_path="Docs", target_id=target)
    add(s, "b", target_path="docs/x", target_id=target)
    assert {code(s, i, target) for i in "ab"} == {"restore_overlap" if refused else None}


@pytest.mark.parametrize("folder, refused", [("docs/in", True), ("docs/in/x", True), ("docs", False), ("/", False)])
def test_a_compressed_item_only_harms_a_mirror_in_or_above_its_folder(s, folder, refused):
    add(s, "m", target_path="docs/in")
    add(s, "z", target_path=folder, compress=True)
    assert code(s, "m") == ("restore_overlap" if refused else None)
    assert code(s, "z") is None


def test_siblings_and_other_targets_do_not_overlap(s):
    add(s, "a", target_path="docs")
    add(s, "b", target_path="docs2")
    add(s, "c", target_path="docs", target_id="tg3")
    assert code(s, "a") is None and code(s, "b") is None and code(s, "c", "tg3") is None


def test_a_user_type_that_writes_into_the_folder(s):
    s.types |= load_approved(FIXTURES)
    add(s, "a", target_path="docs")
    add(s, "u", target_path="docs/u", type="db-first", good=False)
    assert rows(s)["a"].message == Message(code="restore_overlap", params={"item": "n-u", "path": "/docs/u/dumps"})


# --- ticked, notes, dates --------------------------------------------------------------------------------------------
@pytest.mark.parametrize("source, ticked", [("/share/documents", True), ("/homeassistant", False),
                                            ("/homeassistant/blueprints", False)])
def test_the_ha_config_folder_starts_unticked(s, source, ticked):
    add(s, source=source)
    assert rows(s)["d"].ticked is ticked
    assert notes(s) == ([] if ticked else ["restore_note_ha"]) + ["restore_note_old_files"]


@pytest.mark.parametrize("mode, expected", [("full", ["restore_note_immich"]), ("recent", ["restore_note_immich",
                                            "restore_note_recent"]), (None, ["restore_note_immich", "restore_note_recent"])])
def test_immich_starts_unticked(s, mode, expected):
    add(s, type="immich", source="/media/immich", immich_mode=mode)
    assert not rows(s)["d"].ticked and notes(s) == [*expected, "restore_note_old_files"]


def test_notes_on_owners_and_delete(s):
    add(s, "x", target_id="tg3", delete=True)
    add(s, "z", target_id="tg3", compress=True)
    assert notes(s, "x", "tg3") == ["restore_note_owners", "restore_note_delete"]
    assert notes(s, "z", "tg3") == []  # an archive holds one moment: no older files in it


def test_with_delete_off_the_backup_can_bring_old_files_back(s):
    add(s, target_id="tg3")
    assert notes(s, "d", "tg3") == ["restore_note_owners", "restore_note_old_files"]


def test_backup_at_is_the_good_run_and_last_run_the_newest_real_one(s):
    add(s, good=False)
    good = backed_up(s, "d", status="warning")
    bad = backed_up(s, "d", status="failure", started=good.started + timedelta(hours=1))
    backed_up(s, "d", trigger="dry_run", started=good.started + timedelta(hours=2))
    backed_up(s, "d", status="running", started=good.started + timedelta(hours=3))
    r = rows(s)["d"]
    assert r.backup_at == good.started and r.last_run.id == bad.id
    assert (r.name, r.source, r.archive) == ("n-d", "/share/documents", False)


# --- flags, folders, plan --------------------------------------------------------------------------------------------
BASE = ["-r", "-t", "-l", "--safe-links"]
OWNERS = ["-p", "-o", "-g", "--numeric-ids", "--chmod=ug-s"]


@pytest.mark.parametrize("own, mirror", [
    ("-a", OWNERS), ("-rt --no-perms --no-owner --no-group --modify-window=2", ["--modify-window=2"]),
    ("-a --no-owner", []), ("-rltpgo", []), ("-Ha", OWNERS), ("--archive", OWNERS),
    ("-rt --modify-window=-1", ["--modify-window=-1"]), ("-r --acls", [])])
def test_flags(own, mirror):
    t = Target(name="t", kind="drive", rsync_flags=own, min_free_bytes=0)
    assert flags(t, False) == [*BASE, *mirror]
    assert flags(t, True) == [*BASE, *OWNERS, "-H"]


def test_destination(s):
    root = s.sources["/share"].resolve()
    assert destination(s, add(s, "a", source="/share/no/such", good=False)) == (root, "no/such")
    assert destination(s, add(s, "b", source="/share/", good=False)) == (root, "")


def plan(s, *ids, target="tg2", dry_run=False):
    p = restore_plan(s, s.targets[target], [s.items[i] for i in ids], "r1", dry_run)
    assert p.error is None
    return p.steps


def test_the_steps_of_a_mirror_item(s):
    add(s)
    mp, dest = f"{s.mount_root.as_posix()}/tg2", (s.sources["/share"].resolve() / "documents").as_posix()
    undo = (s.cfg.path.parent / "restore-undo" / "r1" / "d").as_posix()
    ends = ["--exclude=/d.tar.zst*", f"{mp}/d/", f"{dest}/"]
    dry, real = plan(s, "d", dry_run=True), plan(s, "d")
    assert [(x.role, x.item_id) for x in dry] == [(None, None), ("mount", None), ("compare", "d"), ("umount", None)]
    assert [x.role for x in real] == [None, "mount", "compare", "copy", "umount"]
    assert [x.n for x in real] == [1, 2, 3, 4, 5] and {x.origin for x in real} == {"core"}
    compare = ["rsync", *BASE, *OWNERS, "--dry-run", "--out-format=%i %l %n", "--stats", *ends]
    assert dry[2].argv == real[2].argv == compare
    assert real[3].argv == ["rsync", *BASE, *OWNERS, "--info=progress2", "--outbuf=L", "--stats", "--backup",
                            f"--backup-dir={undo}", *ends]
    assert real[3].title == Message(code="step_restore_copy", params={"item": "n-d"})
    assert real[4].argv == ["umount", mp]


def test_the_steps_of_an_archive_item(s):
    add(s, compress=True)
    archive = f"{s.mount_root.as_posix()}/tg2/d/d.tar.zst"
    undo, staging = (p.as_posix() for p in paths(s, "r1", s.items["d"]))
    assert staging == (s.data_dir / "tmp" / "r1" / "d").as_posix()
    dest = (s.sources["/share"].resolve() / "documents").as_posix()
    tar = ["tar", "--force-local", "--zstd"]
    dry, real = plan(s, "d", dry_run=True), plan(s, "d")
    assert [x.role for x in dry] == [None, "mount", "list", "umount"]
    assert dry[2].argv == [*tar, "-t", "-v", "--numeric-owner", "-f", archive]
    assert [x.role for x in real] == [None, "mount", "extract", "compare", "copy", "umount"]
    assert real[2].argv == [*tar, "-x", "--numeric-owner", "-f", archive, "-C", staging]
    assert real[3].argv == ["rsync", *BASE, *OWNERS, "-H", "--dry-run", "--out-format=%i %l %n", "--stats",
                            f"{staging}/", f"{dest}/"]
    assert real[4].argv[-3:] == [f"--backup-dir={undo}", f"{staging}/", f"{dest}/"]


@pytest.mark.parametrize("target", ["tg1", "tg2", "tg3"])
def test_one_read_only_mount_for_all_items_oldest_backup_first(s, target):
    now = s.clock()
    for item_id, days in (("new", 1), ("old", 9), ("mid", 5)):
        add(s, item_id, target_id=target, good=False)
        backed_up(s, item_id, started=now - timedelta(days=days))
    steps = plan(s, "new", "old", "mid", target=target)
    mounts = [x for x in steps if x.argv[0] == "mount"]
    options = mounts[0].argv[mounts[0].argv.index("-o") + 1].split(",")
    assert len(mounts) == 1 and "ro" in options and "rw" not in options
    assert [x.item_id for x in steps if x.item_id] == ["old", "old", "mid", "mid", "new", "new"]
    assert steps[-1].role == "umount" and not {"find", "df"} & {x.argv[0] for x in steps}


def test_a_hand_edited_item_id_never_becomes_a_path(s):
    item = add(s, "../x y", target_path="docs")
    undo, staging = paths(s, "r1", item)
    assert undo.parent == s.cfg.path.parent / "restore-undo" / "r1" and staging.parent == s.data_dir / "tmp" / "r1"
    assert ".." not in undo.name and ".." not in staging.name
    assert not any(a.startswith("--exclude") for x in plan(s, item.id) for a in x.argv)


@pytest.mark.parametrize("folder, below", [("/", ""), ("./docs", "/docs"), ("a//b", "/a/b"), (".", "")])
def test_a_hand_edited_target_path_is_tidied(s, folder, below):
    add(s, "m", target_path=folder, good=False)
    backed_up(s, "m", steps=[])  # a mirror cannot be backed up to the target's root: restore_plan must cope all the same
    add(s, "z", target_path=folder, compress=True)
    src = f"{s.mount_root.as_posix()}/tg2{below}"
    steps = plan(s, "m", "z")
    assert {x.argv[-2] for x in steps if x.item_id == "m"} == {f"{src}/"}
    assert next(x for x in steps if x.role == "extract").argv[-3] == f"{src}/z.tar.zst"
    assert code(s, "z") is None


def test_a_policy_refusal_gives_no_steps(s):
    add(s)
    target = s.targets["tg2"].model_copy(update={"rsync_flags": "-a --modify-window=12345"})
    p = restore_plan(s, target, [s.items["d"]], "r1", True)
    assert p.steps == [] and p.error.code == "argv_not_allowed" and p.error.params["option"] == "--modify-window=12345"


# --- the dry run's output --------------------------------------------------------------------------------------------
@pytest.fixture
def compare(tmp_path):
    dest = tmp_path / "dest"
    dest.mkdir()

    def run(*lines: bytes, transferred: bytes | None = None):
        n = sum(line.startswith(b">f") for line in lines)
        stats = b"\nNumber of files: 9\nNumber of regular files transferred: %s\n" % (transferred or b"%d" % n)
        raw = tmp_path / "raw"
        raw.write_bytes(b"".join(line + b"\n" for line in lines) + stats)
        return read_compare(raw, dest.as_posix())

    run.dest = dest
    return run


def test_compare_counts_new_and_replaced(compare):
    for name in ("b", "c", "h"):
        (compare.dest / name).write_text("old")
    assert compare(b".d..t...... 4096 ./", b">f+++++++++ 5 a", b">f.st...... 7 b", b"cL+++++++++ 1 l", b"cLc.t...... 1 c",
                   b"hf+++++++++ 9 h2", b"hf..t...... 9 h", b"cd+++++++++ 4096 sub/", b">f+++++++++ 1 sub/x",
                   b".f...p..... 5 b") == Compare(create=4, replace=3, bytes=13, old_bytes=9, blocked=None)


def test_a_file_that_becomes_a_folder_is_replaced(compare):
    (compare.dest / "f").write_text("old")
    (compare.dest / "kept").mkdir()
    assert compare(b"cd+++++++++ 4096 f/", b">f+++++++++ 5 f/x", b"cd..t...... 4096 kept/") == Compare(1, 1, 5, 3, None)


def test_compare_with_a_missing_destination(compare):
    compare.dest.rmdir()
    assert compare(b"cd+++++++++ 4096 ./", b">f+++++++++ 5 a") == Compare(1, 0, 5, 0, None)


@posix
def test_compare_names(compare):
    for name in ("nl\nx", "é", "\\#012", "two  words "):
        (compare.dest / name).write_text("old")
    got = compare(rb">f.st...... 1 nl\#012x", ">f.st...... 1 é".encode(), rb">f.st...... 1 \#303\#251",
                  rb">f.st...... 1 \#134#012", b">f.st...... 1 two  words ", rb">f+++++++++ 1 \#012")
    assert (got.create, got.replace, got.old_bytes) == (1, 5, 15)


@posix
@pytest.mark.parametrize("target, blocked", [("/etc", True), ("../x", True), ("a/../b", True), ("a", False),
                                             ("a..b", False)])
@pytest.mark.parametrize("line", [b">f+++++++++ 5 rel", b"cL+++++++++ 5 rel", b"cd+++++++++ 5 rel/", b"hf+++++++++ 5 rel"])
def test_a_link_that_would_be_lost_blocks(compare, target, blocked, line):
    (compare.dest / "rel").symlink_to(target)
    got = compare(line)
    assert got.blocked == (f"{compare.dest.as_posix()}/rel" if blocked else None)
    assert got.old_bytes == 0 and got.replace == 1


@posix
def test_a_link_that_stays_does_not_block(compare):
    (compare.dest / "l").symlink_to("../x")
    assert compare(b".L..t...... 4 l").blocked is None


@posix
def test_files_below_a_replaced_link_are_new(compare):
    (compare.dest / "other" / "deep").mkdir(parents=True)
    (compare.dest / "other" / "x").write_text("old")
    (compare.dest / "other" / "deep" / "l").symlink_to("/etc")
    (compare.dest / "sub").symlink_to("other")
    assert compare(b"cd+++++++++ 1 sub/", b">f+++++++++ 5 sub/x", b"cd+++++++++ 1 sub/deep/",
                   b">f+++++++++ 5 sub/deep/l") == Compare(2, 1, 10, 0, None)


def test_compare_is_unknown_without_a_matching_total(compare, tmp_path):
    assert compare(b">f+++++++++ 5 a", transferred=b"2") is None
    assert compare(transferred=b"1") is None
    raw = tmp_path / "cut"
    raw.write_bytes(b">f+++++++++ 5 a\n>f+++++++++ 5 Number of regular files transferred: 2\n")
    assert read_compare(raw, compare.dest.as_posix()) is None
    assert read_compare(tmp_path / "none", compare.dest.as_posix()) is None


def test_compare_reads_thousands_separators(compare):
    lines = [b">f+++++++++ 1 f%d" % i for i in range(1234)]
    assert compare(*lines, transferred=b"1,234").create == 1234


def listing(tmp_path, *lines):
    raw = tmp_path / "list"
    raw.write_bytes(b"".join(line + b"\n" for line in lines))
    return read_list(raw)


GOOD = [b"drwxr-xr-x 0/0               0 2026-12-23 10:00 ./",
        b"-rw-r--r-- 1000/1000       12 2026-12-23 10:00 ./a b -> c",
        b"-rwsr-sr-t 0/0      5368709120 2026-12-23 10:00 ./sparse",
        b"hrw-r--r-- 0/0               0 2026-12-23 10:00 ./h link to ./a b",
        b"lrwxrwxrwx 0/0               0 2026-12-23 10:00 ./l -> a",
        b"crw-rw-rw- 0/0             8,1 2026-12-23 10:00 ./dev",
        b"prw-r--r-- 0/0               0 2026-12-23 10:00 ./fifo"]


def test_read_list(tmp_path):
    assert listing(tmp_path, *GOOD) == (3, 5 * GIB + 12)
    assert listing(tmp_path, *GOOD, b"what is this") is None
    assert read_list(tmp_path / "none") is None


# --- space -----------------------------------------------------------------------------------------------------------
def test_spaces(s, monkeypatch):
    monkeypatch.setattr(restore, "_measure", lambda p: (2, 70) if "two" in p else (1, 50))
    got = spaces(s, "/one/d", "/two/u", "/two/s", 10, 4, 0)
    assert [(r.folder, r.path, r.fs, r.need, r.free) for r in got] == [
        ("destination", "/one/d", 1, 10, 50), ("undo", "/two/u", 2, 4, 70), ("staging", "/two/s", 2, 10, 70)]
    assert [(r.folder, r.need) for r in spaces(s, "/one/d", "/one/u", None, 10, 4, 0)] == [("destination", 10), ("undo", 4)]
    # every new file rounds up to whole blocks
    assert [r.need for r in spaces(s, "/one/d", "/one/u", "/two/s", 10, 4, 3)] == [10 + 3 * 4096, 4, 10 + 3 * 4096]


def test_a_missing_folder_is_measured_at_its_nearest_parent(s, tmp_path, monkeypatch):
    asked = []
    monkeypatch.setattr(restore.shutil, "disk_usage", lambda p: asked.append(Path(p)) or SimpleNamespace(free=7))
    [row, _] = spaces(s, (tmp_path / "no" / "such").as_posix(), tmp_path.as_posix(), None, 1, 0, 0)
    assert asked == [tmp_path, tmp_path] and (row.free, row.fs) == (7, os.stat(tmp_path).st_dev)


def space(fs, need, free, path="/p"):
    return RestoreSpace(folder="undo", path=path, fs=fs, need=need, free=free)


def test_space_is_summed_per_file_system():
    same = [space(1, 2 * GIB, 5 * GIB, p) for p in ("/a", "/b", "/c")]
    assert space_error(same) == Message(code="restore_no_space",
                                        params={"path": "/a", "free": 5 * GIB, "min": 7 * GIB})
    assert space_error([space(n, 2 * GIB, 5 * GIB) for n in range(3)]) is None


def test_space_margin():
    assert space_error([space(1, 0, 0)]) is None and space_error([]) is None
    assert space_error([space(1, 1, GIB + 1)]) is None and space_error([space(1, 1, GIB)]) is not None
    assert space_error([space(1, 100 * GIB, 110 * GIB)]) is None
    assert space_error([space(1, 100 * GIB, 110 * GIB - 1)]).params["min"] == 110 * GIB
