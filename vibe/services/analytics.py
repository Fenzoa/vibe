"""Usage history in SQLite."""
from __future__ import annotations

import sqlite3
import threading
import time
from pathlib import Path
from typing import Any, cast

from .. import config


class AnalyticsDB:
    def __init__(self, path: Path | None = None) -> None:
        path = path or config.DB_FILE
        path.parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(str(path), check_same_thread=False)
        self._lock = threading.Lock()
        self._init_schema()

    def _init_schema(self) -> None:
        with self._lock:
            self._conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS vibe_sessions (
                    id      INTEGER PRIMARY KEY AUTOINCREMENT,
                    vibe    TEXT    NOT NULL,
                    started REAL    NOT NULL,
                    ended   REAL,
                    minutes REAL    DEFAULT 0
                );
                CREATE TABLE IF NOT EXISTS intercepts (
                    id      INTEGER PRIMARY KEY AUTOINCREMENT,
                    process TEXT    NOT NULL,
                    vibe    TEXT    NOT NULL,
                    action  TEXT    NOT NULL,
                    ts      REAL    NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_sessions_started ON vibe_sessions(started);
                CREATE INDEX IF NOT EXISTS idx_intercepts_ts ON intercepts(ts);
                """
            )
            self._conn.commit()

    def close_orphans(self) -> int:
        """End sessions left open by a crash. Their minutes stay as last flushed."""
        with self._lock:
            cur = self._conn.execute(
                "UPDATE vibe_sessions SET ended = started + minutes * 60 WHERE ended IS NULL"
            )
            self._conn.commit()
            return cur.rowcount

    def start_session(self, vibe: str) -> int:
        with self._lock:
            cur = self._conn.execute(
                "INSERT INTO vibe_sessions(vibe, started) VALUES(?, ?)",
                (vibe, time.time()),
            )
            self._conn.commit()
            return cast(int, cur.lastrowid)

    def add_minutes(self, session_id: int, minutes: float) -> None:
        with self._lock:
            self._conn.execute(
                "UPDATE vibe_sessions SET minutes = minutes + ? WHERE id = ?",
                (minutes, session_id),
            )
            self._conn.commit()

    def end_session(self, session_id: int) -> None:
        with self._lock:
            self._conn.execute(
                "UPDATE vibe_sessions SET ended = ? WHERE id = ?",
                (time.time(), session_id),
            )
            self._conn.commit()

    def log_intercept(self, process: str, vibe: str, action: str) -> None:
        with self._lock:
            self._conn.execute(
                "INSERT INTO intercepts(process, vibe, action, ts) VALUES(?, ?, ?, ?)",
                (process, vibe, action, time.time()),
            )
            self._conn.commit()

    def weekly_summary(self) -> list[dict[str, Any]]:
        cutoff = time.time() - 7 * 86_400
        with self._lock:
            rows = self._conn.execute(
                "SELECT vibe, COALESCE(SUM(minutes), 0) FROM vibe_sessions "
                "WHERE started > ? GROUP BY vibe",
                (cutoff,),
            ).fetchall()
        return [{"vibe": r[0], "minutes": round(r[1], 1)} for r in rows]

    def close(self) -> None:
        try:
            self._conn.close()
        except sqlite3.Error:
            pass
