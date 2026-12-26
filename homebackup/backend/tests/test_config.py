import asyncio
import os
import sys

import pytest
import yaml

from homebackup.config import ConfigFile
from homebackup.models import Target, TargetIn
from homebackup.store import Store


def test_roundtrip_and_restart(tmp_path, store):
    saved = asyncio.run(store.save_target(TargetIn(
        name="nas2", kind="share", protocol="smb", host="nas", share="b", username="u", password="s3cret",
        rsync_flags="-rt", min_free_bytes=0)))
    raw = (tmp_path / "homebackup.yaml").read_text()
    assert "nas2" in raw and "s3cret" not in raw and "time_zone" not in raw
    again = Store.demo(tmp_path, rsync_seconds=0, start_running=False)  # same folder: a restart
    assert again.targets[saved.id].name == "nas2" and again.cfg.has_password(saved.id)


def test_credentials_file_is_private(tmp_path):
    cfg = ConfigFile(tmp_path / "c.yaml", tmp_path / "secrets")
    cfg.set_password(Target(id="tg9", name="x", kind="share", username="u", rsync_flags="", min_free_bytes=0), "pw")
    p = cfg.cred_path("tg9")
    assert p.read_text() == "username=u\npassword=pw\n"
    if os.name == "posix":
        assert oct(p.stat().st_mode & 0o777) == "0o600"


def test_credentials_file_is_created_private_never_chmodded_later(tmp_path, monkeypatch):
    opened = []
    real_open = os.open
    monkeypatch.setattr(os, "open", lambda path, flags, mode=0o777:
                        opened.append((flags, mode)) or real_open(path, flags, mode))
    monkeypatch.setattr(os, "chmod", lambda *a, **k: pytest.fail("chmod after writing leaves a window"))
    cfg = ConfigFile(tmp_path / "c.yaml", tmp_path / "secrets")
    target = Target(id="tg9", name="x", kind="share", username="u", rsync_flags="", min_free_bytes=0)
    cfg.set_password(target, "pw")
    cfg.set_password(target, "pw2")  # replacing an existing file works too
    excl = os.O_CREAT | os.O_EXCL | os.O_WRONLY
    assert [(f & excl, m) for f, m in opened] == [(excl, 0o600)] * 2
    assert cfg.cred_path("tg9").read_text() == "username=u\npassword=pw2\n"
    assert [p.name for p in (tmp_path / "secrets").iterdir()] == ["tg9.cred"]


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX file modes")
def test_credentials_file_is_0600_before_it_gets_its_name(tmp_path, monkeypatch):
    modes = []
    real_replace = os.replace
    monkeypatch.setattr(os, "replace",
                        lambda src, dst: modes.append(os.stat(src).st_mode & 0o777) or real_replace(src, dst))
    old = os.umask(0)
    try:
        cfg = ConfigFile(tmp_path / "c.yaml", tmp_path / "secrets")
        cfg.set_password(Target(id="tg9", name="x", kind="share", rsync_flags="", min_free_bytes=0), "pw")
    finally:
        os.umask(old)
    assert modes == [0o600] and cfg.cred_path("tg9").stat().st_mode & 0o777 == 0o600


def test_start_up_sweeps_leftover_run_temp_folders_only(tmp_path):
    left = tmp_path / "tmp" / "it5-20261208-abcd"
    left.mkdir(parents=True)
    (left / "recent.raw").write_bytes(b"x")
    (tmp_path / "keep.txt").write_text("keep")
    Store.demo(tmp_path, rsync_seconds=0, start_running=False)
    assert not (tmp_path / "tmp").exists() and (tmp_path / "keep.txt").read_text() == "keep"


@pytest.mark.skipif(sys.platform == "win32", reason="symlinks need privileges on Windows")
def test_start_up_sweep_does_not_follow_links_out_of_the_tmp_folder(tmp_path):
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "precious").write_text("x")
    (tmp_path / "tmp").mkdir()
    (tmp_path / "tmp" / "link").symlink_to(outside)
    Store.demo(tmp_path, rsync_seconds=0, start_running=False)
    assert (outside / "precious").exists() and not (tmp_path / "tmp" / "link").exists()


def test_invalid_file_keeps_last_good_config(tmp_path, store):
    path = tmp_path / "homebackup.yaml"
    good = path.read_text()
    data = yaml.safe_load(good)
    data["items"][0]["target_id"] = "nope"
    path.write_text(yaml.safe_dump(data))
    status = store.reload_config()
    assert not status.valid and "unknown target" in status.error and status.items == 5
    path.write_text("items: [")
    assert not store.reload_config().valid
    path.write_text(good)
    assert store.reload_config().valid


def test_ui_save_refused_while_the_file_on_disk_is_invalid(tmp_path, store):
    import pytest

    from homebackup.config import ConfigInvalid
    (tmp_path / "homebackup.yaml").write_text("items: [")
    store.reload_config()
    with pytest.raises(ConfigInvalid):
        store.save_settings(store.settings)
    assert (tmp_path / "homebackup.yaml").read_text() == "items: ["  # the user's edit is untouched
