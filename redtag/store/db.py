"""SQLite evidence store: scans, engine runs (full request/response), learned semantics, findings, fixes."""
from __future__ import annotations

import json
import os
import sqlite3
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

SCHEMA = """
CREATE TABLE IF NOT EXISTS scans (
  id TEXT PRIMARY KEY, scenario TEXT, started_at TEXT, finished_at TEXT, status TEXT,
  engine TEXT, engine_version TEXT, adapter_version TEXT, config_hash TEXT, intent_hash TEXT,
  bounds TEXT, summary TEXT
);
CREATE TABLE IF NOT EXISTS runs (
  id INTEGER PRIMARY KEY AUTOINCREMENT, scan_id TEXT, kind TEXT, label TEXT, source TEXT,
  basket TEXT, cart_id TEXT, receipt TEXT, calls TEXT, started_at TEXT, finished_at TEXT,
  engine_version TEXT, config_hash TEXT
);
CREATE INDEX IF NOT EXISTS runs_scan ON runs(scan_id, kind);
CREATE TABLE IF NOT EXISTS semantics (
  scan_id TEXT, name TEXT, value TEXT, detail TEXT, run_ids TEXT, PRIMARY KEY (scan_id, name)
);
CREATE TABLE IF NOT EXISTS findings (
  id TEXT PRIMARY KEY, scan_id TEXT, created_at TEXT, data TEXT
);
CREATE TABLE IF NOT EXISTS fixes (
  id TEXT PRIMARY KEY, scan_id TEXT, finding_id TEXT, created_at TEXT, updated_at TEXT, status TEXT, data TEXT
);
"""


def now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _plain(v: Any) -> Any:
    if hasattr(v, "model_dump"):
        return v.model_dump(mode="json")
    if isinstance(v, dict):
        return {k: _plain(x) for k, x in v.items()}
    if isinstance(v, (list, tuple)):
        return [_plain(x) for x in v]
    return v


def _j(v: Any) -> str:
    return json.dumps(_plain(v), default=str)


