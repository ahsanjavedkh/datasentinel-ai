"""SQLite storage for live monitoring: integrations, check runs and issue history.

One local file (default data/datasentinel.db). Only results are stored: integration
settings reference a YAML file, and credentials stay in environment variables.
Times are stored as UTC ISO-8601 strings.
"""

from __future__ import annotations

import json
import sqlite3
import threading
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from datasentinel.monitor.paths import display_path

SCHEMA = """
CREATE TABLE IF NOT EXISTS integrations (
    id                  TEXT PRIMARY KEY,
    name                TEXT NOT NULL,
    config_path         TEXT NOT NULL,
    source_platform     TEXT NOT NULL DEFAULT 'custom',
    destination_platform TEXT NOT NULL DEFAULT 'custom',
    data_types          TEXT NOT NULL DEFAULT 'Products',
    interval_minutes    REAL NOT NULL DEFAULT 5,
    enabled             INTEGER NOT NULL DEFAULT 1,
    created_at          TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS runs (
    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
    integration_id      TEXT NOT NULL REFERENCES integrations(id) ON DELETE CASCADE,
    trigger             TEXT NOT NULL,
    status              TEXT NOT NULL,          -- running | passed | failed | error
    started_at          TEXT NOT NULL,
    finished_at         TEXT,
    duration_ms         INTEGER,
    error               TEXT,
    source_products     INTEGER,
    destination_products INTEGER,
    matched             INTEGER,
    clean               INTEGER,
    discrepancies       INTEGER,
    critical            INTEGER DEFAULT 0,
    high                INTEGER DEFAULT 0,
    medium              INTEGER DEFAULT 0,
    low                 INTEGER DEFAULT 0,
    info                INTEGER DEFAULT 0,
    integrity_score     REAL,
    new_issues          INTEGER DEFAULT 0,
    resolved_issues     INTEGER DEFAULT 0,
    report_json         TEXT
);
CREATE INDEX IF NOT EXISTS runs_by_integration ON runs(integration_id, started_at);
CREATE TABLE IF NOT EXISTS issues (
    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
    integration_id      TEXT NOT NULL REFERENCES integrations(id) ON DELETE CASCADE,
    issue_key           TEXT NOT NULL,
    sku                 TEXT,
    type                TEXT NOT NULL,
    field               TEXT,
    location            TEXT NOT NULL,
    severity            TEXT NOT NULL,
    rule                TEXT,
    detail              TEXT NOT NULL,
    source_value        TEXT,
    destination_value   TEXT,
    status              TEXT NOT NULL,          -- open | resolved
    first_seen          TEXT NOT NULL,
    last_seen           TEXT NOT NULL,
    resolved_at         TEXT,
    occurrences         INTEGER NOT NULL DEFAULT 1,
    first_run_id        INTEGER,
    last_run_id         INTEGER,
    explanation_json    TEXT,
    explanation_source  TEXT
);
CREATE INDEX IF NOT EXISTS issues_open ON issues(integration_id, status, issue_key);
"""

SEVERITIES = ("critical", "high", "medium", "low", "info")


def utcnow() -> datetime:
    return datetime.now(UTC)


def iso(moment: datetime) -> str:
    return moment.astimezone(UTC).isoformat(timespec="seconds")


def parse_time(value: str | None) -> datetime | None:
    return datetime.fromisoformat(value) if value else None


@dataclass(frozen=True)
class Integration:
    id: str
    name: str
    config_path: str
    source_platform: str = "custom"
    destination_platform: str = "custom"
    data_types: str = "Products"
    interval_minutes: float = 5.0
    enabled: bool = True
    created_at: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "config_path": display_path(self.config_path),
            "source_platform": self.source_platform,
            "destination_platform": self.destination_platform,
            "data_types": [t.strip() for t in self.data_types.split(",") if t.strip()],
            "interval_minutes": self.interval_minutes,
            "enabled": self.enabled,
            "created_at": self.created_at,
        }


