"""Backend that records what it would do and changes nothing."""
from __future__ import annotations

import logging
from pathlib import Path
from typing import Any, Optional

from .base import Desktop

log = logging.getLogger("vibe.platform.dryrun")


class DryRunDesktop(Desktop):
    name = "dry-run"
    crash_safe = False  # nothing real to recover

    def __init__(self) -> None:
        self.calls: list[tuple[str, Any]] = []
        self.current: dict[str, Any] = {
            "wallpaper": None,
            "dark": True,
            "accent": None,
            "tint": None,
            "panel_tint": False,
            "browser_tint": False,
            "window_tint": False,
            "code_tint": False,
            "temperature": 6500,
            "dnd": False,
            "panel_autohide": False,
            "theme_family": None,
            "icon_theme": None,
            "cursor_theme": None,
            "text_scale": None,
            "animations": None,
            "event_sounds": None,
            "brightness": None,
            "workspace_count": None,
        }

    def _record(self, what: str, value: Any) -> None:
        self.calls.append((what, value))
        self.current[what] = value
        log.info("[dry-run] %s -> %s", what, value)

    def snapshot(self) -> dict[str, Any]:
        return dict(self.current)

    def restore(self, snap: dict[str, Any]) -> None:
        for key, value in snap.items():
            self._record(key, value)

    def set_wallpaper(self, image: Path) -> None:
        self._record("wallpaper", str(image))

    def set_dark_mode(self, dark: bool) -> None:
        self._record("dark", dark)

    def set_accent(self, accent: Optional[str]) -> None:
        self._record("accent", accent)

    def set_tint_colour(self, colour: Optional[str]) -> None:
        self._record("tint", colour)

    def set_panel_tint(self, enabled: bool) -> None:
        self._record("panel_tint", enabled)

    def set_browser_tint(self, enabled: bool) -> None:
        self._record("browser_tint", enabled)

    def set_window_tint(self, enabled: bool) -> None:
        self._record("window_tint", enabled)

    def set_code_tint(self, enabled: bool) -> None:
        self._record("code_tint", enabled)

    def set_temperature(self, kelvin: int) -> None:
        self._record("temperature", kelvin)

    def set_dnd(self, enabled: bool) -> None:
        self._record("dnd", enabled)

    def set_panel_autohide(self, hidden: bool) -> None:
        self._record("panel_autohide", hidden)

    def set_theme_family(self, family: Optional[str]) -> None:
        self._extra("theme_family", family)

    def set_icon_theme(self, name: Optional[str]) -> None:
        self._extra("icon_theme", name)

    def set_cursor_theme(self, name: Optional[str]) -> None:
        self._extra("cursor_theme", name)

    def set_text_scale(self, factor: Optional[float]) -> None:
        self._extra("text_scale", factor)

    def set_animations(self, enabled: Optional[bool]) -> None:
        self._extra("animations", enabled)

    def set_event_sounds(self, enabled: Optional[bool]) -> None:
        self._extra("event_sounds", enabled)

    def set_brightness(self, factor: Optional[float]) -> None:
        self._extra("brightness", factor)

    def set_workspace_count(self, count: Optional[int]) -> None:
        self._extra("workspace_count", count)

    def _extra(self, what: str, value: Any) -> None:
        # like the real backend: "yours" is a no-op unless Vibe changed it
        if value is None and self.current.get(what) is None:
            return
        self._record(what, value)
