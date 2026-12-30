"""Watchdog for apps and websites (was Sentinel) and per-mood usage accounting."""
from __future__ import annotations

import logging
import threading
import time
from typing import Any, Optional

import psutil

from ..platform import Desktop
from ..platform.windows import Windows
from .analytics import AnalyticsDB
from .sites import find_sites

log = logging.getLogger("vibe.blocker")

ANALYTICS_FLUSH_S = 30
COOLDOWN_S = 30.0


def match_blocked(proc_name: str, blocked_names: list[str]) -> Optional[str]:
    """Return the block-list entry this process belongs to, if any."""
    name = proc_name.lower()
    for entry in blocked_names:
        b = entry.lower()
        # Linux truncates process names to 15 characters.
        if name == b or (len(name) == 15 and b.startswith(name)):
            return entry
    return None


def scan_processes(blocked_names: list[str], kill: bool = False) -> list[tuple[str, int]]:
    """Return (block-list entry, pid) for every running blocked process;
    terminate them if kill."""
    found: list[tuple[str, int]] = []
    to_kill: list[psutil.Process] = []
    for proc in psutil.process_iter(["name", "pid"]):
        try:
            pname: Optional[str] = proc.info.get("name")
            entry = match_blocked(pname, blocked_names) if pname else None
            if entry:
                found.append((entry, proc.pid))
                if kill:
                    to_kill.append(proc)
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue
    if to_kill:
        for p in to_kill:
            try:
                p.terminate()
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                pass
        _, alive = psutil.wait_procs(to_kill, timeout=3)
        for p in alive:
            try:
                p.kill()
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                pass
        for p in to_kill:
            log.info("Closed blocked process PID %d", p.pid)
    return found


def close_app(name: str) -> int:
    """Close every process of a blocked app. Returns how many were found."""
    return len(scan_processes([name], kill=True))


class BlockerModule:
    def __init__(self, state: Any, desktop: Desktop, db: Optional[AnalyticsDB] = None,
                 windows: Optional[Windows] = None, ready: Optional[threading.Event] = None) -> None:
        self.state = state
        self.desktop = desktop
        self.db = db or AnalyticsDB()
        self.db.close_orphans()
        self._vibe_str = self._current_vibe_str()
        self.session_id = self.db.start_session(self._vibe_str)
        self.vibe_start = time.time()
        self.last_flush = time.time()
        self.windows = windows if windows is not None else Windows()
        self._ready = ready                 # window titles need the GTK loop
        self._titles_failed = False
        self._cooldowns: dict[tuple[str, str], float] = {}
        self._applied: tuple[bool, bool] | None = None
        self._was_paused = False

        # Guardian listens on this event.
        self.intercept_event = state.sentinel_intercept_event

    def _current_vibe_str(self) -> str:
        v = self.state.current_vibe
        return v.value if hasattr(v, "value") else str(v)

    # ── lifecycle ────────────────────────────────────────────────────────────

    def run(self) -> None:
        log.info("Blocker started.")
        try:
            while self.state.running:
                self._tick()
                self.state.wait(float(self.state.scan_interval_s))
        finally:
            self._shutdown()

    def _apply_focus_settings(self) -> None:
        wanted = (bool(self.state.dnd_enabled), bool(self.state.hide_panel))
        if wanted != self._applied:
            self.desktop.set_dnd(wanted[0])
            self.desktop.set_panel_autohide(wanted[1])
            self._applied = wanted

    def _tick(self) -> None:
        vibe = self._current_vibe_str()
        now = time.time()

        if vibe != self._vibe_str:
            self._flush_vibe_time()
            self.db.end_session(self.session_id)
            self.session_id = self.db.start_session(vibe)
            self._vibe_str = vibe

        # Picks up toggles from the dashboard as well as the first run.
        self._apply_focus_settings()

        # Paused time isn't mood time, and the Guardian rests.
        if self.state.paused:
            if not self._was_paused:
                self._flush_vibe_time()
                self._was_paused = True
                log.info("Blocker resting: paused.")
            self.vibe_start = now
        elif self._was_paused:
            self._was_paused = False
            self.vibe_start = now
            log.info("Blocker watching again.")

        if now - self.last_flush >= ANALYTICS_FLUSH_S:
            self._flush_vibe_time()
            self.last_flush = now

        if not self.state.resting:
            self._watchdog(vibe)

        for k in [k for k, ts in self._cooldowns.items() if now - ts > COOLDOWN_S]:
            del self._cooldowns[k]

    def _watchdog(self, vibe: str) -> None:
        kill = bool(self.state.kill_on_detect)
        now = time.time()
        apps, sites = ([n for n in names if not self.state.is_unlocked(n, now)]
                       for names in self.state.watch_lists())
        if apps:
            for name in dict.fromkeys(n for n, _pid in scan_processes(apps, kill=kill)):
                self._catch(name, "app", vibe, "killed" if kill else "flagged")
        if sites:
            # Never closed on sight: the window may hold other tabs.
            for name in dict.fromkeys(n for n, _xid in self._open_sites(sites)):
                self._catch(name, "site", vibe, "flagged")

    def _open_sites(self, sites: list[str]) -> list[tuple[str, int]]:
        if self._ready is not None and not self._ready.is_set():
            return []
        try:
            found = find_sites(reversed(self.windows.list()), sites)   # front window first
            self._titles_failed = False
            return found
        except Exception as e:
            if self.state.running and not self._titles_failed:
                log.warning("Can't read window titles: %s", e)
            self._titles_failed = True
            return []

    def _catch(self, name: str, source: str, vibe: str, action: str) -> None:
        now = time.time()
        if now - self._cooldowns.get((source, name), 0.0) < COOLDOWN_S:
            return
        self._cooldowns[(source, name)] = now
        self.db.log_intercept(name, vibe, action, source)
        with self.state.lock:
            self.state.intercept_count += 1
            self.state.last_intercepted = name
            self.state.last_intercept_source = source
        log.info("Blocker %s %s %s during %s", action, source, name, vibe)
        if action != "killed":
            self.intercept_event.set()

    def _flush_vibe_time(self) -> None:
        now = time.time()
        elapsed = (now - self.vibe_start) / 60.0
        if elapsed >= 0.02:
            self.db.add_minutes(self.session_id, elapsed)
        self.vibe_start = now

    def _shutdown(self) -> None:
        log.info("Blocker shutting down.")
        self._flush_vibe_time()
        self.db.end_session(self.session_id)
        self.db.close()
