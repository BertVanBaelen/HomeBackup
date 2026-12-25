"""The add-on version lives in config.yaml; the other files that carry one must say the same (release task 3.3).
At run time the image passes it in as BUILD_VERSION (Dockerfile), so main.py has no copy of its own."""
import json
import tomllib
from pathlib import Path

import yaml

ADDON = Path(__file__).resolve().parents[2]


def test_the_source_folders_are_mapped_read_write_for_restore():
    maps = yaml.safe_load((ADDON / "config.yaml").read_text(encoding="utf-8"))["map"]
    assert {"homeassistant_config:rw", "backup:rw", "media:rw", "share:rw"} <= set(maps)


def test_every_copy_of_the_version_agrees_with_config_yaml():
    version = yaml.safe_load((ADDON / "config.yaml").read_text(encoding="utf-8"))["version"]
    copies = {
        "backend/pyproject.toml": tomllib.loads((ADDON / "backend/pyproject.toml").read_text(encoding="utf-8"))["project"]["version"],
        "frontend/package.json": json.loads((ADDON / "frontend/package.json").read_text(encoding="utf-8"))["version"],
        "frontend/package-lock.json": json.loads((ADDON / "frontend/package-lock.json").read_text(encoding="utf-8"))["version"],
        "frontend/src/api/openapi.json": json.loads(
            (ADDON / "frontend/src/api/openapi.json").read_text(encoding="utf-8"))["info"]["version"],
    }
    assert copies == dict.fromkeys(copies, version), f"config.yaml says {version}; a release bumps all of these"
