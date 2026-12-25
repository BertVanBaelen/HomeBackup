"""Run history in SQLite (one row per run, details as JSON) and one log file per run."""

import json
import logging
import sqlite3
import threading
from collections.abc import Iterable
from datetime import datetime, timedelta
from pathlib import Path

from .models import LogLine, Message, RunDetail, RunSummary

_log = logging.getLogger(__name__)
STATUSES = ("success", "warning", "failure", "running")
_NOT_DRY = "trigger != 'dry_run'"  # SQL: a real run
_REAL = "status != 'running'"  # SQL: a finished run
_GOOD = "status in ('success', 'warning')"
# SQL: not a restore record (its item_id is a target's id); a row from before 0.8.0 has no kind
_BACKUP = "coalesce(json_extract(data, '$.kind'), 'backup') = 'backup'"


class History:
    SCHEMA_VERSION = 1  # stored as PRAGMA user_version; a database from before 0.6.0 has 0 and the same table

    def __init__(self, db: Path, logs: Path):
        db.parent.mkdir(parents=True, exist_ok=True)
        logs.mkdir(parents=True, exist_ok=True)
        self.logs = logs
        # one process, one run at a time: a shared connection is enough
        self.con = sqlite3.connect(db, check_same_thread=False)
        self.lock = threading.RLock()
        self.con.execute("""create table if not exists runs (
            id text primary key, item_id text not null, status text not null, trigger text not null,
            ts real not null, data text not null)""")
        self.con.execute("create index if not exists runs_item_ts on runs (item_id, ts)")
        if self.con.execute("pragma user_version").fetchone()[0] == 0:  # never lower a newer stamp
            self.con.execute(f"pragma user_version = {self.SCHEMA_VERSION}")
        self.con.commit()

    def save(self, run: RunDetail):
        with self.lock:
            self.con.execute("insert or replace into runs values (?, ?, ?, ?, ?, ?)",
                             (run.id, run.item_id, run.status, run.trigger, run.started.timestamp(), run.model_dump_json()))
            self.con.commit()

    def get(self, run_id: str) -> RunDetail | None:
        with self.lock:
            row = self.con.execute("select data from runs where id = ?", (run_id,)).fetchone()
            return RunDetail.model_validate_json(row[0]) if row else None

    def query(self, item_id: str | None, status: str | None, limit: int, offset: int):
        with self.lock:
            where, args = ("where item_id = ?", [item_id]) if item_id else ("", [])
            counts = dict.fromkeys(STATUSES, 0)
            counts.update(self.con.execute(f"select status, count(*) from runs {where} group by status", args).fetchall())
            if status:
                where, args = (f"{where} and status = ?" if where else "where status = ?"), [*args, status]
            total = self.con.execute(f"select count(*) from runs {where}", args).fetchone()[0]
            rows = self.con.execute(f"select data from runs {where} order by ts desc limit ? offset ?",
                                    [*args, limit, offset]).fetchall()
            return [RunSummary.model_validate_json(r[0]) for r in rows], total, counts

    def for_item(self, item_id: str, limit: int = 50, real: bool = False) -> list[RunSummary]:
        """The item's newest backup runs, newest first; with `real` dry runs are left out before the limit applies."""
        with self.lock:
            rows = self.con.execute(f"select data from runs where item_id = ? and {_BACKUP} and {_NOT_DRY if real else 1} "
                                    "order by ts desc limit ?", (item_id, limit)).fetchall()
            return [RunSummary.model_validate_json(r[0]) for r in rows]

    def newest(self, item_id: str, good: bool = False) -> RunSummary | None:
        """The item's newest finished real backup (dry runs excluded), or with `good` its newest success or warning."""
        which = _GOOD if good else _REAL
        with self.lock:
            row = self.con.execute(f"select data from runs where item_id = ? and {_BACKUP} and {_NOT_DRY} and {which} "
                                   "order by ts desc limit 1", (item_id,)).fetchone()
            return RunSummary.model_validate_json(row[0]) if row else None

    def newest_restore(self, target_id: str) -> RunSummary | None:
        """The target's newest restore record, dry runs and a running one included."""
        with self.lock:
            row = self.con.execute(f"select data from runs where item_id = ? and not {_BACKUP} "
                                   "order by ts desc limit 1", (target_id,)).fetchone()
            return RunSummary.model_validate_json(row[0]) if row else None

    def _last_restore(self, item_id: str) -> tuple[str, float, str | None, str] | None:
        """(run id, ts, the item's result, its source) of the newest confirmed restore, on any target, that has it. An item it
        did not reach has no result."""
        return self.con.execute(
            f"""select runs.id, ts, json_extract(r.value, '$.status'), json_extract(r.value, '$.source')
                from runs, json_each(data, '$.restore') r where not {_BACKUP} and {_NOT_DRY}
                  and json_extract(r.value, '$.item_id') = ?
                order by ts desc limit 1""", (item_id,)).fetchone()

    def unfinished_restore(self, item_id: str) -> str | None:
        """The folder that the item's newest restore did not put back in full, unless a good real backup was made since.
        Only success is in full: a warning means files were not copied, and an item that a cancelled or refused restore
        never started on still has the incomplete source it was restored for."""
        with self.lock:
            newest = self._last_restore(item_id)
            if newest is None or newest[2] == "success":
                return None
            good = self.con.execute(f"select 1 from runs where item_id = ? and {_BACKUP} and {_NOT_DRY} and {_GOOD} "
                                    "and ts > ? limit 1", (item_id, newest[1])).fetchone()
            return None if good else newest[3]

    def mark_interrupted(self):
        """Runs left 'running' by a restart did not finish."""
        with self.lock:
            for (data,) in self.con.execute("select data from runs where status = 'running'").fetchall():
                run = RunDetail.model_validate_json(data)
                run.status, run.message = "failure", Message(code="interrupted")
                self.save(run)

    # --- logs ----------------------------------------------------------------------------
    def log(self, run_id: str, level: str, msg: str, t: datetime):
        """The run log is complete at every log level; at debug it is also mirrored to the add-on log."""
        _log.debug("%s %s %s", run_id, level, msg)
        with open(self.logs / f"{run_id}.log", "a", encoding="utf-8") as f:
            f.write(f"{t.isoformat()}\t{level}\t{msg.replace(chr(10), ' ')}\n")

    def read_log(self, run_id: str) -> list[LogLine]:
        p = self.logs / f"{run_id}.log"
        if not p.exists():
            return []
        out = []
        for line in p.read_text(encoding="utf-8").splitlines():
            t, level, msg = line.split("\t", 2)
            out.append(LogLine(t=datetime.fromisoformat(t), level=level, msg=msg))
        return out

    # --- retention -----------------------------------------------------------------------
    def prune(self, keep_runs: int, keep_days: int, now: datetime, live: Iterable[str]) -> list[str]:
        """Removes runs past either limit (backups and restores counted apart), except a run that is still running and,
        for each item in `live`, its newest real and newest good backup (what Home Assistant and Needs attention show)
        and its newest confirmed restore, which says whether its scheduled backups are held (without a good one, an
        older failed one would hold them again): a deleted item's runs age out."""
        with self.lock:
            live = list(live)
            restores = [r[0] for r in map(self._last_restore, live) if r]
            cutoff = (now - timedelta(days=keep_days)).timestamp()
            doomed = [r[0] for r in self.con.execute(
                f"""select id from (select id, item_id, ts, status, trigger, {_BACKUP} as backup,
                       row_number() over (partition by item_id, {_BACKUP} order by ts desc) as n,
                       row_number() over (partition by item_id, {_BACKUP}, trigger != 'dry_run' and {_REAL}
                                          order by ts desc) as real_n,
                       row_number() over (partition by item_id, {_BACKUP}, trigger != 'dry_run' and {_GOOD}
                                          order by ts desc) as good_n from runs)
                   where status != 'running' and (n > ? or ts < ?)
                     and id not in (select value from json_each(?))
                     and not (backup and item_id in (select value from json_each(?))
                              and trigger != 'dry_run' and (real_n = 1 or ({_GOOD} and good_n = 1)))""",
                (keep_runs, cutoff, json.dumps(restores), json.dumps(live))).fetchall()]
            for run_id in doomed:
                self.con.execute("delete from runs where id = ?", (run_id,))
                (self.logs / f"{run_id}.log").unlink(missing_ok=True)
            self.con.commit()
            return doomed
