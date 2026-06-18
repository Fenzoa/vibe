from __future__ import annotations

import ctypes
import logging
import sqlite3
import threading
import time
import winreg
from pathlib import Path
from typing import Any, Optional, cast

# ── psutil: defined at module level so Pylance can see it ─────────────────────
try:
    import psutil as _psutil_mod
    _PSUTIL = _psutil_mod
    HAS_PSUTIL = True
except ImportError:
    _PSUTIL = None  # type: ignore[assignment]
    HAS_PSUTIL = False

log = logging.getLogger("vibe.sentinel")
if not HAS_PSUTIL:
    log.warning("psutil not installed — process scanning disabled.  "
                "Run: pip install psutil")

DB_PATH         = Path(__file__).parent / "vibe_analytics.db"
ANALYTICS_FLUSH = 30   # seconds between DB flushes


# ── OS helpers ────────────────────────────────────────────────────────────────
def set_dnd(enabled: bool) -> None:
    """Toggle Windows Focus Assist via registry."""
    try:
        key = (r"SOFTWARE\Microsoft\Windows\CurrentVersion"
               r"\Notifications\Settings")
        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER, key, 0, winreg.KEY_SET_VALUE
        ) as k:
            # 0 = allow toasts (DND off), 1 = suppress (DND on)
            val = 1 if enabled else 0
            winreg.SetValueEx(
                k, "NOC_GLOBAL_SETTING_ALLOW_TOASTS_ABOVE_LOCK",
                0, winreg.REG_DWORD, val
            )
        log.info("DND: %s", "ON" if enabled else "OFF")
    except OSError as e:
        log.debug("DND set failed: %s", e)


def set_taskbar_hidden(hidden: bool) -> None:
    """Auto-hide taskbar via registry + broadcast."""
    try:
        key = (r"SOFTWARE\Microsoft\Windows\CurrentVersion"
               r"\Explorer\StuckRects3")
        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER, key, 0, winreg.KEY_ALL_ACCESS
        ) as k:
            val, rtype = winreg.QueryValueEx(k, "Settings")
            data = bytearray(val)
            data[8] = (data[8] & ~3) | (3 if hidden else 2)
            winreg.SetValueEx(k, "Settings", 0, rtype, bytes(data))
        # Notify Explorer to refresh
        HWND_BROADCAST = 0xFFFF
        ctypes.windll.user32.SendMessageW(  # type: ignore[attr-defined]
            HWND_BROADCAST, 0x001A, 0, 0
        )
        log.info("Taskbar hidden: %s", hidden)
    except OSError as e:
        log.debug("Taskbar hide failed: %s", e)


def scan_processes(
    blocked_names: list[str], kill: bool = False
) -> list[tuple[str, int]]:
    """Return list of (name, pid) for any running blocked processes.
    If kill=True, terminate them.
    """
    if not HAS_PSUTIL or _PSUTIL is None:
        return []

    found: list[tuple[str, int]] = []
    blocked_lower = {n.lower() for n in blocked_names}

    for proc in _PSUTIL.process_iter(["name", "pid"]):
        try:
            pname: Optional[str] = proc.info.get("name")
            ppid:  Optional[int] = proc.info.get("pid")
            if pname and pname.lower() in blocked_lower and ppid is not None:
                if kill:
                    proc.kill()
                    log.info("Killed: %s (PID %d)", pname, ppid)
                found.append((pname, ppid))   # ← was missing in old code
        except (_PSUTIL.NoSuchProcess, _PSUTIL.AccessDenied):
            pass

    return found


# ── Analytics DB ──────────────────────────────────────────────────────────────
class AnalyticsDB:
    def __init__(self, path: Path = DB_PATH) -> None:
        self._conn = sqlite3.connect(str(path), check_same_thread=False)
        self._lock = threading.Lock()
        self._init_schema()

    def _init_schema(self) -> None:
        with self._lock:
            self._conn.executescript("""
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
            """)
            self._conn.commit()

    def start_session(self, vibe: str) -> int:
        with self._lock:
            cur = self._conn.execute(
                "INSERT INTO vibe_sessions(vibe, started) VALUES(?, ?)",
                (vibe, time.time()),
            )
            self._conn.commit()
            # lastrowid is int | None; we just inserted so it's always int
            return cast(int, cur.lastrowid)

    def end_session(self, session_id: int) -> None:
        with self._lock:
            self._conn.execute(
                "UPDATE vibe_sessions SET ended=? WHERE id=?",
                (time.time(), session_id),
            )
            self._conn.commit()

    def add_vibe_minutes(self, vibe: str, minutes: float) -> None:
        with self._lock:
            self._conn.execute(
                "UPDATE vibe_sessions SET minutes = minutes + ? "
                "WHERE vibe = ? AND ended IS NULL",
                (minutes, vibe),
            )
            self._conn.commit()

    def log_intercept(self, process: str, vibe: str, action: str) -> None:
        with self._lock:
            self._conn.execute(
                "INSERT INTO intercepts(process, vibe, action, ts) "
                "VALUES(?, ?, ?, ?)",
                (process, vibe, action, time.time()),
            )
            self._conn.commit()

    def weekly_summary(self) -> list[dict[str, Any]]:
        cutoff = time.time() - 7 * 86_400
        with self._lock:
            rows = self._conn.execute(
                "SELECT vibe, COALESCE(SUM(minutes), 0) AS minutes "
                "FROM vibe_sessions WHERE started > ? GROUP BY vibe",
                (cutoff,),
            ).fetchall()
        return [{"vibe": r[0], "minutes": round(r[1], 1)} for r in rows]

    def close(self) -> None:
        try:
            self._conn.close()
        except Exception:
            pass


