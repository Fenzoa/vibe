"""JS bridge: every public method is callable as window.pywebview.api.<name>()."""
from __future__ import annotations

import json
import logging
import shutil
import subprocess
import threading
import time
from datetime import date
from pathlib import Path
from typing import TYPE_CHECKING, Any, Callable, Optional

from . import config, moods, rules
from .moods import Mood, MoodError
from .platform.tint import BraveTint
from .platform.vscode import CodeTint
from .services.sites import clean_site
from .state import BINAURAL_WAVES, GUARDIAN_MODES

if TYPE_CHECKING:
    import webview

log = logging.getLogger("vibe.api")

PUSH_INTERVAL_S = 0.8
# pywebview answers a JS call by running evaluate_js on the calling window
# after the method returns. Destroying that window inside the call leaves the
# answer waiting forever in a non-daemon thread, and the process never exits.
# So a window is destroyed a moment after the call has answered.
DESTROY_DELAY_S = 0.3


def destroy_soon(window: Any, delay: float = DESTROY_DELAY_S) -> None:
    def later() -> None:
        time.sleep(delay)
        try:
            window.destroy()
        except Exception:
            log.exception("Window destroy failed.")

    threading.Thread(target=later, name="DestroyWindow", daemon=True).start()
WALLPAPER_TYPES = {".jpg", ".jpeg", ".png", ".webp"}
WALLPAPER_MAX_BYTES = 40 * 1024 * 1024


FLOW_LIMITS = {"pomo_work_min": (5, 90), "pomo_break_min": (1, 30), "pomo_long_min": (5, 60),
               "pomo_rounds": (2, 8), "away_min": (1, 60)}


THUMB_WIDTH = 480


def thumb_url(path: Path) -> str:
    """file:// url of a small cached copy of a wallpaper; the full image if that fails.

    The wallpapers are up to 8K: decoding them at full size for every preview made the window lag.
    """
    try:
        st = path.stat()
        out = config.CACHE_DIR / "thumbs" / f"{path.stem}-{st.st_size:x}-{int(st.st_mtime):x}.jpg"
        if not out.exists():
            from PIL import Image
            out.parent.mkdir(parents=True, exist_ok=True)
            with Image.open(path) as im:
                im.draft("RGB", (THUMB_WIDTH, THUMB_WIDTH))   # fast JPEG downscale while decoding
                im = im.convert("RGB")
                im.thumbnail((THUMB_WIDTH, THUMB_WIDTH))
                tmp = out.with_suffix(".tmp")
                im.save(tmp, "JPEG", quality=82)
                tmp.replace(out)
        return out.as_uri()
    except Exception as e:  # noqa: BLE001 - a preview must never break the dashboard
        log.debug("thumbnail for %s failed: %s", path, e)
        return path.as_uri()


def mood_js(m: Mood) -> dict[str, Any]:
    """A mood as the dashboard uses it: saved fields plus palette and wallpaper preview."""
    wp = m.wallpaper_path()
    if m.wallpaper:
        wp_name = moods.WALLPAPER_NAMES.get(m.wallpaper) or Path(m.wallpaper).stem.replace("-", " ").replace("_", " ").title()
    else:
        wp_name = "Unchanged"
    return {
        **m.to_dict(), **m.palette(), "slug": m.slug,
        "wpUrl": thumb_url(wp) if wp is not None and wp.exists() else "",
        "wpName": wp_name,
    }


