"""Usage history in SQLite."""
from __future__ import annotations

import sqlite3
import threading
import time
from datetime import date, timedelta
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
                    ts      REAL    NOT NULL,
                    source  TEXT    NOT NULL DEFAULT 'app'  -- app | site
                );
                CREATE TABLE IF NOT EXISTS activity (
                    minute  INTEGER PRIMARY KEY,  -- unix time of the minute's start
                    vibe    TEXT    NOT NULL,
                    active  INTEGER NOT NULL,     -- seconds with input; -1 = unknown
                    switches INTEGER NOT NULL DEFAULT -1  -- window changes; -1 = unknown
                );
                CREATE INDEX IF NOT EXISTS idx_sessions_started ON vibe_sessions(started);
                CREATE INDEX IF NOT EXISTS idx_intercepts_ts ON intercepts(ts);
                """
            )
            # databases from before switches were counted / sites were watched
            self._add_column("activity", "switches", "INTEGER NOT NULL DEFAULT -1")
            self._add_column("intercepts", "source", "TEXT NOT NULL DEFAULT 'app'")
            self._conn.commit()

    def _add_column(self, table: str, column: str, spec: str) -> None:
        if column in {r[1] for r in self._conn.execute(f"PRAGMA table_info({table})")}:
            return
        try:
            self._conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {spec}")
        except sqlite3.OperationalError as e:
            if "duplicate column" not in str(e):   # another connection was first
                raise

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

    def log_intercept(self, process: str, vibe: str, action: str, source: str = "app") -> None:
        with self._lock:
            self._conn.execute(
                "INSERT INTO intercepts(process, vibe, action, ts, source) VALUES(?, ?, ?, ?, ?)",
                (process, vibe, action, time.time(), source),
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

    # ── activity + history for the dashboard ────────────────────────────────

    def record_activity(self, minute: int, vibe: str, active_s: int, switches: int = -1) -> None:
        with self._lock:
            self._conn.execute(
                "INSERT OR REPLACE INTO activity(minute, vibe, active, switches) VALUES(?, ?, ?, ?)",
                (int(minute), vibe, int(active_s), int(switches)),
            )
            self._conn.commit()

    def activity_since(self, ts: float) -> list[tuple[int, str, int, int]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT minute, vibe, active, switches FROM activity WHERE minute >= ? ORDER BY minute",
                (int(ts),),
            ).fetchall()
        return [(int(m), str(v), int(a), int(n)) for m, v, a, n in rows]

    def intercepts_since(self, ts: float) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT process, action, ts, vibe, source FROM intercepts WHERE ts >= ? ORDER BY ts",
                (ts,),
            ).fetchall()
        return [{"process": p, "action": a, "ts": t, "vibe": v, "source": s} for p, a, t, v, s in rows]

    def daily_minutes(self, since: float) -> list[dict[str, Any]]:
        """Minutes per local day and mood, for sessions started after `since`."""
        with self._lock:
            rows = self._conn.execute(
                "SELECT date(started, 'unixepoch', 'localtime') AS d, vibe, SUM(minutes) "
                "FROM vibe_sessions WHERE started >= ? GROUP BY d, vibe ORDER BY d",
                (since,),
            ).fetchall()
        return [{"date": d, "vibe": v, "minutes": round(m or 0, 1)} for d, v, m in rows]

    def day_streak(self, today: date, goal_min: float = 25) -> int:
        """Days in a row with at least `goal_min` minutes. Today counts once it
        gets there; until then the run up to yesterday stands."""
        with self._lock:
            rows = self._conn.execute(
                "SELECT date(started, 'unixepoch', 'localtime') AS d FROM vibe_sessions "
                "GROUP BY d HAVING SUM(minutes) >= ?", (goal_min,),
            ).fetchall()
        good = {r[0] for r in rows}
        day = today if today.isoformat() in good else today - timedelta(days=1)
        n = 0
        while day.isoformat() in good:
            n += 1
            day -= timedelta(days=1)
        return n

    def action_counts(self, since: float) -> dict[str, int]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT action, COUNT(*) FROM intercepts WHERE ts >= ? GROUP BY action", (since,)
            ).fetchall()
        return {a: int(n) for a, n in rows}

    def rename_vibe(self, old: str, new: str) -> None:
        """Keep a renamed mood's history under its new name."""
        with self._lock:
            for table in ("vibe_sessions", "intercepts", "activity"):
                self._conn.execute(f"UPDATE {table} SET vibe = ? WHERE vibe = ?", (new, old))
            self._conn.commit()

    def close(self) -> None:
        try:
            self._conn.close()
        except sqlite3.Error:
            pass