# ── Sentinel Module ───────────────────────────────────────────────────────────
class SentinelModule:
    def __init__(self, state: Any) -> None:
        self.state          = state
        self.db             = AnalyticsDB()
        self._vibe_str      = self._current_vibe_str()
        self.session_id     = self.db.start_session(self._vibe_str)
        self.vibe_start     = time.time()
        self.last_flush     = time.time()
        self._cooldowns:    dict[str, float] = {}
        self._cooldown_s    = 30.0
        self._stop_event    = threading.Event()

        # Public bridge (Guardian listens on this)
        self.intercept_event = threading.Event()
        self.last_intercepted: Optional[str] = None

    # ── Helpers ───────────────────────────────────────────────────────────────
    def _current_vibe_str(self) -> str:
        v = self.state.current_vibe
        return v.value if hasattr(v, "value") else str(v)

    # ── Lifecycle ─────────────────────────────────────────────────────────────
    def run(self) -> None:
        log.info("SentinelModule started.")
        self._apply_focus_settings()
        while self.state.running:
            self._tick()
            self._stop_event.wait(timeout=float(self.state.scan_interval_s))
            self._stop_event.clear()
        self._shutdown()

    def _apply_focus_settings(self) -> None:
        set_dnd(self.state.dnd_enabled)
        set_taskbar_hidden(self.state.hide_taskbar)

    def _tick(self) -> None:
        vibe = self._current_vibe_str()
        now  = time.time()

        # Vibe changed → rotate analytics session
        if vibe != self._vibe_str:
            self._flush_vibe_time()
            self.db.end_session(self.session_id)
            self.session_id  = self.db.start_session(vibe)
            self._vibe_str   = vibe
            self.vibe_start  = now
            self._apply_focus_settings()

        # Periodic DB flush
        if now - self.last_flush >= ANALYTICS_FLUSH:
            self._flush_vibe_time()
            self.last_flush = now

        # Watchdog
        if self.state.blocked_processes:
            self._watchdog(vibe)

        # Expire cooldowns
        expired = [k for k, ts in self._cooldowns.items()
                   if now - ts > self._cooldown_s]
        for k in expired:
            del self._cooldowns[k]

    def _watchdog(self, vibe: str) -> None:
        found = scan_processes(
            self.state.blocked_processes,
            kill=self.state.kill_on_detect,
        )
        for proc_name, _pid in found:
            now  = time.time()
            last = self._cooldowns.get(proc_name, 0.0)
            if now - last < self._cooldown_s:
                continue
            self._cooldowns[proc_name] = now
            action = "killed" if self.state.kill_on_detect else "flagged"
            self.db.log_intercept(proc_name, vibe, action)
            with self.state.lock:
                self.state.intercept_count += 1
                self.state.last_intercepted = proc_name
            log.info("Sentinel %s — %s during %s", action, proc_name, vibe)

            if not self.state.kill_on_detect:
                self.last_intercepted = proc_name
                self.intercept_event.set()

    def _flush_vibe_time(self) -> None:
        elapsed = (time.time() - self.vibe_start) / 60.0
        if elapsed >= 0.02:
            self.db.add_vibe_minutes(self._vibe_str, elapsed)
        self.vibe_start = time.time()

    def get_weekly_summary(self) -> list[dict[str, Any]]:
        return self.db.weekly_summary()

    def _shutdown(self) -> None:
        log.info("SentinelModule shutting down.")
        self._stop_event.set()
        self._flush_vibe_time()
        self.db.end_session(self.session_id)
        set_dnd(False)
        set_taskbar_hidden(False)
        self.db.close()
        log.info("SentinelModule stopped cleanly.")