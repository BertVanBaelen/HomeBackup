"""Items, targets and settings in a hand-editable YAML file; share passwords in /data/secrets."""

import os
import uuid
from pathlib import Path

import yaml
from pydantic import BaseModel, Field, ValidationError

from .cloud import target_error
from .leaving import look
from .models import Ack, Item, Message, Settings, Target

SCHEMA_VERSION = 3  # bump on every schema change (test_upgrade checks it against a snapshot)
WARNINGS_SINCE = 3  # the first version that asks before data leaves


class ConfigInvalid(Exception):
    """The file on disk is invalid: saving would overwrite the user's hand edits."""


class Config(BaseModel):
    version: int = Field(SCHEMA_VERSION, ge=1, le=SCHEMA_VERSION)
    settings: Settings = Settings()
    targets: list[Target] = []
    items: list[Item] = []


class ConfigFile:
    def __init__(self, path: Path, secrets_dir: Path):
        self.path = path
        self.secrets_dir = secrets_dir
        self.config = Config()
        self.error: str | None = None
        self.message: Message | None = None  # set when the error has a translatable reason

    def load(self) -> bool:
        """Read the file. An invalid file keeps the last good config (at start-up: an empty one) and records the error."""
        self.message = None
        if not self.path.exists():
            self.error = None
            return True
        try:
            data = yaml.safe_load(self.path.read_text(encoding="utf-8")) or {}
            found = data.get("version") if isinstance(data, dict) else None
            if type(found) is int and found > SCHEMA_VERSION:  # written by a newer HomeBackup: never load or overwrite
                self.message = Message(code="config_newer", params={"found": found, "supported": SCHEMA_VERSION})
                raise ValueError(f"written by a newer HomeBackup (config version {found}; "
                                 f"this version reads up to {SCHEMA_VERSION})")
            cfg = Config.model_validate(data)
            _check_refs(cfg)
            for t in cfg.targets:
                if problem := target_error(t):
                    self.message = problem
                    raise ValueError(f"target {t.name}: {problem.code}")
            if type(found) is int and found < WARNINGS_SINCE:
                _grandfather(cfg)
        except (yaml.YAMLError, ValidationError, ValueError) as e:
            self.error = str(e).splitlines()[0] if isinstance(e, ValidationError) else str(e)
            if isinstance(e, ValidationError):
                err = e.errors()[0]
                self.error = f"{'.'.join(str(p) for p in err['loc'])}: {err['msg']}"
            return False
        self.config, self.error = cfg, None
        return True

    def check_writable(self):
        """Call before changing the config in memory: a refused save must not leave unsaved changes running."""
        if self.error:
            raise ConfigInvalid(self.error)

    def save(self):
        self.check_writable()
        _check_refs(self.config)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        data = self.config.model_dump(mode="json", exclude={"settings": {"time_zone"}})
        data["version"] = SCHEMA_VERSION  # what this code writes, whatever the file said: the downgrade guard relies on it
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text("# HomeBackup config. Edit by hand if you like, then use Settings > Check again.\n"
                       + yaml.safe_dump(data, sort_keys=False, allow_unicode=True), encoding="utf-8")
        os.replace(tmp, self.path)  # atomic: a reader never sees a half-written file

    # --- secrets -------------------------------------------------------------------------
    def cred_path(self, target_id: str) -> Path:
        return self.secrets_dir / f"{target_id}.cred"

    def has_password(self, target: Target) -> bool:
        return self.secret(target) is not None

    def secret(self, target: Target) -> str | None:
        """What set_password stored for this kind of target, or None."""
        try:
            text = self.cred_path(target.id).read_text(encoding="utf-8")
        except FileNotFoundError:
            return None
        line, key = text.partition("\n")[2], _secret_key(target)  # the first line is the user name
        return line.removeprefix(key).removesuffix("\n") if line.startswith(key) else None

    def set_password(self, target: Target, password: str):
        """Writes a mount.cifs credentials file, readable by the add-on only: created 0600 under a temporary name
        (never written first and chmodded later), then renamed over the old one."""
        self.secrets_dir.mkdir(parents=True, exist_ok=True)
        p = self.cred_path(target.id)
        tmp = p.with_name(f".{p.name}.{uuid.uuid4().hex}.tmp")
        fd = os.open(tmp, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                f.write(f"username={target.username or ''}\n{_secret_key(target)}{password}\n")
            os.replace(tmp, p)
        except BaseException:
            tmp.unlink(missing_ok=True)
            raise

    def delete_password(self, target_id: str):
        self.cred_path(target_id).unlink(missing_ok=True)


def _secret_key(t: Target) -> str:
    """Names what the secret is for, so a target changed by hand in the YAML never sends it elsewhere.
    mount.cifs reads `password=` only."""
    return f"{t.provider}=" if t.kind == "cloud" else "password="


def _grandfather(cfg: Config):
    """Items older than the warnings keep running: each that needs a yes gets one without a date, shown as pending.
    Not on a cloud target: no older version had those, so such an item was added by hand and is new."""
    targets = {t.id: t for t in cfg.targets}
    for item in cfg.items:
        target = targets[item.target_id]
        found = look(item, target)
        if target.kind != "cloud" and found and found.state == "needed":
            item.ack = Ack(target_id=item.target_id, source=item.source, where=found.where)


def new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:8]}"


def _check_refs(cfg: Config):
    targets = {t.id for t in cfg.targets}
    for kind, rows in (("target", cfg.targets), ("item", cfg.items)):
        ids = [r.id for r in rows]
        if len(ids) != len(set(ids)) or "" in ids:
            raise ValueError(f"{kind} ids must be unique and non-empty")
    for i in cfg.items:
        if i.target_id not in targets:
            raise ValueError(f"item {i.name}: unknown target {i.target_id}")
