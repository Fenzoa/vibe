"""Linux Mint / Cinnamon backend, driven through `gsettings`.

Every key this backend writes is listed in KEYS. snapshot() stores each one
as gsettings prints it, and restore() writes those exact strings back, so the
user's settings come back unchanged whatever their type.
"""
from __future__ import annotations

import logging
import re
import subprocess
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Callable, Optional

from . import tint, tint_gtk, vscode
from .base import Desktop

log = logging.getLogger("vibe.platform.cinnamon")

BACKGROUND = "org.cinnamon.desktop.background"
INTERFACE = "org.cinnamon.desktop.interface"
CINNAMON_THEME = "org.cinnamon.theme"
PORTAL = "org.x.apps.portal"
NOTIFICATIONS = "org.cinnamon.desktop.notifications"
CINNAMON = "org.cinnamon"
COLOR = "org.cinnamon.settings-daemon.plugins.color"
SOUND = "org.cinnamon.desktop.sound"
WM_PREFS = "org.cinnamon.desktop.wm.preferences"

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
    (INTERFACE, "icon-theme"),
    (INTERFACE, "cursor-theme"),
    (INTERFACE, "text-scaling-factor"),
    (INTERFACE, "enable-animations"),
    (CINNAMON, "desktop-effects"),
    (SOUND, "event-sounds"),
    (WM_PREFS, "num-workspaces"),
]

# Not a gsettings key: the laptop backlight, set through Cinnamon's power
# service so no root is needed. Stored in the snapshot like the others.
BACKLIGHT = "backlight percentage"
POWER = ("--dest", "org.cinnamon.SettingsDaemon.Power",
         "--object-path", "/org/cinnamon/SettingsDaemon/Power")
SCREEN = "org.cinnamon.SettingsDaemon.Power.Screen"
MIN_BACKLIGHT = 5
# Not a gsettings key either: the policy file that colours Brave (tint.py).
BRAVE = "brave theme"
# Nor this: the colour entry in VS Code's settings.json (vscode.py).
CODE = "vscode colours"

THEME_DIRS = [Path("/usr/share/themes"), Path.home() / ".themes", Path.home() / ".local/share/themes"]
MINT = re.compile(r"^(?P<family>Mint-[YL])(?P<dark>-Dark(?:er)?)?(?:-(?P<accent>[A-Za-z]+))?$")

Runner = Callable[[list[str]], str]


def _run_gsettings(args: list[str]) -> str:
    res = subprocess.run(["gsettings", *args], capture_output=True, text=True, timeout=5)
    if res.returncode != 0:
        raise RuntimeError(f"gsettings {' '.join(args)}: {res.stderr.strip()}")
    return res.stdout.strip()


def _quote(s: str) -> str:
    """GVariant string literal."""
    return "'" + s.replace("\\", "\\\\").replace("'", "\\'") + "'"


def _run_gdbus(args: list[str]) -> str:
    res = subprocess.run(["gdbus", "call", "--session", *args], capture_output=True, text=True, timeout=5)
    if res.returncode != 0:
        raise RuntimeError(f"gdbus {' '.join(args)}: {res.stderr.strip()}")
    return res.stdout.strip()


def theme_exists(name: str) -> bool:
    return any((d / name).is_dir() for d in THEME_DIRS)


ICON_DIRS = [Path("/usr/share/icons"), Path.home() / ".icons", Path.home() / ".local/share/icons"]
NOT_ICON_THEMES = {"hicolor", "locolor", "default", "LoginIcons"}


def installed_themes(dirs: Optional[list[Path]] = None) -> dict[str, list[str]]:
    """Icon and cursor themes the user can pick, by folder name."""
    icons: set[str] = set()
    cursors: set[str] = set()
    for base in dirs or ICON_DIRS:
        try:
            entries = list(base.iterdir())
        except OSError:
            continue
        for d in entries:
            if not d.is_dir() or d.name in NOT_ICON_THEMES:
                continue
            if (d / "cursors").is_dir():
                cursors.add(d.name)
            index = d / "index.theme"
            if not index.is_file():
                continue
            try:
                text = index.read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
            if re.search(r"^Hidden\s*=\s*true", text, re.M | re.I):
                continue
            if re.search(r"^Directories\s*=\s*\S", text, re.M):
                icons.add(d.name)
    return {"icons": sorted(icons, key=str.lower), "cursors": sorted(cursors, key=str.lower)}