class Store:
    """Thread-safe access to the monitoring database (one connection, one lock)."""

    def __init__(self, path: Path | str) -> None:
        self.path = Path(path) if str(path) != ":memory:" else path
        if isinstance(self.path, Path):
            self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._db = sqlite3.connect(str(path), check_same_thread=False)
        self._db.row_factory = sqlite3.Row
        self._db.execute("PRAGMA foreign_keys = ON")
        self._db.executescript(SCHEMA)
        # A run left "running" by a crash or shutdown can never finish.
        self._db.execute("UPDATE runs SET status='error', error='interrupted' "
                         "WHERE status='running'")
        self._db.commit()

    def close(self) -> None:
        with self._lock:
            self._db.close()

    @contextmanager
    def transaction(self) -> Iterator[sqlite3.Connection]:
        with self._lock:
            try:
                yield self._db
                self._db.commit()
            except BaseException:
                self._db.rollback()
                raise

    def query(self, sql: str, params: Iterable[Any] = ()) -> list[sqlite3.Row]:
        with self._lock:
            return self._db.execute(sql, tuple(params)).fetchall()

    # -- integrations -----------------------------------------------------
    def add_integration(self, integration: Integration) -> Integration:
        created = integration.created_at or iso(utcnow())
        with self.transaction() as db:
            db.execute(
                "INSERT INTO integrations (id, name, config_path, source_platform, "
                "destination_platform, data_types, interval_minutes, enabled, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (integration.id, integration.name, integration.config_path,
                 integration.source_platform, integration.destination_platform,
                 integration.data_types, integration.interval_minutes,
                 int(integration.enabled), created),
            )
        return self.get_integration(integration.id)  # type: ignore[return-value]

    def update_integration(self, integration_id: str, **changes: Any) -> Integration | None:
        allowed = {"name", "interval_minutes", "enabled", "source_platform",
                   "destination_platform", "data_types", "config_path"}
        sets = {k: (int(v) if k == "enabled" else v) for k, v in changes.items()
                if k in allowed and v is not None}
        if sets:
            columns = ", ".join(f"{k} = ?" for k in sets)
            with self.transaction() as db:
                db.execute(f"UPDATE integrations SET {columns} WHERE id = ?",  # noqa: S608
                           (*sets.values(), integration_id))
        return self.get_integration(integration_id)

    def delete_integration(self, integration_id: str) -> bool:
        with self.transaction() as db:
            return db.execute("DELETE FROM integrations WHERE id = ?",
                              (integration_id,)).rowcount > 0

    def get_integration(self, integration_id: str) -> Integration | None:
        rows = self.query("SELECT * FROM integrations WHERE id = ?", (integration_id,))
        return _integration(rows[0]) if rows else None

    def list_integrations(self) -> list[Integration]:
        return [_integration(r) for r in
                self.query("SELECT * FROM integrations ORDER BY created_at, id")]

    # -- runs -------------------------------------------------------------
    def start_run(self, integration_id: str, trigger: str, started: datetime) -> int:
        with self.transaction() as db:
            cur = db.execute(
                "INSERT INTO runs (integration_id, trigger, status, started_at) "
                "VALUES (?, ?, 'running', ?)", (integration_id, trigger, iso(started)))
            return int(cur.lastrowid)

    def finish_run(self, run_id: int, **values: Any) -> None:
        if "report" in values:
            report = values.pop("report")
            values["report_json"] = json.dumps(report) if report is not None else None
        columns = ", ".join(f"{k} = ?" for k in values)
        with self.transaction() as db:
            db.execute(f"UPDATE runs SET {columns} WHERE id = ?",  # noqa: S608
                       (*values.values(), run_id))

    def get_run(self, run_id: int, *, with_report: bool = False) -> dict[str, Any] | None:
        rows = self.query("SELECT * FROM runs WHERE id = ?", (run_id,))
        return _run(rows[0], with_report) if rows else None

    def list_runs(self, *, integration_id: str | None = None, since: datetime | None = None,
                  limit: int = 100) -> list[dict[str, Any]]:
        sql, params = "SELECT * FROM runs WHERE 1=1", []
        if integration_id:
            sql += " AND integration_id = ?"
            params.append(integration_id)
        if since:
            sql += " AND started_at >= ?"
            params.append(iso(since))
        sql += " ORDER BY started_at DESC, id DESC LIMIT ?"
        params.append(limit)
        return [_run(r, False) for r in self.query(sql, params)]

    def last_run(self, integration_id: str, *, finished_only: bool = True) -> dict[str, Any] | None:
        sql = "SELECT * FROM runs WHERE integration_id = ?"
        if finished_only:
            sql += " AND status != 'running'"
        rows = self.query(sql + " ORDER BY started_at DESC, id DESC LIMIT 1", (integration_id,))
        return _run(rows[0], False) if rows else None

    # -- issues -----------------------------------------------------------
    def open_issues(self, integration_id: str) -> dict[str, sqlite3.Row]:
        rows = self.query("SELECT * FROM issues WHERE integration_id = ? AND status = 'open'",
                          (integration_id,))
        return {r["issue_key"]: r for r in rows}

    def get_issue(self, issue_id: int) -> dict[str, Any] | None:
        rows = self.query(
            "SELECT i.*, g.name AS integration_name, g.source_platform, g.destination_platform "
            "FROM issues i JOIN integrations g ON g.id = i.integration_id WHERE i.id = ?",
            (issue_id,))
        return issue_dict(rows[0]) if rows else None

    def list_issues(self, *, status: str | None = "open", integration_id: str | None = None,
                    severity: str | None = None, search: str | None = None,
                    limit: int = 200) -> list[dict[str, Any]]:
        sql = ("SELECT i.*, g.name AS integration_name, g.source_platform, "
               "g.destination_platform FROM issues i "
               "JOIN integrations g ON g.id = i.integration_id WHERE 1=1")
        params: list[Any] = []
        if status:
            sql += " AND i.status = ?"
            params.append(status)
        if integration_id:
            sql += " AND i.integration_id = ?"
            params.append(integration_id)
        if severity:
            sql += " AND i.severity = ?"
            params.append(severity)
        if search:
            like = f"%{search.lower()}%"
            sql += (" AND (lower(coalesce(i.sku,'')) LIKE ? OR lower(i.type) LIKE ? "
                    "OR lower(i.detail) LIKE ? OR lower(i.location) LIKE ? "
                    "OR lower(g.name) LIKE ?)")
            params += [like] * 5
        sql += (" ORDER BY CASE i.severity WHEN 'critical' THEN 0 WHEN 'high' THEN 1 "
                "WHEN 'medium' THEN 2 WHEN 'low' THEN 3 ELSE 4 END, i.first_seen DESC, i.id "
                "LIMIT ?")
        params.append(limit)
        return [issue_dict(r) for r in self.query(sql, params)]

    def set_explanation(self, issue_id: int, explanation: dict[str, Any], source: str) -> None:
        with self.transaction() as db:
            db.execute("UPDATE issues SET explanation_json = ?, explanation_source = ? "
                       "WHERE id = ?", (json.dumps(explanation), source, issue_id))


def _integration(row: sqlite3.Row) -> Integration:
    return Integration(
        id=row["id"], name=row["name"], config_path=row["config_path"],
        source_platform=row["source_platform"], destination_platform=row["destination_platform"],
        data_types=row["data_types"], interval_minutes=row["interval_minutes"],
        enabled=bool(row["enabled"]), created_at=row["created_at"],
    )


def _run(row: sqlite3.Row, with_report: bool) -> dict[str, Any]:
    out = {k: row[k] for k in row.keys() if k != "report_json"}
    out["severity_counts"] = {s: row[s] or 0 for s in SEVERITIES}
    if with_report:
        out["report"] = json.loads(row["report_json"]) if row["report_json"] else None
    return out


def issue_dict(row: sqlite3.Row) -> dict[str, Any]:
    out = {k: row[k] for k in row.keys()
           if k not in ("explanation_json", "source_value", "destination_value")}
    out["source_value"] = json.loads(row["source_value"]) if row["source_value"] else None
    out["destination_value"] = (json.loads(row["destination_value"])
                                if row["destination_value"] else None)
    out["explanation"] = json.loads(row["explanation_json"]) if row["explanation_json"] else None
    return out
