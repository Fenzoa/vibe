"""Panel icon (XApp.StatusIcon, shown by Cinnamon's xapp-status applet).

The icon is the logo's ferret in the mood's colour (grey and asleep while paused),
and the label reads "Focus 01:23". Left click shows or hides the window.
Right click opens a menu: moods, pause, mute, Open Vibe, Quit.

Every GTK call runs on the GTK main loop pywebview already runs; `start`
is the only entry point and must itself be called there (GLib.idle_add).
"""
from __future__ import annotations

import logging
import re
import time
from pathlib import Path
from typing import Any, Optional

from .. import config

log = logging.getLogger("vibe.tray")

REFRESH_S = 5
FLASH_S = 6
PAUSED_LOOK = {"c": "#8a8a8a", "ink": "#d0d0d0"}


# ── icons ─────────────────────────────────────────────────────────────────────

def icons_dir() -> Path:
    return config.CACHE_DIR / "icons"


def logo_symbols(html: Optional[str] = None) -> dict[str, str]:
    """shape -> inner SVG of its <symbol> in index.html (one source for both)."""
    html = html if html is not None else (config.UI_DIR / "index.html").read_text(encoding="utf-8")
    out = {}
    for m in re.finditer(r'<symbol id="f-(\w+)" viewBox="0 0 130 130">(.*?)</symbol>', html, re.S):
        body = m.group(2)
        body = re.sub(r"<animate\w*\b[^>]*/>", "", body)        # no motion in a panel icon
        body = re.sub(r"<text\b.*?</text>", "", body, flags=re.S)  # needs the web font
        out[m.group(1)] = body
    return out


def render_icon(shape: str, colour: str, ink: str, symbols: dict[str, str]) -> str:
    body = symbols.get(shape) or symbols.get("focus", "")
    body = (body.replace("var(--mf)", colour).replace("var(--me)", ink).replace("var(--mg)", "#fff"))
    return ('<svg xmlns="http://www.w3.org/2000/svg" width="130" height="130" viewBox="0 0 130 130">'
            f"{body}</svg>\n")


def icon_file(mood: Any, paused: bool, symbols: dict[str, str], folder: Optional[Path] = None) -> Path:
    folder = folder or icons_dir()
    folder.mkdir(parents=True, exist_ok=True)
    pal = mood.palette()
    look = PAUSED_LOOK if paused else {"c": pal["c"], "ink": pal["ink"]}
    shape = "sleep" if paused else mood.shape
    name = f"ferret-{shape}-{look['c'].lstrip('#')}{'-paused' if paused else ''}.svg"
    path = folder / name
    if not path.exists():
        path.write_text(render_icon(shape, look["c"], look["ink"], symbols), encoding="utf-8")
    return path


