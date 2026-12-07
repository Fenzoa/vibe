"""Linux Mint / Cinnamon backend, driven through `gsettings`.

Every key this backend writes is listed in KEYS. snapshot() stores each one
as gsettings prints it, and restore() writes those exact strings back, so the
user's settings come back unchanged whatever their type.
"""
from __future__ import annotations

import logging
import re
import subprocess
from pathlib import Path
from typing import Any, Callable, Optional

from .base import Desktop

log = logging.getLogger("vibe.platform.cinnamon")

BACKGROUND = "org.cinnamon.desktop.background"
INTERFACE = "org.cinnamon.desktop.interface"
CINNAMON_THEME = "org.cinnamon.theme"
PORTAL = "org.x.apps.portal"
NOTIFICATIONS = "org.cinnamon.desktop.notifications"
CINNAMON = "org.cinnamon"
COLOR = "org.cinnamon.settings-daemon.plugins.color"

KEYS: list[tuple[str, str]] = [
    (BACKGROUND, "picture-uri"),
    (BACKGROUND, "picture-options"),
    (INTERFACE, "gtk-theme"),
    (CINNAMON_THEME, "name"),
    (PORTAL, "color-scheme"),
    (NOTIFICATIONS, "display-notifications"),
    (CINNAMON, "panels-autohide"),
    (COLOR, "night-light-enabled"),
    (COLOR, "night-light-schedule-mode"),
    (COLOR, "night-light-temperature"),
]

THEME_DIRS = [Path("/usr/share/themes"), Path.home() / ".themes", Path.home() / ".local/share/themes"]
MINT_Y = re.compile(r"^Mint-Y(?P<dark>-Dark)?(?:-(?P<accent>[A-Za-z]+))?$")

Runner = Callable[[list[str]], str]


def _run_gsettings(args: list[str]) -> str:
    res = subprocess.run(["gsettings", *args], capture_output=True, text=True, timeout=5)
    if res.returncode != 0:
        raise RuntimeError(f"gsettings {' '.join(args)}: {res.stderr.strip()}")
    return res.stdout.strip()


def _quote(s: str) -> str:
    """GVariant string literal."""
    return "'" + s.replace("\\", "\\\\").replace("'", "\\'") + "'"


def theme_exists(name: str) -> bool:
    return any((d / name).is_dir() for d in THEME_DIRS)


class CinnamonDesktop(Desktop):
    name = "cinnamon"

    def __init__(self, run: Runner = _run_gsettings,
                 theme_check: Callable[[str], bool] = theme_exists) -> None:
        self._run = run
        self._theme_check = theme_check
        self._dark: Optional[bool] = None
        self._accent: Optional[str] = None
        self._original_accent: Optional[str] = None

    # ── gsettings helpers ────────────────────────────────────────────────────

    def _get(self, schema: str, key: str) -> str:
        return self._run(["get", schema, key])

    def _set(self, schema: str, key: str, value: str) -> None:
        self._run(["set", schema, key, value])
        log.info("%s %s = %s", schema, key, value)

    # ── save / restore ───────────────────────────────────────────────────────

    def read_current(self) -> dict[str, Any]:
        snap: dict[str, Any] = {}
        for schema, key in KEYS:
            try:
                snap[f"{schema} {key}"] = self._get(schema, key)
            except Exception as e:
                log.warning("Cannot read %s %s: %s", schema, key, e)
        return snap

    def snapshot(self) -> dict[str, Any]:
        snap = self.read_current()
        theme = snap.get(f"{INTERFACE} gtk-theme", "").strip("'")
        m = MINT_Y.match(theme)
        if m:
            self._dark = bool(m.group("dark"))
            self._accent = self._original_accent = m.group("accent")
        return snap

    def restore(self, snap: dict[str, Any]) -> None:
        failed = []
        for full_key, raw in snap.items():
            schema, key = full_key.split(" ", 1)
            try:
                self._set(schema, key, raw)
            except Exception as e:
                failed.append(full_key)
                log.error("Restore failed for %s: %s", full_key, e)
        if failed:
            raise RuntimeError(f"could not restore: {', '.join(failed)}")

    # ── changes ──────────────────────────────────────────────────────────────

    def set_wallpaper(self, image: Path) -> None:
        self._set(BACKGROUND, "picture-uri", _quote(image.resolve().as_uri()))
        self._set(BACKGROUND, "picture-options", "'zoom'")

    def set_dark_mode(self, dark: bool) -> None:
        self._dark = dark
        self._set(PORTAL, "color-scheme", "'prefer-dark'" if dark else "'prefer-light'")
        self._apply_theme()

    def set_accent(self, accent: str) -> None:
        self._accent = accent
        self._apply_theme()

    def _apply_theme(self) -> None:
        if self._dark is None:
            return
        accent = self._accent or self._original_accent
        name = "Mint-Y" + ("-Dark" if self._dark else "") + (f"-{accent}" if accent else "")
        if not self._theme_check(name):
            log.warning("Theme %s is not installed; leaving the theme alone.", name)
            return
        self._set(INTERFACE, "gtk-theme", _quote(name))
        self._set(CINNAMON_THEME, "name", _quote(name))

    def set_temperature(self, kelvin: int) -> None:
        if kelvin >= 6500:
            self._set(COLOR, "night-light-enabled", "false")
            return
        self._set(COLOR, "night-light-temperature", f"uint32 {int(kelvin)}")
        self._set(COLOR, "night-light-schedule-mode", "'always'")
        self._set(COLOR, "night-light-enabled", "true")

    def set_dnd(self, enabled: bool) -> None:
        self._set(NOTIFICATIONS, "display-notifications", "false" if enabled else "true")

    def set_panel_autohide(self, hidden: bool) -> None:
        current = self._get(CINNAMON, "panels-autohide")
        ids = re.findall(r"'(\d+):", current) or ["1"]
        value = "[" + ", ".join(f"'{i}:{'true' if hidden else 'false'}'" for i in ids) + "]"
        self._set(CINNAMON, "panels-autohide", value)