class VibeAPI:
    def __init__(self, state: Any, spotify: Any = None, desktop: Any = None,
                 original: Optional[dict[str, Any]] = None, hooks: Any = None,
                 shortcuts: Any = None) -> None:
        self._state = state
        self._hooks = hooks
        self._shortcuts = shortcuts
        self._shortcut_moods: Optional[list[str]] = None
        self._notifier: Any = None
        self._tray: Any = None
        self._flow: Any = None
        self._hidden = False
        self._spotify = spotify
        self._desktop = desktop
        self._original = dict(original or {})
        # Leading underscore: pywebview does not expose these to JS.
        self._window: Optional["webview.Window"] = None
        self._push_thread: Optional[threading.Thread] = None
        self._last_snapshot: dict[str, Any] = {}
        self._brave = BraveTint()
        self._code = CodeTint()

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
                        # ASCII only: pywebview's GTK backend gives WebKit the
                        # script length in characters where bytes are meant, so
                        # any multi-byte character (kana, accents) cut the end off.
                        payload = json.dumps(snap, ensure_ascii=True)
                        self._window.evaluate_js(f"window.vibeStateUpdate({payload})")
                        self._last_snapshot = snap
                except Exception as e:
                    log.warning("State push failed: %s", e)
                self._state.wait(PUSH_INTERVAL_S)

        self._push_thread = threading.Thread(target=loop, name="StatePush", daemon=True)
        self._push_thread.start()
        log.info("State push loop started.")

    def _changed(self) -> dict[str, Any]:
        self._state.poke()  # services apply the change now, not at their next poll
        self._state.save()
        self._resync_shortcuts()
        return {"ok": True}

    def _resync_shortcuts(self) -> None:
        """A mood added, renamed or removed changes the shortcut list."""
        names = self._state.moods.names()
        if self._shortcuts is None or not self._state.shortcuts_enabled or names == self._shortcut_moods:
            return
        self._shortcut_moods = names
        from .services import shortcuts

        threading.Thread(target=shortcuts.sync, args=(self._state, self._shortcuts),
                         name="Shortcuts", daemon=True).start()

    # ── serialisation ────────────────────────────────────────────────────────

    def _serialise_state(self) -> dict[str, Any]:
        s = self._state
        elapsed = s.elapsed_s()
        h, rem = divmod(elapsed, 3600)
        m, sec = divmod(rem, 60)
        return {
            "currentVibe": s.current_vibe,
            "moods": [mood_js(m) for m in s.moods.all()],
            "currentTrack": s.current_track,
            "running": s.running,
            "muted": s.muted,
            "paused": s.paused,
            "pauseReason": s.pause_reason,
            "flow": {
                "phase": s.pomo_phase, "round": s.pomo_round,
                "roundInSet": (max(1, s.pomo_round) - 1) % s.pomo_rounds + 1,
                "leftS": int(round(s.pomo_left_s)), "workMood": s.pomo_work_mood,
                "workMin": s.pomo_work_min, "breakMin": s.pomo_break_min, "longMin": s.pomo_long_min,
                "rounds": s.pomo_rounds, "breakMood": s.pomo_break_mood,
                "awayEnabled": s.away_enabled, "awayMin": s.away_min,
                "rulesEnabled": s.rules_enabled, "rules": [dict(r) for r in s.mood_rules],
                "frontApp": s.front_app, "lastRule": s.last_rule, "moodSource": s.mood_source,
                "windows": self._flow.windows.name if self._flow is not None else "none",
            },
            "trayEnabled": s.tray_enabled,
            "notifyKinds": list(s.notify_kinds),
            "darkMode": s.dark_mode,
            "screenTempK": s.screen_temp_k,
            "accentSync": s.accent_sync,
            "panelTint": s.panel_tint,
            "browserTint": s.browser_tint,
            "browserTintReady": self._brave.ready(),
            "windowTint": s.window_tint,
            "codeTint": s.code_tint,
            "codeTintReady": self._code.ready(),
            "musicVolume": round(float(s.music_volume), 3),
            "binauralVolume": round(float(s.binaural_volume), 3),
            "ambientVolume": round(float(s.ambient_volume), 3),
            "binauralWave": s.binaural_wave,
            "infiniteLoop": s.infinite_loop,
            "localMusic": s.local_music,
            "ambientEnabled": s.ambient_enabled,
            "beatEnabled": s.beat_enabled,
            "dndEnabled": s.dnd_enabled,
            "hidePanel": s.hide_panel,
            "killOnDetect": s.kill_on_detect,
            "scanIntervalS": s.scan_interval_s,
            "blockedProcesses": list(s.blocked_processes),
            "blockedSites": list(s.blocked_sites),
            "watching": dict(zip(("apps", "sites"), s.watch_lists())),
            "silenceAllow": list(s.silence_allow),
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

    def set_vibe(self, vibe: str, source: str = "window") -> dict[str, Any]:
        if isinstance(vibe, str) and not self._state.moods.has(vibe):
            # from a shortcut or the command line: match without case
            vibe = next((n for n in self._state.moods.names() if n.lower() == vibe.strip().lower()), vibe)
        if not isinstance(vibe, str) or not self._state.moods.has(vibe):
            return {"ok": False, "error": f"Unknown mood '{vibe}'"}
        with self._state.lock:
            self._state.current_vibe = vibe
            self._state.mood_source = str(source)
        log.info("API vibe -> %s (%s)", vibe, source)
        if source == "outside":
            self._notice("mood", vibe, "Mood changed")
        return {**self._changed(), "vibe": vibe}

    # ── mood editor ──────────────────────────────────────────────────────────

    def list_moods(self) -> dict[str, Any]:
        return {
            "ok": True, "moods": [mood_js(m) for m in self._state.moods.all()],
            "max": moods.MAX_MOODS, "shapes": list(moods.SHAPES), "waves": list(moods.WAVES),
            "accents": list(moods.ACCENTS), "themeFamilies": list(moods.THEME_FAMILIES),
            "wallpapers": [{"file": f, "name": n, "url": thumb_url(moods.WALLPAPER_DIR / f)}
                           for f, n in moods.WALLPAPER_NAMES.items()],
            "presets": list(moods.BUILTINS),
        }

    def list_desktop_options(self) -> dict[str, Any]:
        """Installed icon and cursor themes, for the mood editor."""
        from .platform.cinnamon import installed_themes

        try:
            found = installed_themes()
        except Exception as e:
            log.warning("Listing themes failed: %s", e)
            found = {"icons": [], "cursors": []}
        return {"ok": True, **found, "backlight": self._has_backlight()}

    def _has_backlight(self) -> bool:
        return bool(self._original.get("backlight percentage")) or getattr(self._desktop, "name", "") == "dry-run"

    def save_mood(self, data: dict[str, Any], original: str = "") -> dict[str, Any]:
        """Add a mood, or update `original` (which may rename it)."""
        st = self._state
        try:
            if original:
                with st.lock:
                    mood = st.moods.update(original, data)
                    if mood.name != original:
                        if st.current_vibe == original:
                            st.current_vibe = mood.name
                        if original in st.mood_playlists:
                            st.mood_playlists[mood.name] = st.mood_playlists.pop(original)
                        st.mood_rules = rules.rename_mood(st.mood_rules, original, mood.name)
                        if st.pomo_break_mood == original:
                            st.pomo_break_mood = mood.name
                if mood.name != original:
                    self._rename_history(original, mood.name)
                    log.info("Mood %s renamed to %s", original, mood.name)
                else:
                    log.info("Mood %s saved", mood.name)
            else:
                with st.lock:
                    mood = st.moods.add(data)
                log.info("Mood %s added", mood.name)
        except MoodError as e:
            return {"ok": False, "error": str(e)}
        return {**self._changed(), "mood": mood_js(mood)}

    def _rename_history(self, old: str, new: str) -> None:
        try:
            db = self._db()
            try:
                db.rename_vibe(old, new)
            finally:
                db.close()
        except Exception as e:
            log.warning("Could not move history from %s to %s: %s", old, new, e)

    def delete_mood(self, name: str) -> dict[str, Any]:
        st = self._state
        try:
            with st.lock:
                names = st.moods.names()
                if name in names and st.current_vibe == name and len(names) > 1:
                    i = names.index(name)
                    st.current_vibe = names[i + 1] if i + 1 < len(names) else names[i - 1]
                st.moods.remove(name)
                st.mood_playlists.pop(name, None)
                st.mood_rules = rules.drop_mood(st.mood_rules, name)
                if st.pomo_break_mood == name:
                    st.pomo_break_mood = "Chill" if st.moods.has("Chill") else st.moods.first()
        except MoodError as e:
            return {"ok": False, "error": str(e)}
        log.info("Mood %s deleted", name)
        return {**self._changed(), "current": st.current_vibe}

    def reset_mood(self, name: str) -> dict[str, Any]:
        try:
            with self._state.lock:
                mood = self._state.moods.reset(name)
        except MoodError as e:
            return {"ok": False, "error": str(e)}
        log.info("Mood %s reset to its preset", name)
        return {**self._changed(), "mood": mood_js(mood)}

    def pick_wallpaper(self) -> dict[str, Any]:
        """Ask for an image and copy it into Vibe's own folder, so the mood
        keeps working if the original is moved."""
        if self._window is None:
            return {"ok": False, "error": "No window"}
        import webview

        picked = self._window.create_file_dialog(
            webview.FileDialog.OPEN,
            file_types=("Images (*.jpg;*.jpeg;*.png;*.webp)",),
        )
        if not picked:
            return {"ok": True, "cancelled": True}
        return self._import_wallpaper(Path(picked[0]))

    def _import_wallpaper(self, src: Path) -> dict[str, Any]:
        if src.suffix.lower() not in WALLPAPER_TYPES:
            return {"ok": False, "error": "Pick a JPG, PNG or WebP image"}
        try:
            if src.stat().st_size > WALLPAPER_MAX_BYTES:
                return {"ok": False, "error": "That image is over 40 MB"}
            folder = config.DATA_DIR / "wallpapers"
            folder.mkdir(parents=True, exist_ok=True)
            dest = folder / src.name
            n = 1
            while dest.exists() and dest.read_bytes() != src.read_bytes():
                dest = folder / f"{src.stem}-{n}{src.suffix}"
                n += 1
            if not dest.exists():
                shutil.copyfile(src, dest)
        except OSError as e:
            return {"ok": False, "error": f"Could not copy the image: {e}"}
        return {"ok": True, "wallpaper": str(dest), "url": thumb_url(dest),
                "name": dest.stem.replace("-", " ").replace("_", " ").title()}

    def reapply_vibe(self) -> dict[str, Any]:
        """Re-send every desktop setting for the current mood."""
        with self._state.lock:
            self._state.reapply_requested = True
        self._state.poke()
        return {"ok": True}

    def toggle_mute(self) -> dict[str, Any]:
        with self._state.lock:
            self._state.muted = not self._state.muted
        return {**self._changed(), "muted": self._state.muted}

    def set_paused(self, paused: bool, source: str = "window",
                   since: Optional[float] = None) -> dict[str, Any]:
        """Pause: sound off, timer and mood minutes stop, the Guardian rests.
        `since` backdates the pause (away detection: from when you left)."""
        if self._state.set_paused(bool(paused), since if paused and since else None):
            if paused:
                with self._state.lock:
                    self._state.pause_reason = "away" if source == "away" else ""
            log.info("Session %s (%s).", "paused" if paused else "resumed", source)
            if source == "away":
                self._notice("pause", "Vibe paused: you're away",
                             "Resume when you're back: the window, the panel icon or the shortcut.")
            elif source == "outside":
                self._notice("pause", "Vibe paused" if paused else "Vibe resumed",
                             "Sound off, timer stopped, the Guardian rests." if paused else self._state.current_vibe)
        return {"ok": True, "paused": self._state.paused}

    # ── flow: Pomodoro, away, rules ──────────────────────────────────────────

    def pomodoro(self, action: str) -> dict[str, Any]:
        if self._flow is None:
            return {"ok": False, "error": "The Flow service isn't running."}
        p = self._flow.pomodoro
        if action == "start":
            p.start()
        elif action == "stop":
            p.stop()
        elif action == "skip":
            p.skip()
        else:
            return {"ok": False, "error": f"Unknown action {action!r}"}
        return {"ok": True, "phase": self._state.pomo_phase}

    def set_flow(self, key: str, value: Any) -> dict[str, Any]:
        """One Flow setting: a length in minutes, a switch, or the break mood."""
        st = self._state
        if key in FLOW_LIMITS:
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                return {"ok": False, "error": "Expected a number."}
            lo, hi = FLOW_LIMITS[key]
            value = int(min(hi, max(lo, value)))
            if st.pomo_phase != "off" and key in ("pomo_work_min", "pomo_break_min", "pomo_long_min"):
                # the running phase keeps its length, minus the change
                phase = {"pomo_work_min": "work", "pomo_break_min": "break", "pomo_long_min": "long"}[key]
                if st.pomo_phase == phase:
                    with st.lock:
                        st.pomo_left_s = max(0.0, st.pomo_left_s + 60 * (value - getattr(st, key)))
        elif key in ("away_enabled", "rules_enabled"):
            value = bool(value)
        elif key == "pomo_break_mood":
            if not isinstance(value, str) or not st.moods.has(value):
                return {"ok": False, "error": f"Unknown mood '{value}'"}
        else:
            return {"ok": False, "error": f"Unknown setting {key!r}"}
        with st.lock:
            setattr(st, key, value)
        log.info("Flow: %s = %s", key, value)
        return {**self._changed(), key: value}

    def save_rules(self, values: Any) -> dict[str, Any]:
        """Replace the rule list. Any invalid rule refuses the whole list."""
        st = self._state
        if not isinstance(values, list):
            return {"ok": False, "error": "Expected a list of rules."}
        if len(values) > rules.MAX_RULES:
            return {"ok": False, "error": f"At most {rules.MAX_RULES} rules."}
        try:
            cleaned = [rules.clean_rule(v, st.moods.names()) for v in values]
        except rules.RuleError as e:
            return {"ok": False, "error": str(e)}
        with st.lock:
            st.mood_rules = cleaned
        log.info("Rules saved: %d.", len(cleaned))
        return {**self._changed(), "rules": cleaned}

    def status(self) -> dict[str, Any]:
        """A short summary for D-Bus and the panel icon."""
        s = self._state
        return {"mood": s.current_vibe, "paused": s.paused, "muted": s.muted,
                "elapsedS": s.elapsed_s(), "moods": s.moods.names()}

    def _start_tray(self) -> None:
        if self._tray is None:
            return
        from gi.repository import GLib

        GLib.idle_add(self._tray.start)

    def set_tray(self, enabled: bool) -> dict[str, Any]:
        with self._state.lock:
            self._state.tray_enabled = bool(enabled)
        self._state.save()
        if self._tray is not None:
            if enabled and self._tray.icon is None:
                self._start_tray()
            elif not enabled:
                from gi.repository import GLib

                GLib.idle_add(lambda: (self._tray.stop(), False)[1])
        return {"ok": True, "tray": self._state.tray_enabled}

    def set_notify(self, kind: str, enabled: bool) -> dict[str, Any]:
        from .services.notify import KINDS

        if kind not in KINDS:
            return {"ok": False, "error": f"Unknown kind {kind}"}
        with self._state.lock:
            kinds = [k for k in self._state.notify_kinds if k != kind]
            if enabled:
                kinds.append(kind)
            self._state.notify_kinds = [k for k in KINDS if k in kinds]
        return {**self._changed(), "kinds": self._state.notify_kinds}

    def try_notification(self) -> dict[str, Any]:
        """Setup's "Try" button."""
        if self._notifier is None:
            return {"ok": False, "error": "not available"}
        how = self._notifier.send("mood", "Vibe", f"Notifications work. Mood: {self._state.current_vibe}",
                                  force=True)
        return {"ok": how in ("sent", "panel", "dry-run"), "how": how}

    def _notice(self, kind: str, title: str, body: str = "") -> None:
        if self._notifier is not None:
            try:
                self._notifier.send(kind, title, body)
            except Exception:
                log.exception("Notification failed.")

    def _beat(self, strength: float) -> None:
        """From the beat service: let the mascot dance."""
        if self._window is not None:
            try:
                self._window.evaluate_js(f"window.vibeBeat && window.vibeBeat({strength:.2f})")
            except Exception as e:
                log.debug("Beat push failed: %s", e)

    def _show_window(self) -> None:
        w = self._window
        if w is None:
            return
        try:
            w.show()
            w.restore()
            self._hidden, self._state.window_shown = False, True
        except Exception:
            log.exception("Showing the window failed.")

    def _hide_window(self) -> None:
        if self._window is not None:
            try:
                self._window.hide()
                self._hidden, self._state.window_shown = True, False
            except Exception:
                log.exception("Hiding the window failed.")

    def _toggle_window(self) -> None:
        self._show_window() if self._hidden else self._hide_window()

    def toggle_pause(self, source: str = "window") -> dict[str, Any]:
        return self.set_paused(not self._state.paused, source)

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
        if not isinstance(vibe, str) or not self._state.moods.has(vibe):
            return {"ok": False, "error": f"Unknown mood '{vibe}'"}
        mood = vibe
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

    def set_beat_enabled(self, enabled: bool) -> dict[str, Any]:
        with self._state.lock:
            self._state.beat_enabled = bool(enabled)
        return self._changed()

    def set_session_tab(self, showing: bool) -> dict[str, Any]:
        """The dashboard says whether its Session tab can be seen."""
        self._state.session_tab = bool(showing)
        return {"ok": True}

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

    def set_panel_tint(self, enabled: bool) -> dict[str, Any]:
        with self._state.lock:
            self._state.panel_tint = bool(enabled)
        return self._changed()

    def set_browser_tint(self, enabled: bool) -> dict[str, Any]:
        with self._state.lock:
            self._state.browser_tint = bool(enabled)
        return self._changed()

    def set_window_tint(self, enabled: bool) -> dict[str, Any]:
        with self._state.lock:
            self._state.window_tint = bool(enabled)
        return self._changed()

    def set_code_tint(self, enabled: bool) -> dict[str, Any]:
        with self._state.lock:
            self._state.code_tint = bool(enabled)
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

    def add_watch(self, name: str, kind: str = "app", mood: str = "") -> dict[str, Any]:
        """Watch an app or a site: in one mood's own list, or the shared one (mood "")."""
        if kind not in ("app", "site"):
            return {"ok": False, "error": f"Unknown kind {kind!r}"}
        name = clean_site(name) if kind == "site" else str(name or "").strip()[:64]
        if not name:
            return {"ok": False, "error": "Name the site, e.g. youtube." if kind == "site" else "Name the app."}
        return self._edit_watch(kind, mood, lambda names: names if name.lower() in {n.lower() for n in names}
                                else [*names, name], name)

    def remove_watch(self, name: str, kind: str = "app", mood: str = "") -> dict[str, Any]:
        if kind not in ("app", "site"):
            return {"ok": False, "error": f"Unknown kind {kind!r}"}
        return self._edit_watch(kind, mood, lambda names: [n for n in names if n != name], name)

    def _edit_watch(self, kind: str, mood: str, change: Callable[[list[str]], list[str]],
                    name: str) -> dict[str, Any]:
        st = self._state
        try:
            with st.lock:
                if mood:
                    m = st.moods.get(mood)
                    if m is None:
                        return {"ok": False, "error": f"Unknown mood '{mood}'"}
                    if m.watch_apps is None:
                        return {"ok": False, "error": f"{mood} uses the shared list."}
                    key = "watch_sites" if kind == "site" else "watch_apps"
                    st.moods.update(mood, {key: change(getattr(m, key))})
                else:
                    key = "blocked_sites" if kind == "site" else "blocked_processes"
                    setattr(st, key, change(getattr(st, key)))
        except MoodError as e:
            return {"ok": False, "error": str(e)}
        return {**self._changed(), "name": name}

    def set_own_watch(self, mood: str, own: bool) -> dict[str, Any]:
        """Give a mood its own watch list (starting as a copy of the shared one),
        or put it back on the shared list."""
        st = self._state
        try:
            with st.lock:
                m = st.moods.get(mood)
                if m is None:
                    return {"ok": False, "error": f"Unknown mood '{mood}'"}
                if own and m.watch_apps is None:
                    st.moods.update(mood, {"watch_apps": list(st.blocked_processes),
                                           "watch_sites": list(st.blocked_sites)})
                elif not own:
                    st.moods.update(mood, {"watch_apps": None, "watch_sites": []})
        except MoodError as e:
            return {"ok": False, "error": str(e)}
        log.info("%s uses %s watch list.", mood, "its own" if own else "the shared")
        return self._changed()

    # ── silence ──────────────────────────────────────────────────────────────

    def add_silence_allow(self, name: str) -> dict[str, Any]:
        """An app that keeps its sound in moods that silence other apps."""
        name = str(name or "").strip()[:64]
        if not name:
            return {"ok": False, "error": "Name the app."}
        with self._state.lock:
            if name.lower() not in {n.lower() for n in self._state.silence_allow}:
                self._state.silence_allow = [*self._state.silence_allow, name]
        return {**self._changed(), "name": name}

    def remove_silence_allow(self, name: str) -> dict[str, Any]:
        with self._state.lock:
            self._state.silence_allow = [n for n in self._state.silence_allow if n != name]
        return self._changed()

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
                "minutes": [{"t": t, "vibe": v, "active": a, "switches": n} for t, v, a, n in minutes],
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
                streak = db.day_streak(date(lt.tm_year, lt.tm_mon, lt.tm_mday))
                today = db.intercepts_since(midnight)
            finally:
                db.close()
        except Exception as e:
            return {"ok": False, "error": str(e), "days": [], "ranking": [], "counts": {}, "today": [], "streak": 0}
        by_day: dict[str, dict[str, float]] = {}
        # deleted moods keep their history in the database but leave the charts
        totals: dict[str, float] = {name: 0.0 for name in self._state.moods.names()}
        for r in daily:
            if r["vibe"] not in totals:
                continue
            by_day.setdefault(r["date"], {})[r["vibe"]] = r["minutes"]
            totals[r["vibe"]] += r["minutes"]
        out_days = []
        for i in range(int(days)):
            t = time.localtime(since + i * 86_400 + 3600)
            key = time.strftime("%Y-%m-%d", t)
            out_days.append({"date": key, "label": time.strftime("%a", t).upper(),
                             "moods": by_day.get(key, {})})
        ranking = sorted(({"vibe": k, "minutes": round(v)} for k, v in totals.items()),
                         key=lambda r: -r["minutes"])
        return {"ok": True, "days": out_days, "ranking": ranking, "counts": counts, "today": today,
                "streak": streak}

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

    # ── hooks ────────────────────────────────────────────────────────────────

    def list_hooks(self) -> dict[str, Any]:
        """The hook scripts Vibe found and how each one did last time."""
        from .services import hooks

        folder = self._hooks.folder if self._hooks is not None else hooks.hooks_dir()
        rows = self._hooks.describe() if self._hooks is not None else hooks.describe(folder)
        home = str(Path.home())
        shown = str(folder)
        if shown.startswith(home + "/"):
            shown = "~" + shown[len(home):]
        dry = bool(self._hooks is not None and self._hooks.dry_run)
        return {"ok": True, "folder": shown, "dryRun": dry, "hooks": rows}

    def open_hooks_folder(self) -> dict[str, Any]:
        from .services import hooks

        try:
            folder = hooks.ensure_folder(self._hooks.folder if self._hooks is not None else None)
            subprocess.Popen(["xdg-open", str(folder)], stdin=subprocess.DEVNULL,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                             start_new_session=True)
        except (OSError, FileNotFoundError) as e:
            log.warning("Could not open the hooks folder: %s", e)
            return {"ok": False, "error": str(e)}
        return {"ok": True}

    # ── shortcuts ────────────────────────────────────────────────────────────

    def get_shortcuts(self) -> dict[str, Any]:
        from .services import shortcuts

        if self._shortcuts is None:
            return {"ok": False, "error": "not available"}
        return shortcuts.describe(self._state, self._shortcuts)

    def set_shortcuts(self, enabled: bool, prefix: str = "") -> dict[str, Any]:
        from .services import shortcuts

        if self._shortcuts is None:
            return {"ok": False, "error": "not available"}
        with self._state.lock:
            self._state.shortcuts_enabled = bool(enabled)
            if prefix in shortcuts.PREFIXES:
                self._state.shortcuts_prefix = prefix
        self._state.save()
        self._shortcut_moods = self._state.moods.names()
        return shortcuts.sync(self._state, self._shortcuts)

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
            destroy_soon(self._window)
        return {"ok": True}
