"""Desktop look per mood (was Chameleon): wallpaper, light/dark, accent, warmth."""
from __future__ import annotations

import logging
from typing import Any, Optional

from .. import config
from ..platform import Desktop

log = logging.getLogger("vibe.theme")

WP_DIR = config.ASSET_DIR / "wallpapers"
POLL_INTERVAL = 0.5

VIBE_CONFIG: dict[str, dict[str, Any]] = {
    "Focus":  {"accent": "Purple", "dark": True,  "temp": 4200, "wp": "rainylibrary.jpg"},
    "Chill":  {"accent": "Blue",   "dark": True,  "temp": 5000, "wp": "oceanhorizon.jpg"},
    "Happy":  {"accent": "Sand",   "dark": False, "temp": 5800, "wp": "goldenhour.jpg"},
    "Stress": {"accent": "Red",    "dark": True,  "temp": 3200, "wp": "amberember.jpg"},
    "Sleep":  {"accent": "Teal",   "dark": True,  "temp": 2700, "wp": "movinggalaxy.jpg"},
}


class ThemeModule:
    def __init__(self, state: Any, desktop: Desktop) -> None:
        self.state = state
        self.desktop = desktop
        self.last_vibe: Optional[str] = None
        self.applied: dict[str, Any] = {}

    def _vibe_str(self) -> str:
        v = self.state.current_vibe
        return v.value if hasattr(v, "value") else str(v)

    def run(self) -> None:
        log.info("Theme service started.")
        while self.state.running:
            self.tick()
            self.state.wait(POLL_INTERVAL)
        log.info("Theme service stopped.")

    def tick(self) -> None:
        vibe = self._vibe_str()
        cfg = VIBE_CONFIG.get(vibe)
        if cfg is None:
            return

        if vibe != self.last_vibe:
            # A mood change resets the per-mood defaults; manual tweaks after
            # that (dark toggle, temperature slider) are kept until the next change.
            with self.state.lock:
                self.state.dark_mode = cfg["dark"]
                self.state.screen_temp_k = cfg["temp"]
            self.applied.pop("wallpaper", None)
            self.last_vibe = vibe
            log.info("Theme: mood %s", vibe)

        if getattr(self.state, "reapply_requested", False):
            with self.state.lock:
                self.state.reapply_requested = False
            self.applied.clear()

        wanted = {
            "wallpaper": WP_DIR / cfg["wp"],
            "dark": bool(self.state.dark_mode),
            "accent": cfg["accent"] if self.state.accent_sync else None,
            "temperature": int(self.state.screen_temp_k),
        }
        for key, value in wanted.items():
            if self.applied.get(key, object()) == value:
                continue
            self._apply(key, value)
            self.applied[key] = value

    def _apply(self, key: str, value: Any) -> None:
        try:
            if key == "wallpaper":
                if value.exists():
                    self.desktop.set_wallpaper(value)
                else:
                    log.warning("Wallpaper not found: %s", value)
            elif key == "dark":
                self.desktop.set_dark_mode(value)
            elif key == "accent":
                if value is not None:
                    self.desktop.set_accent(value)
            elif key == "temperature":
                self.desktop.set_temperature(value)
        except Exception:
            log.exception("Theme: failed to apply %s=%s", key, value)