def shell_theme_exists(name: str) -> bool:
    """The Cinnamon panel/menu part of a theme (Mint-L-Darker has none)."""
    return any((d / name / "cinnamon").is_dir() for d in THEME_DIRS)


class CinnamonDesktop(Desktop):
    name = "cinnamon"

    def __init__(self, run: Runner = _run_gsettings,
                 theme_check: Callable[[str], bool] = theme_exists,
                 shell_check: Optional[Callable[[str], bool]] = None,
                 bus: Runner = _run_gdbus,
                 panel_theme: Optional[Callable[[str, Optional[str]], Optional[str]]] = None,
                 accent_colour: Callable[[str], Optional[str]] = tint.accent_colour,
                 brave: Optional[tint.BraveTint] = None,
                 app_theme: Optional[Callable[[str, Optional[str]], Optional[str]]] = None,
                 code: Optional[vscode.CodeTint] = None) -> None:
        self._run = run
        real = run is _run_gsettings      # a fake gsettings must not reach real files
        self._panel_theme = panel_theme or (tint.build_panel_theme if real else lambda base, colour: None)
        self._app_theme = app_theme or (tint_gtk.build_gtk_theme if real else lambda base, colour: None)
        self._accent_colour = accent_colour
        self._brave = brave or (tint.BraveTint() if real else None)
        self._code = code or (vscode.CodeTint() if real else None)
        self._tint_panel = False
        self._tint_windows = False
        self._tint_code = False
        self._code_written = False
        self._tint_colour: Optional[str] = None
        self._tint_browser = False
        self._brave_written = False
        self._theme_check = theme_check
        self._shell_check = shell_check or (theme_check if theme_check is not theme_exists else shell_theme_exists)
        self._bus = bus
        self._dark: Optional[bool] = None
        self._accent: Optional[str] = None
        self._original_accent: Optional[str] = None
        self._family: Optional[str] = None
        self._original_family: Optional[str] = None
        # what snapshot() saw, and which keys Vibe has written since
        self._orig: dict[str, str] = {}
        self._held = False          # inside batch(): theme writes wait for the end
        self._theme_due = False
        self._theme_name: Optional[tuple[Any, ...]] = None   # name, tint colour, what is tinted
        self._written: set[str] = set()
        self._snapped = False
        self._backlight_set: Optional[int] = None

    # ── gsettings helpers ────────────────────────────────────────────────────

    def _get(self, schema: str, key: str) -> str:
        return self._run(["get", schema, key])

    def _set(self, schema: str, key: str, value: str) -> None:
        self._run(["set", schema, key, value])
        self._written.add(f"{schema} {key}")
        log.info("%s %s = %s", schema, key, value)

    def _set_or_yours(self, schema: str, key: str, value: Optional[str]) -> None:
        """Write value; None puts back the user's own value if Vibe changed it."""
        full = f"{schema} {key}"
        if value is not None:
            self._set(schema, key, value)
        elif full in self._written and full in self._orig:
            self._run(["set", schema, key, self._orig[full]])
            self._written.discard(full)
            log.info("%s %s back to %s", schema, key, self._orig[full])

    # ── backlight ────────────────────────────────────────────────────────────

    def _get_backlight(self) -> int:
        out = self._bus([*POWER, "--method", f"{SCREEN}.GetPercentage"])
        m = re.search(r"uint32 (\d+)", out)
        if not m:
            raise RuntimeError(f"unexpected reply {out!r}")
        return int(m.group(1))

    def _put_backlight(self, percent: int) -> int:
        """Set the backlight; returns the level it really took (the hardware
        has coarser steps than 1%, so asking for 19 can give 18)."""
        out = self._bus([*POWER, "--method", f"{SCREEN}.SetPercentage", str(int(percent))])
        m = re.search(r"uint32 (\d+)", out)
        got = int(m.group(1)) if m else int(percent)
        log.info("Backlight = %d%% (asked %d%%)", got, percent)
        return got

    def _backlight_moved(self) -> bool:
        """True if someone changed the backlight since Vibe last set it."""
        return self._backlight_set is not None and abs(self._get_backlight() - self._backlight_set) > 1

    # ── save / restore ───────────────────────────────────────────────────────

    def read_current(self) -> dict[str, Any]:
        snap: dict[str, Any] = {}
        for schema, key in KEYS:
            try:
                snap[f"{schema} {key}"] = self._get(schema, key)
            except Exception as e:
                log.warning("Cannot read %s %s: %s", schema, key, e)
        try:
            snap[BACKLIGHT] = str(self._get_backlight())
        except Exception as e:
            log.debug("No backlight to read: %s", e)
        if self._brave and self._brave.ready():
            try:
                snap[BRAVE] = self._brave.read()
            except OSError as e:
                log.warning("Cannot read Brave's theme: %s", e)
        if self._code and self._code.ready():
            try:
                snap[CODE] = self._code.read()
            except (OSError, ValueError) as e:
                log.warning("Cannot read VS Code's settings; leaving them alone: %s", e)
        return snap

    def snapshot(self) -> dict[str, Any]:
        snap = self.read_current()
        self._orig = {k: v for k, v in snap.items() if isinstance(v, str)}
        self._written.clear()
        self._brave_written = self._code_written = False
        self._snapped = True
        theme = snap.get(f"{INTERFACE} gtk-theme", "").strip("'")
        m = MINT.match(theme)
        if m:
            self._dark = bool(m.group("dark"))
            self._accent = self._original_accent = m.group("accent")
            self._family = self._original_family = m.group("family")
        return snap

    def restore(self, snap: dict[str, Any]) -> None:
        """Put back what Vibe changed. After a crash (no snapshot in this run)
        everything in the saved file is put back."""
        self._theme_name = None  # the theme on screen is the user's again
        failed = []
        recovering = not self._snapped
        for full_key, raw in snap.items():
            try:
                if full_key == BACKLIGHT:
                    self._restore_backlight(int(raw), recovering)
                    continue
                if full_key == BRAVE:
                    if self._brave and self._brave.ready() and (recovering or self._brave_written):
                        self._brave.write(raw)
                        self._brave_written = False
                    continue
                if full_key == CODE:
                    if self._code and self._code.ready() and (recovering or self._code_written):
                        self._code.restore(raw)
                        self._code_written = False
                    continue
                if not recovering and full_key not in self._written:
                    continue
                schema, key = full_key.split(" ", 1)
                self._set(schema, key, raw)
            except Exception as e:
                failed.append(full_key)
                log.error("Restore failed for %s: %s", full_key, e)
        if failed:
            raise RuntimeError(f"could not restore: {', '.join(failed)}")

    def _restore_backlight(self, original: int, recovering: bool) -> None:
        if recovering:
            self._put_backlight(original)
            return
        if self._backlight_set is None:
            return
        if self._backlight_moved():
            log.info("Backlight was changed by hand; leaving it.")
        else:
            self._put_backlight(original)
        self._backlight_set = None

    # ── changes ──────────────────────────────────────────────────────────────

    def set_wallpaper(self, image: Path) -> None:
        self._set(BACKGROUND, "picture-uri", _quote(image.resolve().as_uri()))
        self._set(BACKGROUND, "picture-options", "'zoom'")

    def set_dark_mode(self, dark: bool) -> None:
        self._dark = dark
        self._set(PORTAL, "color-scheme", "'prefer-dark'" if dark else "'prefer-light'")
        self._apply_theme()

    def set_accent(self, accent: Optional[str]) -> None:
        self._accent = accent
        self._apply_theme()

    def set_tint_colour(self, colour: Optional[str]) -> None:
        self._tint_colour = colour
        self._apply_theme()

    def set_panel_tint(self, enabled: bool) -> None:
        self._tint_panel = enabled
        self._apply_theme()

    def set_browser_tint(self, enabled: bool) -> None:
        self._tint_browser = enabled
        self._apply_theme()

    def set_window_tint(self, enabled: bool) -> None:
        self._tint_windows = enabled
        self._apply_theme()

    def set_code_tint(self, enabled: bool) -> None:
        self._tint_code = enabled
        self._apply_theme()

    def set_theme_family(self, family: Optional[str]) -> None:
        wanted = family or self._original_family
        if wanted == (self._family or self._original_family):
            return
        self._family = wanted
        self._apply_theme()

    @contextmanager
    def batch(self):
        self._held, self._theme_due = True, False
        try:
            yield
        finally:
            self._held = False
            if self._theme_due:
                self._theme_due = False
                self._apply_theme()

    def _apply_theme(self) -> None:
        if self._dark is None:
            return
        if self._held:
            self._theme_due = True
            return
        accent = self._accent or self._original_accent
        family = self._family or self._original_family or "Mint-Y"
        name = family + ("-Dark" if self._dark else "") + (f"-{accent}" if accent else "")
        if not self._theme_check(name):
            log.warning("Theme %s is not installed; leaving the theme alone.", name)
            return
        look = (name, self._tint_colour, self._tint_panel, self._tint_browser,
                self._tint_windows, self._tint_code)
        if look == self._theme_name and f"{INTERFACE} gtk-theme" in self._written:
            return
        self._theme_name = look
        apps = (self._app_theme(name, self._tint_colour) if self._tint_windows else None) or name
        self._set(INTERFACE, "gtk-theme", _quote(apps))
        if self._shell_check(name):
            shell = (self._panel_theme(name, self._tint_colour) if self._tint_panel else None) or name
            self._set(CINNAMON_THEME, "name", _quote(shell))
        else:
            log.info("Theme %s has no Cinnamon part; keeping the panel theme.", name)
        self._apply_brave(name)
        self._apply_code(name)

    def _apply_brave(self, theme: str) -> None:
        if BRAVE not in self._orig or not self._brave:
            return
        colour = (self._tint_colour or self._accent_colour(theme)) if self._tint_browser else None
        try:
            if colour:
                self._brave_written = True
                self._brave.set_colour(colour)
            elif self._brave_written:
                self._brave.write(self._orig[BRAVE])
                self._brave_written = False
        except OSError as e:
            log.warning("Cannot colour Brave: %s", e)

    def _apply_code(self, theme: str) -> None:
        if CODE not in self._orig or not self._code:
            return
        colour = (self._tint_colour or self._accent_colour(theme)) if self._tint_code else None
        try:
            if colour:
                self._code_written = True
                self._code.set_colour(colour, self._orig[CODE])
            elif self._code_written:
                self._code.restore(self._orig[CODE])
                self._code_written = False
        except (OSError, ValueError) as e:
            log.warning("Cannot colour VS Code: %s", e)

    def set_icon_theme(self, name: Optional[str]) -> None:
        self._set_or_yours(INTERFACE, "icon-theme", _quote(name) if name else None)

    def set_cursor_theme(self, name: Optional[str]) -> None:
        self._set_or_yours(INTERFACE, "cursor-theme", _quote(name) if name else None)

    def set_text_scale(self, factor: Optional[float]) -> None:
        self._set_or_yours(INTERFACE, "text-scaling-factor", None if factor is None else f"{float(factor):.2f}")

    def set_animations(self, enabled: Optional[bool]) -> None:
        v = None if enabled is None else ("true" if enabled else "false")
        self._set_or_yours(CINNAMON, "desktop-effects", v)
        self._set_or_yours(INTERFACE, "enable-animations", v)

    def set_event_sounds(self, enabled: Optional[bool]) -> None:
        self._set_or_yours(SOUND, "event-sounds", None if enabled is None else ("true" if enabled else "false"))

    def set_brightness(self, factor: Optional[float]) -> None:
        if BACKLIGHT not in self._orig:
            if factor is not None:
                log.info("No backlight found; screen dimming is off.")
            return
        base = int(self._orig[BACKLIGHT])
        if factor is None or factor >= 1.0:
            if self._backlight_set is not None:
                self._restore_backlight(base, recovering=False)
            return
        current = self._get_backlight()
        if self._backlight_moved():
            # the user moved it since: dim from their new level
            base = current
            self._orig[BACKLIGHT] = str(base)
        target = max(MIN_BACKLIGHT, round(base * float(factor)))
        self._backlight_set = self._put_backlight(target) if target != current else current

    def set_workspace_count(self, count: Optional[int]) -> None:
        self._set_or_yours(WM_PREFS, "num-workspaces", None if count is None else str(int(count)))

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
