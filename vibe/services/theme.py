"""Desktop look per mood (was Chameleon): wallpaper, light/dark, theme family,
accent, warmth, icons, cursor, text size, animations, sounds and backlight.
A None value means "the user's own": the backend puts that back if Vibe
changed it for an earlier mood, and otherwise leaves it alone."""
from __future__ import annotations

import logging
from typing import Any, Optional

from ..platform import Desktop

log = logging.getLogger("vibe.theme")

POLL_INTERVAL = 0.5

EXTRA_SETTERS = {
    "family": "set_theme_family", "icons": "set_icon_theme", "cursor": "set_cursor_theme",
    "text": "set_text_scale", "animations": "set_animations", "sounds": "set_event_sounds",
    "brightness": "set_brightness", "tint": "set_tint_colour", "panel_tint": "set_panel_tint", "browser_tint": "set_browser_tint",
    "window_tint": "set_window_tint", "code_tint": "set_code_tint",
}


class ThemeModule:
    def __init__(self, state: Any, desktop: Desktop) -> None:
        self.state = state
        self.desktop = desktop
        self.last_vibe: Optional[tuple[Any, ...]] = None
        self.applied: dict[str, Any] = {}

    def run(self) -> None:
        log.info("Theme service started.")
        while self.state.running:
            self.tick()
            self.state.wait_change(POLL_INTERVAL)
        log.info("Theme service stopped.")

    def tick(self) -> None:
        mood = self.state.current_mood()
        # An edit in the Moods tab counts as a change, so it shows at once.
        vibe = (mood.name, mood.wallpaper, mood.dark, mood.warmth, mood.accent)

        if vibe != self.last_vibe:
            # A mood change resets the per-mood defaults; manual tweaks after
            # that (dark toggle, temperature slider) are kept until the next change.
            with self.state.lock:
                self.state.dark_mode = mood.dark
                self.state.screen_temp_k = mood.warmth
            self.applied.pop("wallpaper", None)
            if self.last_vibe is None or self.last_vibe[0] != mood.name:
                log.info("Theme: mood %s", mood.name)
            self.last_vibe = vibe

        if getattr(self.state, "reapply_requested", False):
            with self.state.lock:
                self.state.reapply_requested = False
            self.applied.clear()

        wanted = {
            # family first, so the dark/accent change after it builds the right theme name
            "family": mood.theme_family,
            "wallpaper": mood.wallpaper_path(),
            "dark": bool(self.state.dark_mode),
            "accent": mood.accent if self.state.accent_sync else None,
            "tint": mood.colour if self.state.accent_sync else None,
            "panel_tint": bool(self.state.panel_tint),
            "browser_tint": bool(self.state.browser_tint),
            "window_tint": bool(self.state.window_tint),
            "code_tint": bool(self.state.code_tint),
            "temperature": int(self.state.screen_temp_k),
            "icons": mood.icon_theme,
            "cursor": mood.cursor_theme,
            "text": mood.text_scale,
            "animations": mood.animations,
            "sounds": mood.event_sounds,
            "brightness": mood.brightness,
        }
        todo = [(k, v) for k, v in wanted.items() if self.applied.get(k, object()) != v]
        if not todo:
            return
        with self.desktop.batch():
            for key, value in todo:
                self._apply(key, value)
                self.applied[key] = value

    def _apply(self, key: str, value: Any) -> None:
        try:
            if key == "wallpaper":
                if value is None:
                    pass
                elif value.exists():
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
            else:
                getattr(self.desktop, EXTRA_SETTERS[key])(value)
        except Exception:
            log.exception("Theme: failed to apply %s=%s", key, value)
