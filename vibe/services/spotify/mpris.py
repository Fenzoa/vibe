"""Talk to the Spotify desktop app over D-Bus (MPRIS) and start it if needed.

MPRIS gives instant now-playing info without Web API calls. Every function
returns None/False instead of raising when Spotify or D-Bus isn't there.
"""
from __future__ import annotations

import logging
import shutil
import subprocess
from typing import Any, Optional

log = logging.getLogger("vibe.spotify.mpris")

BUS_NAME = "org.mpris.MediaPlayer2.spotify"
OBJ_PATH = "/org/mpris/MediaPlayer2"
PLAYER = "org.mpris.MediaPlayer2.Player"
FLATPAK_ID = "com.spotify.Client"

try:
    import dbus  # system package python3-dbus
except ImportError:  # pragma: no cover
    dbus = None  # type: ignore[assignment]


def _player() -> Any:
    if dbus is None:
        return None
    try:
        bus = dbus.SessionBus()
        if not bus.name_has_owner(BUS_NAME):
            return None
        return bus.get_object(BUS_NAME, OBJ_PATH)
    except Exception as e:
        log.debug("MPRIS unavailable: %s", e)
        return None


def running() -> bool:
    return _player() is not None


def now_playing() -> Optional[dict[str, Any]]:
    obj = _player()
    if obj is None:
        return None
    try:
        props = dbus.Interface(obj, "org.freedesktop.DBus.Properties")
        meta = props.Get(PLAYER, "Metadata")
        status = str(props.Get(PLAYER, "PlaybackStatus"))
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
    }


def _call(method: str, *args: Any) -> bool:
    obj = _player()
    if obj is None:
        return False
    try:
        getattr(dbus.Interface(obj, PLAYER), method)(*args)
        return True
    except Exception as e:
        log.debug("MPRIS %s failed: %s", method, e)
        return False


def play_pause() -> bool:
    return _call("PlayPause")


def next_track() -> bool:
    return _call("Next")


def previous_track() -> bool:
    return _call("Previous")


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
