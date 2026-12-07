"""JS bridge: every public method is callable as window.pywebview.api.<name>()."""
from __future__ import annotations

import json
import logging
import threading
import time
from typing import TYPE_CHECKING, Any, Optional

from . import config
from .state import BINAURAL_WAVES, GUARDIAN_MODES, Vibe

if TYPE_CHECKING:
    import webview

log = logging.getLogger("vibe.api")

PUSH_INTERVAL_S = 0.8


class VibeAPI:
    def __init__(self, state: Any, spotify: Any = None, desktop: Any = None,
                 original: Optional[dict[str, Any]] = None) -> None:
        self._state = state
        self._spotify = spotify
        self._desktop = desktop
        self._original = dict(original or {})
        # Leading underscore: pywebview does not expose these to JS.
        self._window: Optional["webview.Window"] = None
        self._push_thread: Optional[threading.Thread] = None
        self._last_snapshot: dict[str, Any] = {}

    # ── window + push loop ───────────────────────────────────────────────────

    def _attach(self, window: "webview.Window") -> None:
        self._window = window

    def _start_push_loop(self) -> None:
        """Start after the window has loaded (called from webview.start's func)."""
        if self._push_thread is not None and self._push_thread.is_alive():
            return

        def loop() -> None:
            while self._state.running:
                try:
                    snap = self._serialise_state()
                    if snap != self._last_snapshot and self._window is not None:
                        # JSON is valid JavaScript, so it can be passed directly.
                        payload = json.dumps(snap, ensure_ascii=False)
                        self._window.evaluate_js(f"window.vibeStateUpdate({payload})")
                        self._last_snapshot = snap
                except Exception as e:
                    log.warning("State push failed: %s", e)
                self._state.wait(PUSH_INTERVAL_S)

        self._push_thread = threading.Thread(target=loop, name="StatePush", daemon=True)
        self._push_thread.start()
        log.info("State push loop started.")

    def _changed(self) -> dict[str, Any]:
        self._state.save()
        return {"ok": True}

    # ── serialisation ────────────────────────────────────────────────────────

    def _serialise_state(self) -> dict[str, Any]:
        s = self._state
        elapsed = int(time.time() - s.session_start)
        h, rem = divmod(elapsed, 3600)
        m, sec = divmod(rem, 60)
        vibe_val = s.current_vibe.value if hasattr(s.current_vibe, "value") else str(s.current_vibe)
        return {
            "currentVibe": vibe_val,
            "currentTrack": s.current_track,
            "running": s.running,
            "muted": s.muted,
            "darkMode": s.dark_mode,
            "screenTempK": s.screen_temp_k,
            "accentSync": s.accent_sync,
            "musicVolume": round(float(s.music_volume), 3),
            "binauralVolume": round(float(s.binaural_volume), 3),
            "ambientVolume": round(float(s.ambient_volume), 3),
            "binauralWave": s.binaural_wave,
            "infiniteLoop": s.infinite_loop,
            "localMusic": s.local_music,
            "ambientEnabled": s.ambient_enabled,
            "dndEnabled": s.dnd_enabled,
            "hidePanel": s.hide_panel,
            "killOnDetect": s.kill_on_detect,
            "scanIntervalS": s.scan_interval_s,
            "blockedProcesses": list(s.blocked_processes),
            "guardianMode": s.guardian_mode,
            "guardianEnabled": s.guardian_enabled,
            "selectedBooks": list(s.selected_books),
            "ambientReminders": s.ambient_reminders,
            "ambientReminderMin": s.ambient_reminder_min,
            "interceptCount": s.intercept_count,
            "oathCount": s.oath_count,
            "unlockCount": s.unlock_count,
            "unlockMinutes": s.unlock_minutes,
            "sessionElapsed": f"{h:02d}:{m:02d}:{sec:02d}",
            "sessionStart": s.session_start,
            "elapsedS": elapsed,
            "unlockedUntil": {k: v for k, v in dict(s.unlocked_until).items() if v > time.time()},
            "lastIntercepted": s.last_intercepted,
            "spotify": {
                "setUp": bool(s.spotify_client_id),
                "status": s.spotify_status,
                "user": s.spotify_user,
                "enabled": s.spotify_enabled,
                "shuffle": s.spotify_shuffle,
                "device": s.spotify_device,
                "active": s.spotify_active,
                "nowPlaying": s.now_playing,
                "moodPlaylists": {k: dict(v) for k, v in s.mood_playlists.items()},
            },
        }

    def get_state(self) -> dict[str, Any]:
        return self._serialise_state()

    # ── mood + mute ──────────────────────────────────────────────────────────

    def set_vibe(self, vibe: str) -> dict[str, Any]:
        try:
            value = Vibe(vibe)
        except ValueError:
            return {"ok": False, "error": f"Unknown vibe '{vibe}'"}
        with self._state.lock:
            self._state.current_vibe = value
        log.info("API vibe -> %s", vibe)
        return {**self._changed(), "vibe": vibe}

    def reapply_vibe(self) -> dict[str, Any]:
        """Re-send every desktop setting for the current mood."""
        with self._state.lock:
            self._state.reapply_requested = True
        return {"ok": True}

    def toggle_mute(self) -> dict[str, Any]:
        with self._state.lock:
            self._state.muted = not self._state.muted
        return {**self._changed(), "muted": self._state.muted}

    def set_mute(self, muted: bool) -> dict[str, Any]:
        with self._state.lock:
            self._state.muted = bool(muted)
        return {**self._changed(), "muted": self._state.muted}

    # ── audio ────────────────────────────────────────────────────────────────

    def set_volume(
        self,
        music: Optional[float] = None,
        binaural: Optional[float] = None,
        ambient: Optional[float] = None,
    ) -> dict[str, Any]:
        clamp = lambda v: max(0.0, min(1.0, float(v)))  # noqa: E731
        with self._state.lock:
            if music is not None:
                self._state.music_volume = clamp(music)
            if binaural is not None:
                self._state.binaural_volume = clamp(binaural)
            if ambient is not None:
                self._state.ambient_volume = clamp(ambient)
        return self._changed()

    def set_binaural_wave(self, wave: str) -> dict[str, Any]:
        if wave not in BINAURAL_WAVES:
            return {"ok": False, "error": f"Unknown wave '{wave}'"}
        with self._state.lock:
            self._state.binaural_wave = wave
        return {"ok": True, "wave": wave}

    def skip_track(self) -> dict[str, Any]:
        with self._state.lock:
            self._state.skip_requested = True
        return {"ok": True}

    def set_infinite_loop(self, enabled: bool) -> dict[str, Any]:
        with self._state.lock:
            self._state.infinite_loop = bool(enabled)
        return self._changed()

    # ── spotify ──────────────────────────────────────────────────────────────

    def spotify_set_client_id(self, client_id: str) -> dict[str, Any]:
        cid = (client_id or "").strip()
        if cid and (len(cid) != 32 or not all(c in "0123456789abcdef" for c in cid.lower())):
            return {"ok": False, "error": "A Spotify Client ID is 32 letters and digits."}
        with self._state.lock:
            self._state.spotify_client_id = cid
        return self._changed()

    def spotify_connect(self) -> dict[str, Any]:
        if self._spotify is None:
            return {"ok": False, "error": "Spotify unavailable"}
        if not self._state.spotify_client_id:
            return {"ok": False, "error": "Add your Spotify Client ID first."}
        self._spotify.request("login")
        return {"ok": True}

    def spotify_disconnect(self) -> dict[str, Any]:
        if self._spotify is not None:
            self._spotify.request("logout")
        return {"ok": True}

    def spotify_playlists(self) -> dict[str, Any]:
        if self._spotify is None:
            return {"ok": False, "error": "Spotify unavailable", "playlists": []}
        try:
            return {"ok": True, "playlists": self._spotify.list_playlists()}
        except Exception as e:
            log.warning("Listing playlists failed: %s", e)
            return {"ok": False, "error": str(e), "playlists": []}

    def set_mood_playlist(self, vibe: str, uri: str = "", name: str = "") -> dict[str, Any]:
        try:
            mood = Vibe(vibe).value
        except ValueError:
            return {"ok": False, "error": f"Unknown vibe '{vibe}'"}
        with self._state.lock:
            if uri:
                if not uri.startswith("spotify:"):
                    return {"ok": False, "error": "Not a Spotify URI"}
                self._state.mood_playlists[mood] = {"uri": uri, "name": name or uri}
            else:
                self._state.mood_playlists.pop(mood, None)
        return self._changed()

    def spotify_devices(self) -> dict[str, Any]:
        if self._spotify is None:
            return {"ok": False, "error": "Spotify unavailable", "devices": []}
        try:
            return {"ok": True, "devices": self._spotify.list_devices()}
        except Exception as e:
            return {"ok": False, "error": str(e), "devices": []}

    def set_spotify_device(self, name: str = "") -> dict[str, Any]:
        with self._state.lock:
            self._state.spotify_device = (name or "").strip()[:64]
        if self._spotify is not None:
            self._spotify.request("restart")
        return self._changed()

    def set_local_music(self, enabled: bool) -> dict[str, Any]:
        with self._state.lock:
            self._state.local_music = bool(enabled)
        return self._changed()

    def set_ambient_enabled(self, enabled: bool) -> dict[str, Any]:
        with self._state.lock:
            self._state.ambient_enabled = bool(enabled)
        return self._changed()

    def set_spotify_enabled(self, enabled: bool) -> dict[str, Any]:
        with self._state.lock:
            self._state.spotify_enabled = bool(enabled)
        return self._changed()

    def set_spotify_shuffle(self, enabled: bool) -> dict[str, Any]:
        with self._state.lock:
            self._state.spotify_shuffle = bool(enabled)
        if self._spotify is not None:
            self._spotify.request("restart")
        return self._changed()

    def spotify_control(self, action: str) -> dict[str, Any]:
        if action not in ("play", "pause", "next", "previous"):
            return {"ok": False, "error": f"Unknown action '{action}'"}
        if self._spotify is not None:
            self._spotify.request("control", action)
        return {"ok": True}

    # ── desktop ──────────────────────────────────────────────────────────────

    def set_temperature(self, kelvin: int) -> dict[str, Any]:
        with self._state.lock:
            self._state.screen_temp_k = max(2700, min(6500, int(kelvin)))
        return {**self._changed(), "kelvin": self._state.screen_temp_k}

    def set_dark_mode(self, dark: bool) -> dict[str, Any]:
        with self._state.lock:
            self._state.dark_mode = bool(dark)
        return self._changed()

    def set_accent_sync(self, enabled: bool) -> dict[str, Any]:
        with self._state.lock:
            self._state.accent_sync = bool(enabled)
        return self._changed()

    def set_dnd(self, enabled: bool) -> dict[str, Any]:
        with self._state.lock:
            self._state.dnd_enabled = bool(enabled)
        return {**self._changed(), "dndEnabled": self._state.dnd_enabled}

    def set_hide_panel(self, hidden: bool) -> dict[str, Any]:
        with self._state.lock:
            self._state.hide_panel = bool(hidden)
        return self._changed()

    # ── blocker ──────────────────────────────────────────────────────────────

    def set_kill_on_detect(self, enabled: bool) -> dict[str, Any]:
        with self._state.lock:
            self._state.kill_on_detect = bool(enabled)
        return self._changed()

    def set_scan_interval(self, seconds: int) -> dict[str, Any]:
        with self._state.lock:
            self._state.scan_interval_s = max(1, int(seconds))
        return self._changed()

    def add_blocked_process(self, name: str) -> dict[str, Any]:
        name = (name or "").strip()
        if not name:
            return {"ok": False, "error": "Empty name"}
        with self._state.lock:
            if name not in self._state.blocked_processes:
                self._state.blocked_processes.append(name)
            procs = list(self._state.blocked_processes)
        return {**self._changed(), "processes": procs}

    def remove_blocked_process(self, name: str) -> dict[str, Any]:
        with self._state.lock:
            if name in self._state.blocked_processes:
                self._state.blocked_processes.remove(name)
            procs = list(self._state.blocked_processes)
        return {**self._changed(), "processes": procs}

    # ── guardian ─────────────────────────────────────────────────────────────

    def add_book(self, title: str) -> dict[str, Any]:
        title = (title or "").strip()
        if not title:
            return {"ok": False, "error": "Empty title"}
        with self._state.lock:
            if title not in self._state.selected_books:
                self._state.selected_books.append(title)
            books = list(self._state.selected_books)
        return {**self._changed(), "books": books}

    def remove_book(self, title: str) -> dict[str, Any]:
        with self._state.lock:
            if title in self._state.selected_books:
                self._state.selected_books.remove(title)
            books = list(self._state.selected_books)
        return {**self._changed(), "books": books}

    def set_guardian_mode(self, mode: str) -> dict[str, Any]:
        if mode not in GUARDIAN_MODES:
            return {"ok": False, "error": f"Unknown mode '{mode}'"}
        with self._state.lock:
            self._state.guardian_mode = mode
        return {**self._changed(), "mode": mode}

    def set_guardian_enabled(self, enabled: bool) -> dict[str, Any]:
        with self._state.lock:
            self._state.guardian_enabled = bool(enabled)
        return self._changed()

    def get_books(self) -> dict[str, Any]:
        """Books that have verified passages."""
        from .services.guardian import available_books, load_passages

        return {"ok": True, "books": available_books(load_passages())}

    def set_unlock_minutes(self, minutes: int) -> dict[str, Any]:
        with self._state.lock:
            self._state.unlock_minutes = max(1, min(240, int(minutes)))
        return self._changed()

    def set_ambient_reminders(self, enabled: bool) -> dict[str, Any]:
        with self._state.lock:
            self._state.ambient_reminders = bool(enabled)
        return self._changed()

    def set_ambient_reminder(self, minutes: int) -> dict[str, Any]:
        with self._state.lock:
            self._state.ambient_reminder_min = max(5, int(minutes))
        return self._changed()

    # ── analytics + log ──────────────────────────────────────────────────────

    def get_weekly_analytics(self) -> dict[str, Any]:
        try:
            from .services.analytics import AnalyticsDB

            db = AnalyticsDB()
            try:
                data = db.weekly_summary()
            finally:
                db.close()
            return {"ok": True, "weekly": data}
        except Exception as e:
            return {"ok": False, "error": str(e), "weekly": []}

    def _db(self) -> Any:
        from .services.analytics import AnalyticsDB

        return AnalyticsDB()

    def get_timeline(self) -> dict[str, Any]:
        """This session minute by minute, plus Guardian events since it began."""
        start = float(self._state.session_start)
        try:
            db = self._db()
            try:
                minutes = db.activity_since(start - 60)
                events = db.intercepts_since(start)
            finally:
                db.close()
        except Exception as e:
            return {"ok": False, "error": str(e), "minutes": [], "events": []}
        return {"ok": True, "start": start, "now": time.time(),
                "minutes": [{"t": t, "vibe": v, "active": a} for t, v, a in minutes],
                "events": events}

    def get_history(self, days: int = 7) -> dict[str, Any]:
        """Minutes per day and mood, mood ranking, and Guardian counts."""
        lt = time.localtime()
        midnight = time.mktime((lt.tm_year, lt.tm_mon, lt.tm_mday, 0, 0, 0, 0, 0, -1))
        since = midnight - (int(days) - 1) * 86_400
        try:
            db = self._db()
            try:
                daily = db.daily_minutes(since)
                counts = db.action_counts(since)
                today = db.intercepts_since(midnight)
            finally:
                db.close()
        except Exception as e:
            return {"ok": False, "error": str(e), "days": [], "ranking": [], "counts": {}, "today": []}
        by_day: dict[str, dict[str, float]] = {}
        totals: dict[str, float] = {v.value: 0.0 for v in Vibe}
        for r in daily:
            by_day.setdefault(r["date"], {})[r["vibe"]] = r["minutes"]
            totals[r["vibe"]] = totals.get(r["vibe"], 0.0) + r["minutes"]
        out_days = []
        for i in range(int(days)):
            t = time.localtime(since + i * 86_400 + 3600)
            key = time.strftime("%Y-%m-%d", t)
            out_days.append({"date": key, "label": time.strftime("%a", t).upper(),
                             "moods": by_day.get(key, {})})
        ranking = sorted(({"vibe": k, "minutes": round(v)} for k, v in totals.items()),
                         key=lambda r: -r["minutes"])
        return {"ok": True, "days": out_days, "ranking": ranking, "counts": counts, "today": today}

    def get_bookshelf(self) -> dict[str, Any]:
        """Verified books with author and passage count."""
        from .services.guardian import load_passages

        books: dict[str, dict[str, Any]] = {}
        for p in load_passages():
            b = books.setdefault(p["book"], {"title": p["book"], "author": p.get("author", ""), "passages": 0})
            b["passages"] += 1
        return {"ok": True, "books": sorted(books.values(), key=lambda b: b["title"])}

    def get_desktop_changes(self) -> dict[str, Any]:
        """What Vibe changed on the desktop: the saved original next to now."""
        if self._desktop is None:
            return {"ok": True, "backend": "none", "rows": []}
        try:
            now = self._desktop.read_current() if self._original else {}
        except Exception as e:
            return {"ok": False, "error": str(e), "rows": []}
        rows = [{"key": k, "before": v, "now": now.get(k, v)} for k, v in self._original.items()]
        return {"ok": True, "backend": getattr(self._desktop, "name", "?"), "rows": rows}

    def get_log_tail(self, n: int = 100) -> dict[str, Any]:
        try:
            lines = config.LOG_FILE.read_text(encoding="utf-8", errors="replace").splitlines()
            return {"ok": True, "lines": lines[-int(n):]}
        except Exception as e:
            return {"ok": False, "lines": [str(e)]}

    # ── app ──────────────────────────────────────────────────────────────────

    def quit_app(self) -> dict[str, Any]:
        log.info("Quit requested from UI.")
        self._state.shutdown()
        if self._window is not None:
            self._window.destroy()
        return {"ok": True}
