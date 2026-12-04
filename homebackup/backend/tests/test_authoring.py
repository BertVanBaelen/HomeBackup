"""TYPES_AUTHORING.md is part of the contract: its examples run and its stated limits match the code."""

import re
from pathlib import Path

import pytest
from helpers import load_approved

from homebackup import policy, typeload
from homebackup.models import Item, Target
from homebackup.plans import build_plan

DOC = (Path(__file__).parents[2] / "TYPES_AUTHORING.md").read_text(encoding="utf-8")
EXAMPLES = Path(__file__).parent / "fixtures" / "types"
TYPES = load_approved(EXAMPLES)
DRIVE = Target(id="tg1", name="usb", kind="drive", filesystem="exfat", find_by="uuid", ident="3E4F-91AB",
               rsync_flags="-rt --no-perms", min_free_bytes=0)
ITEM = Item(id="a", name="app", source="/media/app", target_id="tg1", target_path="app", schedule="0 3 * * *")


def plan(type_id, **kw):
    return build_plan(ITEM.model_copy(update={"type": type_id}), DRIVE, TYPES, Path("/mnt/hb"), "/x", **kw)


@pytest.mark.parametrize("name", ["copy-excluding", "db-first", "recent-files", "with-folders"])
def test_working_examples_load_and_plan(name):
    assert TYPES[name].meta.state == "ok"
    p = plan(name)
    assert p.error is None, p.error
    assert [s.origin for s in p.steps].count(name) >= 1


def test_the_refused_example_is_refused_with_the_documented_error():
    p = plan("refused-example")
    assert p.error.code == "program_not_allowed" and p.error.params["program"] == "rm"
    assert "rm" in DOC and "The plan uses rm, which is not allowed." in DOC


def test_every_example_plan_is_quoted_in_the_document():
    for f in EXAMPLES.glob("*/plan.py"):
        assert f.read_text(encoding="utf-8") in DOC, f.parent.name


def test_documented_limits_match_the_code():
    assert typeload.ID_RE.pattern in DOC
    assert typeload.CONTRACT == 1 and "`contract: 1`" in DOC
    assert f"{typeload.MAX_JSON // 1024} KiB" in DOC and f"{typeload.MAX_CODE // 1024} KiB" in DOC
    assert f"{int(typeload.TYPE_TIMEOUT)} second" in DOC
    assert all(r in DOC for r in policy.SOURCE_ROOTS)
    for ident in typeload.BUILTIN_IDS:
        assert f"`{ident}`" in DOC


def test_documented_rsync_options_are_exactly_the_allow_list():
    allowed = set(re.findall(r"--[a-z][a-z0-9-]*", DOC.split("Allowed long options:")[1].split("(and")[0]))
    assert allowed == {f"--{o}" for o in policy.RSYNC_FLAGS}
    shorts = DOC.split("Allowed short flags: `")[1].split("`")[0].split()
    assert set(shorts) == set(policy.RSYNC_SHORT)
    valued = DOC.split("Valued options must use `=`:")[1].split(".")[0]
    assert set(re.findall(r"--([a-z-]+)=", valued)) == policy.RSYNC_VALUED
