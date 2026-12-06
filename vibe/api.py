from __future__ import annotations

import json
import logging
import threading
import time
from pathlib import Path
from typing import TYPE_CHECKING, Any, Optional

if TYPE_CHECKING:
    import webview

log     = logging.getLogger("vibe.api")
LOGFILE = Path(__file__).parent / "vibe.log"


def _vibe_cls():
    """Lazy import — avoids circular dependency from main import."""
    from main import Vibe  # noqa: PLC0415
    return Vibe


class VibeAPI:
    """
    Every public method is callable from JavaScript as
    window.pywebview.api.methodName(args).
    Methods must be synchronous; pywebview handles thread marshalling.
    """

    def __init__(self, state: Any) -> None:
        self.state       = state
        self.window: Optional["webview.Window"] = None
        self.push_thread: Optional[threading.Thread] = None
        self.last_snapshot: dict[str, Any] = {}
        self.push_lock   = threading.Lock()

    # ── Window registration ───────────────────────────────────────────────────

    def set_window(self, window: "webview.Window") -> None:
        """Called once from main.py after create_window.  Starts push loop."""
        self.window = window
        self._start_push_loop()

    # ── State push loop ───────────────────────────────────────────────────────

    def _start_push_loop(self) -> None:
        if self.push_thread is not None and self.push_thread.is_alive():
            return  # already running — never start twice

        def loop() -> None:
            while self.state.running:
                try:
                    snap = self._serialise_state()
                    if snap != self.last_snapshot and self.window is not None:
                        payload = json.dumps(snap, ensure_ascii=False)
                        # Escape backtick + backslash for JS template literal
                        safe = payload.replace("\\", "\\\\").replace("`", "\\`")
                        self.window.evaluate_js(  # type: ignore[attr-defined]
                            f"window.vibeStateUpdate(JSON.parse(`{safe}`))"
                        )
                        self.last_snapshot = snap
                except Exception as e:
                    log.debug("Push loop error: %s", e)
                time.sleep(0.8)

        self.push_thread = threading.Thread(target=loop, name="StatePush", daemon=True)
        self.push_thread.start()
        log.info("State push loop started.")

    # ── Serialisation ─────────────────────────────────────────────────────────

    def _serialise_state(self) -> dict[str, Any]:
        s       = self.state
        elapsed = int(time.time() - s.session_start)
        h, rem  = divmod(elapsed, 3600)
        m, sec  = divmod(rem, 60)
        vibe_val = s.current_vibe.value if hasattr(s.current_vibe, "value") else str(s.current_vibe)
        return {
            "currentVibe":        vibe_val,
            "currentTrack":       getattr(s, "current_track", None),  # ← Sonic sets this
            "running":            s.running,
            "muted":              s.muted,
            "darkMode":           s.dark_mode,
            "screenTempK":        s.screen_temp_k,
            "accentSync":         s.accent_sync,
            "taskbarBlur":        s.taskbar_blur,
            "musicVolume":        round(float(s.music_volume), 3),
            "binauralVolume":     round(float(s.binaural_volume), 3),
            "ambientVolume":      round(float(s.ambient_volume), 3),
            "binauralWave":       s.binaural_wave,
            "infiniteLoop":       s.infinite_loop,
            "dndEnabled":         s.dnd_enabled,
            "hideTaskbar":        s.hide_taskbar,
            "killOnDetect":       s.kill_on_detect,
            "scanIntervalS":      s.scan_interval_s,
            "blockedProcesses":   list(s.blocked_processes),
            "guardianMode":       s.guardian_mode,
            "guardianEnabled":    s.guardian_enabled,
            "selectedBooks":      list(s.selected_books),
            "ambientReminderMin": s.ambient_reminder_min,
            "interceptCount":     s.intercept_count,
            "oathCount":          s.oath_count,
            "sessionElapsed":     f"{h:02d}:{m:02d}:{sec:02d}",
        }

    # ── Public API — state reads ───────────────────────────────────────────────

    def get_state(self) -> dict[str, Any]:
        return self._serialise_state()

    # ── Public API — vibe & mute ──────────────────────────────────────────────

    def set_vibe(self, vibe: str) -> dict[str, Any]:
        try:
            Vibe = _vibe_cls()
            with self.state.lock:
                self.state.current_vibe = Vibe(vibe)
            log.info("API vibe → %s", vibe)
            return {"ok": True, "vibe": vibe}
        except (ValueError, Exception) as e:
            return {"ok": False, "error": str(e)}

    def toggle_mute(self) -> dict[str, Any]:
        with self.state.lock:
            self.state.muted = not self.state.muted
        return {"ok": True, "muted": self.state.muted}

    def set_mute(self, muted: bool) -> dict[str, Any]:
        with self.state.lock:
            self.state.muted = bool(muted)
        return {"ok": True, "muted": self.state.muted}

    # ── Public API — volumes ──────────────────────────────────────────────────

    def set_volume(
        self,
        music:    Optional[float] = None,
        binaural: Optional[float] = None,
        ambient:  Optional[float] = None,
    ) -> dict[str, Any]:
        with self.state.lock:
            if music    is not None: self.state.music_volume    = max(0.0, min(1.0, float(music)))
            if binaural is not None: self.state.binaural_volume = max(0.0, min(1.0, float(binaural)))
            if ambient  is not None: self.state.ambient_volume  = max(0.0, min(1.0, float(ambient)))
        return {"ok": True}

    def set_binaural_wave(self, wave: str) -> dict[str, Any]:
        if wave not in ("alpha", "beta", "theta", "delta"):
            return {"ok": False, "error": f"Unknown wave '{wave}'"}
        with self.state.lock:
            self.state.binaural_wave = wave
        return {"ok": True, "wave": wave}

    # ── Public API — Sonic / playlist ─────────────────────────────────────────

    def skip_track(self) -> dict[str, Any]:
        """
        Signal SonicModule to advance to the next track immediately.
        SonicModule.tick() reads state.skip_requested on every 0.4 s poll.
        """
        with self.state.lock:
            self.state.skip_requested = True
        return {"ok": True}

    def set_infinite_loop(self, enabled: bool) -> dict[str, Any]:
        with self.state.lock:
            self.state.infinite_loop = bool(enabled)
        return {"ok": True}

    # ── Public API — system ───────────────────────────────────────────────────

    def set_temperature(self, kelvin: int) -> dict[str, Any]:
        with self.state.lock:
            self.state.screen_temp_k = max(2700, min(6500, int(kelvin)))
        return {"ok": True, "kelvin": self.state.screen_temp_k}

    def set_dnd(self, enabled: bool) -> dict[str, Any]:
        with self.state.lock:
            self.state.dnd_enabled = bool(enabled)
        return {"ok": True, "dndEnabled": self.state.dnd_enabled}

    def set_hide_taskbar(self, hidden: bool) -> dict[str, Any]:
        with self.state.lock:
            self.state.hide_taskbar = bool(hidden)
        return {"ok": True}

    def set_kill_on_detect(self, enabled: bool) -> dict[str, Any]:
        with self.state.lock:
            self.state.kill_on_detect = bool(enabled)
        return {"ok": True}

    def set_accent_sync(self, enabled: bool) -> dict[str, Any]:
        with self.state.lock:
            self.state.accent_sync = bool(enabled)
        return {"ok": True}

    def set_dark_mode(self, dark: bool) -> dict[str, Any]:
        with self.state.lock:
            self.state.dark_mode = bool(dark)
        return {"ok": True}

    def set_taskbar_blur(self, enabled: bool) -> dict[str, Any]:
        with self.state.lock:
            self.state.taskbar_blur = bool(enabled)
        return {"ok": True}

    def set_scan_interval(self, seconds: int) -> dict[str, Any]:
        with self.state.lock:
            self.state.scan_interval_s = max(1, int(seconds))
        return {"ok": True}

    # ── Public API — sentinel processes ──────────────────────────────────────

    def add_blocked_process(self, name: str) -> dict[str, Any]:
        name = name.strip()
        if not name:
            return {"ok": False, "error": "Empty name"}
        if not name.lower().endswith(".exe"):
            name += ".exe"
        with self.state.lock:
            if name not in self.state.blocked_processes:
                self.state.blocked_processes.append(name)
        return {"ok": True, "processes": list(self.state.blocked_processes)}

    def remove_blocked_process(self, name: str) -> dict[str, Any]:
        with self.state.lock:
            try:
                self.state.blocked_processes.remove(name)
            except ValueError:
                pass
        return {"ok": True, "processes": list(self.state.blocked_processes)}

    # ── Public API — guardian books ───────────────────────────────────────────

    def add_book(self, title: str) -> dict[str, Any]:
        title = title.strip()
        if not title:
            return {"ok": False, "error": "Empty title"}
        with self.state.lock:
            if title not in self.state.selected_books:
                self.state.selected_books.append(title)
        return {"ok": True, "books": list(self.state.selected_books)}

    def remove_book(self, title: str) -> dict[str, Any]:
        with self.state.lock:
            try:
                self.state.selected_books.remove(title)
            except ValueError:
                pass
        return {"ok": True, "books": list(self.state.selected_books)}

    def set_guardian_mode(self, mode: str) -> dict[str, Any]:
        if mode not in ("gentle", "firm", "oath"):
            return {"ok": False, "error": f"Unknown mode '{mode}'"}
        with self.state.lock:
            self.state.guardian_mode = mode
        return {"ok": True, "mode": mode}

    def set_guardian_enabled(self, enabled: bool) -> dict[str, Any]:
        with self.state.lock:
            self.state.guardian_enabled = bool(enabled)
        return {"ok": True}

    def set_ambient_reminder(self, minutes: int) -> dict[str, Any]:
        with self.state.lock:
            self.state.ambient_reminder_min = max(5, int(minutes))
        return {"ok": True}

    # ── Public API — analytics & log ─────────────────────────────────────────

    def get_weekly_analytics(self) -> dict[str, Any]:
        try:
            from vibe_sentinel import AnalyticsDB  # noqa: PLC0415
            db   = AnalyticsDB()
            data = db.weekly_summary()
            db.close()
            return {"ok": True, "weekly": data}
        except Exception as e:
            return {"ok": False, "error": str(e), "weekly": []}

    def get_log_tail(self, n: int = 100) -> dict[str, Any]:
        try:
            lines = LOGFILE.read_text(encoding="utf-8", errors="replace").splitlines()
            return {"ok": True, "lines": lines[-n:]}
        except Exception as e:
            return {"ok": False, "lines": [str(e)]}

    # ── Public API — app control ──────────────────────────────────────────────

    def quit_app(self) -> dict[str, Any]:
        log.info("Quit requested from UI.")
        with self.state.lock:
            self.state.running = False
        if self.window is not None:
            self.window.destroy()  # type: ignore[attr-defined]
        return {"ok": True}
