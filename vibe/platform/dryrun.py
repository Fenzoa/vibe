"""Backend that records what it would do and changes nothing."""
from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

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
            "temperature": 6500,
            "dnd": False,
            "panel_autohide": False,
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

    def set_accent(self, accent: str) -> None:
        self._record("accent", accent)

    def set_temperature(self, kelvin: int) -> None:
        self._record("temperature", kelvin)

    def set_dnd(self, enabled: bool) -> None:
        self._record("dnd", enabled)

    def set_panel_autohide(self, hidden: bool) -> None:
        self._record("panel_autohide", hidden)
