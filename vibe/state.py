"""Shared application state."""
from __future__ import annotations

import logging
import threading
import time
from dataclasses import dataclass, field, fields
from typing import Any, Optional

from . import config
from .moods import Mood, MoodRegistry

log = logging.getLogger("vibe.state")


GUARDIAN_MODES = ("gentle", "firm", "oath")
BINAURAL_WAVES = ("alpha", "beta", "theta", "delta")

DEFAULT_BLOCKED = ["Discord", "steam", "heroic", "lutris"]


@dataclass
class AppState:
    """Single source of truth shared across all service threads.

    Writers take `lock`. Readers on other threads read single attributes
    without it (each read is atomic in CPython).
    """

    lock: threading.Lock = field(default_factory=threading.Lock, repr=False)
    stop_event: threading.Event = field(default_factory=threading.Event, repr=False)
    change_event: threading.Event = field(default_factory=threading.Event, repr=False)

    # Core
    moods: MoodRegistry = field(default_factory=MoodRegistry, repr=False)
    current_vibe: str = "Focus"       # always a name in `moods`
    running: bool = True
    muted: bool = False
    # Pause (runtime only): sound off, timer and mood minutes stop, Guardian rests.
    paused: bool = False
    paused_since: Optional[float] = None
    paused_total_s: float = 0.0
    pause_reason: str = ""            # "away" when away detection paused it
    # who made the last mood change: window | outside (shortcut, D-Bus, panel) | rule | pomodoro
    mood_source: str = "window"

    # Flow (persisted): Pomodoro lengths, away detection, mood rules
    pomo_work_min: int = 25
    pomo_break_min: int = 5
    pomo_long_min: int = 15
    pomo_rounds: int = 4              # a long break after this many rounds
    pomo_break_mood: str = "Chill"
    away_enabled: bool = True
    away_min: int = 5
    rules_enabled: bool = True
    mood_rules: list[dict[str, Any]] = field(default_factory=list)
    # Flow (runtime)
    pomo_phase: str = "off"           # off | work | break | long
    pomo_round: int = 0               # rounds started since Start
    pomo_left_s: float = 0.0
    pomo_work_mood: str = ""
    window_switches: int = -1         # front-window changes since start; -1 = not known yet
    front_app: str = ""               # last app in front that isn't Vibe
    last_rule: str = ""               # what the last rule did, for the Flow tab

    # Desktop (theme service)
    dark_mode: bool = True
    screen_temp_k: int = 4200
    accent_sync: bool = True
    panel_tint: bool = True           # whole panel in the mood's colour
    accents_matched: bool = True      # saved moods have the accents nearest their colour
    browser_tint: bool = True         # Brave too, once install.sh --brave has run
    window_tint: bool = True          # title bars and app highlights in the mood's colour
    code_tint: bool = True            # VS Code's bars too, when it is installed
    reapply_requested: bool = False

    # Audio
    local_music: bool = True          # play the local mood folders when Spotify isn't
    ambient_enabled: bool = True
    music_volume: float = 0.65
    binaural_volume: float = 0.20
    ambient_volume: float = 0.40
    binaural_wave: str = "alpha"
    infinite_loop: bool = True
    beat_enabled: bool = True         # the mascot dances to what the speakers play
    session_tab: bool = False         # runtime: the Session tab is showing ...
    window_shown: bool = True         # ... in a window that isn't hidden
    current_track: Optional[str] = None
    skip_requested: bool = False

    # Spotify (persisted)
    spotify_client_id: str = ""
    spotify_enabled: bool = True
    spotify_shuffle: bool = True
    spotify_device: str = ""          # Connect device name; "" = this computer's Spotify app
    # mood -> {"uri": ..., "name": ...}
    mood_playlists: dict[str, dict[str, str]] = field(default_factory=dict)
    # Spotify (runtime)
    spotify_status: str = "starting"
    spotify_user: Optional[str] = None
    spotify_active: bool = False      # Vibe is playing a Spotify playlist (local music stays off)
    now_playing: Optional[dict[str, Any]] = None

    # Global shortcuts (Cinnamon custom keybindings)
    shortcuts_enabled: bool = True     # written as Cinnamon custom keybindings at start
    shortcuts_prefix: str = "ctrl-alt"
    tray_enabled: bool = True
    notify_kinds: list[str] = field(default_factory=lambda: ["mood", "pause", "summary"])

    # Blocker
    dnd_enabled: bool = True
    hide_panel: bool = False
    kill_on_detect: bool = False
    scan_interval_s: int = 3
    # the shared watch list; a mood can have its own instead (Mood.watch_apps)
    blocked_processes: list[str] = field(default_factory=lambda: list(DEFAULT_BLOCKED))
    blocked_sites: list[str] = field(default_factory=list)
    silence_allow: list[str] = field(default_factory=list)   # apps a silent mood leaves alone

    # Guardian
    guardian_mode: str = "gentle"
    guardian_enabled: bool = True
    selected_books: list[str] = field(
        default_factory=lambda: ["Meditations", "Walden", "The Enchiridion"]
    )
    unlock_minutes: int = 15
    # app name -> unix time its unlock grant ends (runtime only)
    unlocked_until: dict[str, float] = field(default_factory=dict)
    ambient_reminders: bool = True
    ambient_reminder_min: int = 45

    # Session counters
    session_start: float = field(default_factory=time.time)
    intercept_count: int = 0
    oath_count: int = 0
    unlock_count: int = 0

    # Blocker -> Guardian bridge
    sentinel_intercept_event: threading.Event = field(default_factory=threading.Event, repr=False)
    last_intercepted: Optional[str] = None
    last_intercept_source: str = "app"      # app | site

    # ── moods ────────────────────────────────────────────────────────────────

    def current_mood(self) -> Mood:
        """The current mood; falls back to the first one if it was removed."""
        m = self.moods.get(self.current_vibe)
        if m is None:
            m = self.moods.get(self.moods.first())
        assert m is not None
        return m

    def watch_lists(self) -> tuple[list[str], list[str]]:
        """The apps and sites the Guardian watches in the current mood."""
        m = self.current_mood()
        if m.watch_apps is None:
            return list(self.blocked_processes), list(self.blocked_sites)
        return m.watch_apps, m.watch_sites

    @property
    def on_break(self) -> bool:
        return self.pomo_phase in ("break", "long")

    @property
    def resting(self) -> bool:
        """The Guardian rests while paused and during a Pomodoro break."""
        return self.paused or self.on_break

    # ── pause ────────────────────────────────────────────────────────────────

    @property
    def silent(self) -> bool:
        """Muted or paused: no music, tone or ambient."""
        return self.muted or self.paused

    def set_paused(self, on: bool, now: Optional[float] = None) -> bool:
        """Pause or resume; returns True if that changed anything."""
        now = now or time.time()
        with self.lock:
            if on and not self.paused:
                self.paused, self.paused_since = True, now
            elif not on and self.paused:
                self.paused_total_s += now - (self.paused_since or now)
                self.paused, self.paused_since = False, None
                self.pause_reason = ""
            else:
                return False
        return True

    def elapsed_s(self, now: Optional[float] = None) -> int:
        """Session time, not counting pauses."""
        now = now or time.time()
        paused = self.paused_total_s
        if self.paused and self.paused_since is not None:
            paused += now - self.paused_since
        return max(0, int(now - self.session_start - paused))

    # ── lifecycle ────────────────────────────────────────────────────────────

    def is_unlocked(self, app: str, now: Optional[float] = None) -> bool:
        until = self.unlocked_until.get(app.lower())
        return until is not None and (now or time.time()) < until

    def grant_unlock(self, app: str, minutes: Optional[int] = None) -> float:
        until = time.time() + 60 * (minutes or self.unlock_minutes)
        with self.lock:
            self.unlocked_until[app.lower()] = until
            self.unlock_count += 1
        return until

    def shutdown(self) -> None:
        """Ask every service to stop. Safe to call more than once."""
        with self.lock:
            self.running = False
        self.stop_event.set()
        self.change_event.set()

    def wait(self, seconds: float) -> bool:
        """Sleep up to `seconds`; return True early if shutdown was requested."""
        return self.stop_event.wait(seconds)

    def poke(self) -> None:
        """Wake services sleeping in wait_change() so a change shows at once."""
        self.change_event.set()

    def wait_change(self, seconds: float) -> bool:
        """Like wait(), but also wakes early on poke(). True means shutdown."""
        if self.change_event.wait(seconds):
            self.change_event.clear()
        return self.stop_event.is_set()

    # ── persistence ──────────────────────────────────────────────────────────

    def settings(self) -> dict[str, Any]:
        out: dict[str, Any] = {}
        with self.lock:
            for name in config.PERSISTED_FIELDS:
                value = getattr(self, name)
                if isinstance(value, MoodRegistry):
                    value = value.to_list()
                elif isinstance(value, list):
                    value = list(value)
                elif isinstance(value, dict):
                    value = {k: dict(v) for k, v in value.items()}
                out[name] = value
        return out

    def apply_settings(self, values: dict[str, Any]) -> None:
        """Load saved settings, skipping any value of the wrong type."""
        defaults = {f.name: getattr(self, f.name) for f in fields(self)}
        with self.lock:
            # Configs from before custom moods have no "moods": keep the built-ins.
            if "moods" in values:
                for problem in self.moods.load(values["moods"]):
                    log.warning("Skipping saved mood: %s", problem)
            for name, value in values.items():
                if name not in config.PERSISTED_FIELDS or name == "moods":
                    continue
                try:
                    setattr(self, name, _coerce(name, value, defaults[name]))
                except (TypeError, ValueError) as e:
                    log.warning("Ignoring saved %s=%r: %s", name, value, e)
            if not self.moods.has(self.current_vibe):
                self.current_vibe = self.moods.first()
            self.pomo_work_min = min(90, max(5, self.pomo_work_min))
            self.pomo_break_min = min(30, max(1, self.pomo_break_min))
            self.pomo_long_min = min(60, max(5, self.pomo_long_min))
            self.pomo_rounds = min(8, max(2, self.pomo_rounds))
            self.away_min = min(60, max(1, self.away_min))
            # playlists of moods that no longer exist
            self.mood_playlists = {k: v for k, v in self.mood_playlists.items() if self.moods.has(k)}

    def save(self) -> None:
        try:
            config.save(self.settings())
        except OSError as e:
            log.error("Could not save settings: %s", e)


def _coerce(name: str, value: Any, default: Any) -> Any:
    if isinstance(default, bool):
        if not isinstance(value, bool):
            raise TypeError("expected bool")
        return value
    if isinstance(default, int):
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise TypeError("expected number")
        return int(value)
    if isinstance(default, float):
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise TypeError("expected number")
        return max(0.0, min(1.0, float(value)))
    if isinstance(default, dict):
        if not isinstance(value, dict) or not all(
            isinstance(k, str) and isinstance(v, dict)
            and all(isinstance(x, str) and isinstance(y, str) for x, y in v.items())
            for k, v in value.items()
        ):
            raise TypeError("expected mapping of mood -> {uri, name}")
        return {k: dict(v) for k, v in value.items()}
    if name == "mood_rules":
        from .rules import clean_rules

        return clean_rules(value)
    if isinstance(default, list):
        if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
            raise TypeError("expected list of strings")
        return list(value)
    if isinstance(default, str):
        if not isinstance(value, str):
            raise TypeError("expected string")
        if name == "guardian_mode" and value not in GUARDIAN_MODES:
            raise ValueError("unknown mode")
        return value
    raise TypeError("unsupported field")
