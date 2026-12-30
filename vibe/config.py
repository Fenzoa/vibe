"""Paths and persisted settings.

Files live in the XDG directories, never next to the code:
  ~/.config/vibe/config.json        settings (rewritten on every change)
  ~/.local/share/vibe/analytics.db  usage history
  ~/.local/state/vibe/vibe.log      log
  ~/.local/state/vibe/vibe.lock     single-instance lock
"""
from __future__ import annotations

import json
import logging
import os
import tempfile
from pathlib import Path
from typing import Any

log = logging.getLogger("vibe.config")

PACKAGE_DIR = Path(__file__).resolve().parent
REPO_DIR = PACKAGE_DIR.parent
ASSET_DIR = REPO_DIR / "assets"
UI_DIR = PACKAGE_DIR / "ui"


def _xdg(var: str, default: str) -> Path:
    # VIBE_HOME moves only Vibe's own folders (for tests and trial runs).
    # Never override XDG_CONFIG_HOME for that: dconf reads its database from
    # there but writes through the dconf service, which would read defaults
    # and write them to the real desktop.
    home = os.environ.get("VIBE_HOME")
    if home:
        return Path(home) / {".config": "config", ".local/share": "data", ".cache": "cache"}.get(default, "state")
    value = os.environ.get(var)
    base = Path(value) if value else Path.home() / default
    return base / "vibe"


CONFIG_DIR = _xdg("XDG_CONFIG_HOME", ".config")
DATA_DIR = _xdg("XDG_DATA_HOME", ".local/share")
STATE_DIR = _xdg("XDG_STATE_HOME", ".local/state")
CACHE_DIR = _xdg("XDG_CACHE_HOME", ".cache")   # panel icons; safe to delete

CONFIG_FILE = CONFIG_DIR / "config.json"
DB_FILE = DATA_DIR / "analytics.db"
LOG_FILE = STATE_DIR / "vibe.log"
LOCK_FILE = STATE_DIR / "vibe.lock"


def ensure_dirs() -> None:
    for d in (CONFIG_DIR, DATA_DIR, STATE_DIR):
        d.mkdir(parents=True, exist_ok=True)


# AppState fields that are saved between runs. Anything not listed here
# (counters, timers, runtime flags) starts fresh every launch.
PERSISTED_FIELDS: tuple[str, ...] = (
    "moods",              # before current_vibe: the mood must exist
    "current_vibe",
    "muted",
    "dark_mode",
    "screen_temp_k",
    "accent_sync",
    "panel_tint",
    "browser_tint",
    "window_tint",
    "code_tint",
    "accents_matched",
    "music_volume",
    "binaural_volume",
    "ambient_volume",
    "infinite_loop",
    "dnd_enabled",
    "hide_panel",
    "kill_on_detect",
    "scan_interval_s",
    "blocked_processes",
    "blocked_sites",
    "silence_allow",
    "guardian_mode",
    "guardian_enabled",
    "selected_books",
    "ambient_reminders",
    "ambient_reminder_min",
    "unlock_minutes",
    "spotify_client_id",
    "spotify_enabled",
    "spotify_shuffle",
    "mood_playlists",
    "spotify_device",
    "local_music",
    "ambient_enabled",
    "beat_enabled",
    "shortcuts_enabled",
    "shortcuts_prefix",
    "tray_enabled",
    "notify_kinds",
    "pomo_work_min",
    "pomo_break_min",
    "pomo_long_min",
    "pomo_rounds",
    "pomo_break_mood",
    "away_enabled",
    "away_min",
    "rules_enabled",
    "mood_rules",
)


def load(path: Path | None = None) -> dict[str, Any]:
    """Return saved settings, or {} if there are none or the file is unreadable."""
    path = path or CONFIG_FILE
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as e:
        log.warning("Ignoring unreadable config %s: %s", path, e)
        return {}
    if not isinstance(data, dict):
        return {}
    if not data.get("accents_matched"):
        from .moods import match_accents      # moods imports config
        match_accents(data.get("moods"))
    return {k: v for k, v in data.items() if k in PERSISTED_FIELDS}


def save(values: dict[str, Any], path: Path | None = None) -> None:
    """Write settings atomically so a crash mid-write never leaves a broken file."""
    path = path or CONFIG_FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".config-", suffix=".json")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(values, f, indent=2, ensure_ascii=False)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
