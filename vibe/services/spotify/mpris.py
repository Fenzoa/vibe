"""Talk to the Spotify desktop app over D-Bus (MPRIS) and start it if needed.

MPRIS gives instant now-playing info without Web API calls. Every function
returns None/False instead of raising when Spotify or D-Bus isn't there.
"""
from __future__ import annotations

import logging
import shutil
import subprocess
import time
from typing import Any, Optional

log = logging.getLogger("vibe.spotify.mpris")

BUS_PREFIX = "org.mpris.MediaPlayer2."
DEFAULT_PLAYER = "spotify"   # the Spotify desktop app; spotatui registers "spotatui"
OBJ_PATH = "/org/mpris/MediaPlayer2"
PLAYER = "org.mpris.MediaPlayer2.Player"
FLATPAK_ID = "com.spotify.Client"

try:
    import dbus  # system package python3-dbus
except ImportError:  # pragma: no cover
    dbus = None  # type: ignore[assignment]


def player_for_device(device_name: str) -> str:
    """MPRIS player name for a Connect device ('' = the desktop app)."""
    name = (device_name or "").strip().lower()
    return name if name and name.replace("-", "").replace("_", "").isalnum() else DEFAULT_PLAYER


def _player(player: str = DEFAULT_PLAYER) -> Any:
    if dbus is None:
        return None
    try:
        bus = dbus.SessionBus()
        name = BUS_PREFIX + player
        if not bus.name_has_owner(name):
            return None
        return bus.get_object(name, OBJ_PATH)
    except Exception as e:
        log.debug("MPRIS unavailable: %s", e)
        return None


def running(player: str = DEFAULT_PLAYER) -> bool:
    return _player(player) is not None


def now_playing(player: str = DEFAULT_PLAYER) -> Optional[dict[str, Any]]:
    obj = _player(player)
    if obj is None:
        return None
    try:
        props = dbus.Interface(obj, "org.freedesktop.DBus.Properties")
        meta = props.Get(PLAYER, "Metadata")
        status = str(props.Get(PLAYER, "PlaybackStatus"))
        try:
            position = int(props.Get(PLAYER, "Position")) / 1e6
        except Exception:
            position = None
    except Exception as e:
        log.debug("MPRIS read failed: %s", e)
        return None
    title = str(meta.get("xesam:title", "") or "")
    if not title:
        return None
    artists = meta.get("xesam:artist", []) or []
    return {
        "title": title,
        "artist": ", ".join(str(a) for a in artists),
        "album": str(meta.get("xesam:album", "") or ""),
        "art": str(meta.get("mpris:artUrl", "") or "") or None,
        "playing": status == "Playing",
        "source": "spotify",
        "length": (int(meta.get("mpris:length", 0) or 0) / 1e6) or None,
        "position": position,
        "at": time.time(),
    }


def _call(method: str, *args: Any, player: str = DEFAULT_PLAYER) -> bool:
    obj = _player(player)
    if obj is None:
        return False
    try:
        getattr(dbus.Interface(obj, PLAYER), method)(*args)
        return True
    except Exception as e:
        log.debug("MPRIS %s failed: %s", method, e)
        return False


def play_pause(player: str = DEFAULT_PLAYER) -> bool:
    return _call("PlayPause", player=player)


def next_track(player: str = DEFAULT_PLAYER) -> bool:
    return _call("Next", player=player)


def previous_track(player: str = DEFAULT_PLAYER) -> bool:
    return _call("Previous", player=player)


def launch() -> bool:
    """Start the Spotify desktop app (Flatpak or native), detached."""
    if shutil.which("flatpak"):
        ok = subprocess.run(["flatpak", "info", FLATPAK_ID], capture_output=True).returncode == 0
        if ok:
            cmd = ["flatpak", "run", FLATPAK_ID]
        else:
            cmd = []
    else:
        cmd = []
    if not cmd and shutil.which("spotify"):
        cmd = ["spotify"]
    if not cmd:
        log.warning("Spotify desktop app not found.")
        return False
    subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                     start_new_session=True)
    log.info("Starting Spotify: %s", " ".join(cmd))
    return True