def label_for(state: Any, now: Optional[float] = None) -> str:
    secs = state.elapsed_s(now)
    h, m = divmod(secs // 60, 60)
    status = " away" if state.paused and getattr(state, "pause_reason", "") == "away" else " paused" if state.paused else ""
    phase = getattr(state, "pomo_phase", "off")
    if phase != "off":
        # the Pomodoro countdown replaces the session time
        left = int(getattr(state, "pomo_left_s", 0))
        what = "work" if phase == "work" else "break"
        return f"{state.current_vibe}{status} {what} {left // 60:02d}:{left % 60:02d}"
    return f"{state.current_vibe}{status} {h:02d}:{m:02d}"


# ── the icon ──────────────────────────────────────────────────────────────────

class Tray:
    def __init__(self, state: Any, api: Any) -> None:
        self.state = state
        self.api = api
        self.icon: Any = None
        self.menu: Any = None
        self._menu_key: Any = None
        self._mood_items: dict[str, Any] = {}
        self._pause_item: Any = None
        self._mute_item: Any = None
        self._syncing = False
        self._symbols: dict[str, str] = {}
        self._flash: Optional[tuple[str, float]] = None
        self._last: Any = None

    # called on the GTK main loop
    def start(self) -> bool:
        try:
            import gi
            gi.require_version("XApp", "1.0")
            gi.require_version("Gtk", "3.0")
            from gi.repository import GLib, XApp  # noqa: F401
        except (ImportError, ValueError) as e:
            log.warning("Panel icon off (%s).", e)
            return False
        self._symbols = logo_symbols()
        self.icon = XApp.StatusIcon()
        self.icon.set_name("vibe")
        self.icon.connect("activate", self._on_activate)
        self.refresh()
        GLib.timeout_add_seconds(1, self._tick)
        log.info("Panel icon on.")
        return False  # as an idle callback: run once

    def stop(self) -> None:
        if self.icon is not None:
            try:
                self.icon.set_visible(False)
            except Exception:
                pass
            self.icon = None

    def flash(self, text: str) -> bool:
        """Show a short notice as the label (used while notifications are hidden).
        Returns False if the icon isn't showing."""
        if self.icon is None:
            return False
        self._flash = (text, time.monotonic() + FLASH_S)
        self._last = None
        return True

    def _tick(self) -> bool:
        if self.icon is None or not self.state.running:
            return False
        self.refresh()
        return True

    def refresh(self) -> None:
        if self.icon is None:
            return
        st = self.state
        mood = st.current_mood()
        flash = self._flash if self._flash and time.monotonic() < self._flash[1] else None
        if not flash:
            self._flash = None
        # the label shows minutes, so a check every second costs nothing
        label = flash[0] if flash else label_for(st)
        key = (mood.name, mood.shape, mood.colour, st.paused, st.muted, label, tuple(st.moods.names()))
        if key == self._last:
            return
        self._last = key
        try:
            self.icon.set_icon_name(str(icon_file(mood, st.paused, self._symbols)))
        except OSError as e:
            log.warning("Panel icon image: %s", e)
        self.icon.set_label(label)
        self.icon.set_tooltip_text(f"Vibe: {mood.name}" + (" (paused)" if st.paused else ""))
        self._sync_menu()

    # ── menu ─────────────────────────────────────────────────────────────────

    def _sync_menu(self) -> None:
        from gi.repository import Gtk

        names = tuple(self.state.moods.names())
        if self.menu is None or self._menu_key != names:
            self._build_menu(names)
        self._syncing = True
        try:
            for name, item in self._mood_items.items():
                item.set_active(name == self.state.current_vibe)
            self._pause_item.set_label("Resume" if self.state.paused else "Pause")
            self._mute_item.set_active(bool(self.state.muted))
        finally:
            self._syncing = False
        _ = Gtk  # imported for the side effect of gi version selection

    def _build_menu(self, names: tuple[str, ...]) -> None:
        from gi.repository import Gtk

        menu = Gtk.Menu()
        group: Any = None
        self._mood_items = {}
        for name in names:
            item = Gtk.RadioMenuItem.new_with_label_from_widget(group, name)
            group = item
            item.connect("toggled", self._on_mood, name)
            menu.append(item)
            self._mood_items[name] = item
        menu.append(Gtk.SeparatorMenuItem())
        self._pause_item = Gtk.MenuItem.new_with_label("Pause")
        self._pause_item.connect("activate", lambda _i: self._act(self.api.toggle_pause, source="panel"))
        menu.append(self._pause_item)
        self._mute_item = Gtk.CheckMenuItem.new_with_label("Mute")
        self._mute_item.connect("toggled", self._on_mute)
        menu.append(self._mute_item)
        menu.append(Gtk.SeparatorMenuItem())
        show = Gtk.MenuItem.new_with_label("Open Vibe")
        show.connect("activate", lambda _i: self.api._show_window())
        menu.append(show)
        quit_ = Gtk.MenuItem.new_with_label("Quit Vibe")
        quit_.connect("activate", lambda _i: self._act(self.api.quit_app))
        menu.append(quit_)
        menu.show_all()
        self.menu = menu
        self._menu_key = names
        self.icon.set_secondary_menu(menu)

    def _act(self, fn: Any, **kw: Any) -> None:
        try:
            fn(**kw)
        except Exception:
            log.exception("Panel menu action failed.")
        self._last = None
        self.refresh()

    def _on_mood(self, item: Any, name: str) -> None:
        if self._syncing or not item.get_active():
            return
        self._act(self.api.set_vibe, vibe=name, source="panel")

    def _on_mute(self, item: Any) -> None:
        if not self._syncing:
            self._act(self.api.set_mute, muted=item.get_active())

    def _on_activate(self, _icon: Any, button: int, _time: int) -> None:
        if button == 1:
            self.api._toggle_window()
