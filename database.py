"""
database.py — REPAL's own SQLite database
Stores repair knowledge base, repair history, and anomaly log.
Completely independent from the target service's database.
"""
from __future__ import annotations

import sqlite3
import logging
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Generator, Optional

logger = logging.getLogger(__name__)


@dataclass
class RepairRecord:
    id:           int
    issue_type:   str
    action:       str
    status:       str
    detail:       str
    mttr_seconds: float
    detected_at:  str
    repaired_at:  str


class Database:
    def __init__(self, path: str = "/data/repal.db"):
        self._path = path
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        self._init()

    @contextmanager
    def connection(self) -> Generator[sqlite3.Connection, None, None]:
        conn = sqlite3.connect(self._path, timeout=10)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA foreign_keys=ON")
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def _init(self) -> None:
        with self.connection() as conn:
            conn.executescript("""
                CREATE TABLE IF NOT EXISTS repair_history (
                    id           INTEGER PRIMARY KEY AUTOINCREMENT,
                    issue_type   TEXT    NOT NULL,
                    action       TEXT    NOT NULL,
                    status       TEXT    NOT NULL,
                    detail       TEXT    DEFAULT '',
                    mttr_seconds REAL    DEFAULT 0,
                    detected_at  TEXT    NOT NULL,
                    repaired_at  TEXT    DEFAULT CURRENT_TIMESTAMP
                );

                CREATE TABLE IF NOT EXISTS repair_kb (
                    id           INTEGER PRIMARY KEY AUTOINCREMENT,
                    issue_type   TEXT    NOT NULL,
                    action       TEXT    NOT NULL,
                    success_count INTEGER DEFAULT 0,
                    fail_count    INTEGER DEFAULT 0,
                    last_used     TEXT,
                    notes         TEXT    DEFAULT '',
                    UNIQUE(issue_type, action)
                );

                CREATE TABLE IF NOT EXISTS anomaly_log (
                    id          INTEGER PRIMARY KEY AUTOINCREMENT,
                    signal_name TEXT NOT NULL,
                    value       REAL,
                    threshold   REAL,
                    severity    TEXT,
                    context     TEXT DEFAULT '{}',
                    detected_at TEXT DEFAULT CURRENT_TIMESTAMP
                );

                CREATE INDEX IF NOT EXISTS idx_repair_issue ON repair_history (issue_type);
                CREATE INDEX IF NOT EXISTS idx_repair_ts    ON repair_history (repaired_at DESC);
            """)
        logger.info("REPAL database initialised at %s", self._path)

    # ── repair_history ────────────────────────────────────────────────────────

    def record_repair(
        self,
        issue_type:   str,
        action:       str,
        status:       str,
        detail:       str       = "",
        mttr_seconds: float     = 0.0,
        detected_at:  Optional[datetime] = None,
    ) -> None:
        ts = (detected_at or datetime.now()).isoformat()
        with self.connection() as conn:
            conn.execute(
                """INSERT INTO repair_history
                   (issue_type, action, status, detail, mttr_seconds, detected_at)
                   VALUES (?,?,?,?,?,?)""",
                (issue_type, action, status, detail[:500], mttr_seconds, ts),
            )

    def get_repair_history(self, limit: int = 20) -> list[RepairRecord]:
        with self.connection() as conn:
            rows = conn.execute(
                "SELECT * FROM repair_history ORDER BY repaired_at DESC LIMIT ?",
                (limit,)
            ).fetchall()
        return [RepairRecord(**dict(r)) for r in rows]

    def count_repairs_last_hour(self) -> int:
        with self.connection() as conn:
            return conn.execute(
                "SELECT COUNT(*) FROM repair_history"
                " WHERE datetime(repaired_at) > datetime('now','-1 hour')"
            ).fetchone()[0]

    def count_recurrences_in_window(self, issue_type: str, hours: int = 24) -> int:
        with self.connection() as conn:
            return conn.execute(
                "SELECT COUNT(*) FROM repair_history"
                " WHERE issue_type=? AND datetime(repaired_at) > datetime('now',? || ' hours')",
                (issue_type, f"-{hours}"),
            ).fetchone()[0]

    # ── repair_kb ─────────────────────────────────────────────────────────────

    def kb_record_outcome(self, issue_type: str, action: str, success: bool) -> None:
        with self.connection() as conn:
            conn.execute(
                """INSERT INTO repair_kb (issue_type, action, success_count, fail_count, last_used)
                   VALUES (?, ?, ?, ?, CURRENT_TIMESTAMP)
                   ON CONFLICT(issue_type, action) DO UPDATE SET
                       success_count = success_count + ?,
                       fail_count    = fail_count    + ?,
                       last_used     = CURRENT_TIMESTAMP""",
                (issue_type, action,
                 1 if success else 0, 0 if success else 1,
                 1 if success else 0, 0 if success else 1),
            )

    def kb_best_action(self, issue_type: str) -> Optional[str]:
        """Return the action with the highest success rate for this issue type."""
        with self.connection() as conn:
            row = conn.execute(
                """SELECT action FROM repair_kb
                   WHERE issue_type=? AND success_count > 0
                   ORDER BY CAST(success_count AS REAL)/(success_count+fail_count+0.001) DESC
                   LIMIT 1""",
                (issue_type,),
            ).fetchone()
        return row["action"] if row else None

    def kb_summary(self) -> list[dict]:
        with self.connection() as conn:
            rows = conn.execute(
                "SELECT * FROM repair_kb ORDER BY success_count DESC LIMIT 20"
            ).fetchall()
        return [dict(r) for r in rows]

    # ── anomaly_log ───────────────────────────────────────────────────────────

    def log_anomaly(
        self,
        signal_name: str,
        value:       float,
        threshold:   float,
        severity:    str,
        context:     str = "{}",
    ) -> None:
        with self.connection() as conn:
            conn.execute(
                "INSERT INTO anomaly_log (signal_name,value,threshold,severity,context)"
                " VALUES (?,?,?,?,?)",
                (signal_name, value, threshold, severity, context[:500]),
            )