class Store:
    def __init__(self, path: str | Path | None = None):
        self.path = str(path or os.environ.get("REDTAG_DB_PATH") or "redtag.db")
        if self.path != ":memory:":
            Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self.db = sqlite3.connect(self.path, check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.db.executescript(SCHEMA)

    def _exec(self, sql: str, params: tuple = ()) -> sqlite3.Cursor:
        with self._lock:
            cur = self.db.execute(sql, params)
            self.db.commit()
            return cur

    # scans
    def create_scan(self, scenario: str, **meta) -> str:
        sid = "scan_" + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S") + "_" + uuid.uuid4().hex[:6]
        self._exec(
            "INSERT INTO scans (id, scenario, started_at, status, engine, engine_version, adapter_version, "
            "config_hash, intent_hash, bounds, summary) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            (sid, scenario, now(), "running", meta.get("engine"), meta.get("engine_version"),
             meta.get("adapter_version"), meta.get("config_hash"), meta.get("intent_hash"),
             _j(meta.get("bounds")), _j({})),
        )
        return sid

    def finish_scan(self, scan_id: str, status: str, summary: dict) -> None:
        self._exec("UPDATE scans SET finished_at=?, status=?, summary=? WHERE id=?",
                   (now(), status, _j(summary), scan_id))

    def update_summary(self, scan_id: str, key: str, value: Any) -> None:
        """Attach a later result (e.g. the in-flight test) to a finished scan's summary."""
        scan = self.get_scan(scan_id)
        if scan is None:
            raise KeyError(scan_id)
        summary = scan["summary"] or {}
        summary[key] = value
        self._exec("UPDATE scans SET summary=? WHERE id=?", (_j(summary), scan_id))

    def get_scan(self, scan_id: str) -> dict | None:
        r = self.db.execute("SELECT * FROM scans WHERE id=?", (scan_id,)).fetchone()
        return self._row(r, ("bounds", "summary")) if r else None

    def list_scans(self, limit: int = 50) -> list[dict]:
        rows = self.db.execute("SELECT * FROM scans ORDER BY started_at DESC LIMIT ?", (limit,)).fetchall()
        return [self._row(r, ("bounds", "summary")) for r in rows]

    # runs
    def add_run(self, scan_id: str, kind: str, run, label: str = "", source: str = "") -> int:
        cur = self._exec(
            "INSERT INTO runs (scan_id, kind, label, source, basket, cart_id, receipt, calls, started_at, "
            "finished_at, engine_version, config_hash) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
            (scan_id, kind, label, source, _j(run.items), run.cart_id, _j(run.receipt), _j(run.calls),
             run.started_at, run.finished_at, run.engine_version, run.config_hash),
        )
        return int(cur.lastrowid)

    def get_run(self, run_id: int) -> dict | None:
        r = self.db.execute("SELECT * FROM runs WHERE id=?", (run_id,)).fetchone()
        return self._row(r, ("basket", "receipt", "calls")) if r else None

    def list_runs(self, scan_id: str, kind: str | None = None, with_calls: bool = False) -> list[dict]:
        cols = "*" if with_calls else ("id, scan_id, kind, label, source, basket, cart_id, receipt, started_at, "
                                       "finished_at, engine_version, config_hash")
        q, p = f"SELECT {cols} FROM runs WHERE scan_id=?", [scan_id]
        if kind:
            q, p = q + " AND kind=?", p + [kind]
        rows = self.db.execute(q + " ORDER BY id", p).fetchall()
        return [self._row(r, ("basket", "receipt", "calls")) for r in rows]

    # semantics
    def add_semantic(self, scan_id: str, name: str, value: str, detail: dict, run_ids: list[int]) -> None:
        self._exec("INSERT OR REPLACE INTO semantics VALUES (?,?,?,?,?)",
                   (scan_id, name, value, _j(detail), _j(run_ids)))

    def list_semantics(self, scan_id: str) -> list[dict]:
        rows = self.db.execute("SELECT * FROM semantics WHERE scan_id=? ORDER BY name", (scan_id,)).fetchall()
        return [self._row(r, ("detail", "run_ids")) for r in rows]

    # findings
    def add_finding(self, scan_id: str, data: dict) -> str:
        fid = data.get("id") or "fnd_" + uuid.uuid4().hex[:10]
        data = {**data, "id": fid}
        self._exec("INSERT OR REPLACE INTO findings VALUES (?,?,?,?)", (fid, scan_id, now(), _j(data)))
        return fid

    def list_findings(self, scan_id: str) -> list[dict]:
        rows = self.db.execute("SELECT data FROM findings WHERE scan_id=? ORDER BY created_at", (scan_id,)).fetchall()
        return [json.loads(r["data"]) for r in rows]

    def get_finding(self, finding_id: str) -> dict | None:
        r = self.db.execute("SELECT data FROM findings WHERE id=?", (finding_id,)).fetchone()
        return json.loads(r["data"]) if r else None

    # fixes
    def upsert_fix(self, scan_id: str, finding_id: str, data: dict) -> str:
        fid = data.get("id") or "fix_" + uuid.uuid4().hex[:10]
        data = {**data, "id": fid}
        existing = self.db.execute("SELECT created_at FROM fixes WHERE id=?", (fid,)).fetchone()
        created = existing["created_at"] if existing else now()
        self._exec("INSERT OR REPLACE INTO fixes VALUES (?,?,?,?,?,?,?)",
                   (fid, scan_id, finding_id, created, now(), data.get("status", "drafted"), _j(data)))
        return fid

    def get_fix(self, fix_id: str) -> dict | None:
        r = self.db.execute("SELECT * FROM fixes WHERE id=?", (fix_id,)).fetchone()
        return {**json.loads(r["data"]), "created_at": r["created_at"], "updated_at": r["updated_at"]} if r else None

    def list_fixes(self, scan_id: str) -> list[dict]:
        rows = self.db.execute("SELECT * FROM fixes WHERE scan_id=? ORDER BY created_at", (scan_id,)).fetchall()
        return [{**json.loads(r["data"]), "created_at": r["created_at"], "updated_at": r["updated_at"]} for r in rows]

    @staticmethod
    def _row(r: sqlite3.Row, json_cols: tuple[str, ...]) -> dict:
        d = dict(r)
        for c in json_cols:
            if c in d and d[c] is not None:
                d[c] = json.loads(d[c])
        return d
