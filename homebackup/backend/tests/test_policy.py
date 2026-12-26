from pathlib import Path

import pytest
from helpers import load_approved

from homebackup.fixtures import ITEMS, TARGETS
from homebackup.models import Item
from homebackup.plans import BUILTIN_TYPES, build_plan, load_types

TYPES = load_types([(BUILTIN_TYPES, True)])
BUILTIN = {t.id: t for t in TARGETS}
ITEM = Item(id="i1", name="n", type="mine", source="/media/docs", target_id="tg1", target_path="docs",
            schedule="0 0 * * *")


def plan_with(tmp_path: Path, argv, item=ITEM, target=None):
    d = tmp_path / "mine"
    d.mkdir(exist_ok=True)
    (d / "type.json").write_text('{"id": "mine", "name": "Mine"}')
    (d / "plan.py").write_text(f"def steps(item, ctx):\n    return [{{'title': 'x', 'argv': {argv!r}}}]\n")
    types = load_approved(tmp_path)
    return build_plan(item, target or TARGETS[0], types, Path("/mnt/hb"), "/data/secrets/x.cred", False, {})


OK_DST = "/mnt/hb/tg1/docs/"


def test_a_plain_user_rsync_passes(tmp_path):
    p = plan_with(tmp_path, ["rsync", "-a", "--delete", "--exclude=*.tmp", "/media/docs/", OK_DST])
    assert p.error is None


@pytest.mark.parametrize("argv", [
    ["rsync", "-e", "ssh", "/media/docs/", OK_DST],
    ["rsync", "-ae", "ssh", "/media/docs/", OK_DST],
    ["rsync", "--exclude", "pat", "/media/docs/", OK_DST],
    ["rsync", "--log-file=/data/x", "/media/docs/", OK_DST],
    ["rsync", "--backup-dir=/mnt/hb/tg1/old", "/media/docs/", OK_DST],
    ["rsync", "--remove-source-files", "/media/docs/", OK_DST],
    ["rsync", "--rsh=sh", "/media/docs/", OK_DST],
    ["rsync", "--filter=. /data/secrets/x", "/media/docs/", OK_DST],
    ["rsync", "-a", "host:/x", OK_DST],
    ["rsync", "-a", "rsync://host/x", OK_DST],
    ["rsync", "-a", "/media/other/", OK_DST],
    ["rsync", "-a", "/media/docs/../other/", OK_DST],
    ["rsync", "-a", "/mnt/hb/tg1/docs/", OK_DST],
    ["rsync", "-a", "--files-from", "/etc/passwd", "/media/docs/", OK_DST],
])
def test_refused_rsync_arguments(tmp_path, argv):
    p = plan_with(tmp_path, argv)
    assert p.error is not None and p.steps == []


@pytest.mark.parametrize("prog", ["mount", "umount", "blkid", "df", "rclone"])
def test_types_may_only_use_rsync_and_find(tmp_path, prog):
    assert plan_with(tmp_path, [prog, "/x"]).error.code == "program_not_allowed_for_type"


def test_unknown_program_keeps_its_old_code(tmp_path):
    assert plan_with(tmp_path, ["sh", "-c", "id"]).error.code == "program_not_allowed"


@pytest.mark.parametrize("argv", [
    ["find", "/media/docs", "-exec", "rm", "{}", ";"],
    ["find", "/media/docs", "-delete"],
    ["find", "/etc", "-type", "f"],
    ["find", "/media/docs/../../etc"],
])
def test_refused_find(tmp_path, argv):
    assert plan_with(tmp_path, argv).error is not None


def test_find_newermt_separate_value_still_passes(tmp_path):
    assert plan_with(tmp_path, ["find", "/media/docs", "-type", "f", "-newermt", "2026-01-01"]).error is None


@pytest.mark.parametrize("source", ["/data", "/config/x", "/etc", "/media/../data", "/", "/mediax"])
def test_source_outside_the_mapped_roots_is_refused_for_every_type(source):
    item = ITEMS[0].model_copy(update={"source": source})
    p = build_plan(item, TARGETS[1], TYPES, Path("/mnt/hb"), "/x")
    assert p.error.code == "source_outside_roots" and p.steps == []


def test_every_demo_item_passes_the_policy():
    for item in ITEMS:
        t = next(t for t in TARGETS if t.id == item.target_id)
        assert build_plan(item, t, TYPES, Path("/mnt/hb"), "/x").error is None, item.name
        assert build_plan(item, t, TYPES, Path("/mnt/hb"), "/x", True).error is None  # dry run


def test_immich_recent_and_full_pass_with_and_without_delete():
    for item in ITEMS:
        if item.type == "immich":
            for mode in ("recent", "full"):
                it = item.model_copy(update={"immich_mode": mode, "delete": mode == "full"})
                t = next(t for t in TARGETS if t.id == it.target_id)
                assert build_plan(it, t, TYPES, Path("/mnt/hb"), "/x").error is None


@pytest.mark.parametrize("flags", ["-a", "-rt --no-perms --no-owner --no-group --modify-window=2"])
def test_target_presets_pass(flags):
    t = TARGETS[0].model_copy(update={"rsync_flags": flags})
    assert build_plan(ITEMS[0], t, TYPES, Path("/mnt/hb"), "/x").error is None


@pytest.mark.parametrize("flags", ["-e ssh", "--modify-window 2", "--rsh=sh", "--log-file=/data/x"])
def test_target_flags_outside_the_allow_list_name_the_target(flags):
    t = TARGETS[0].model_copy(update={"rsync_flags": flags})
    p = build_plan(ITEMS[0], t, TYPES, Path("/mnt/hb"), "/x")
    assert p.error.code == "target_flags_not_allowed" and p.error.params["target"] == t.name
