"""App windows in the mood's colour: a tinted copy of the user's Mint theme.

Cinnamon's window manager draws title bars from the GTK theme, and apps with
their own header bar use the same one, so a single generated theme
("Vibe-<theme>-<colour>", next to the tinted panel's) covers both. Buttons,
switches and selections inside apps take the mood's colour too.
"""
from __future__ import annotations

import logging
import os
import re
from pathlib import Path
from typing import Callable, Optional

from .tint import PREFIX, SYSTEM_THEMES, _rgb, accent_colour, recolour, text_on, user_themes

log = logging.getLogger("vibe.platform.tint_gtk")

HEADER = re.compile(r"@define-color\s+(?:wm_bg|mint_header)\s+(#[0-9a-fA-F]{6})\b")


def mix(a: str, b: str, share: float) -> str:
    """`share` of colour a, the rest b."""
    return "#" + "".join(f"{round(x * share + y * (1 - share)):02x}" for x, y in zip(_rgb(a), _rgb(b)))


def _shades(css: str, c: str) -> dict[str, str]:
    """What the window rules need. Windows in the background get a duller
    bar, so the one in front still stands out."""
    m = HEADER.search(css)
    back = mix(c, m.group(1) if m else "#303036", 0.4)
    fg, back_fg = text_on(c), text_on(back)
    over = "0, 0, 0" if fg == "#ffffff" else "255, 255, 255"
    return {"c": c, "fg": fg, "rgb": "%d, %d, %d" % _rgb(fg), "back": back, "back_fg": back_fg,
            "back_rgb": "%d, %d, %d" % _rgb(back_fg),
            "soft": f"rgba({over}, 0.16)", "hover": f"rgba({over}, 0.26)", "active": f"rgba({over}, 0.38)"}


BARS = """
/* Vibe: title bars in the mood's colour */
headerbar, .csd headerbar, headerbar.default-decoration, .csd headerbar.default-decoration, .maximized headerbar.default-decoration, .maximized .csd headerbar.default-decoration, .maximized .default-decoration.titlebar:not(headerbar), .default-decoration.titlebar:not(headerbar) {
  background-color: %(c)s; background-image: none; color: %(fg)s; border-color: rgba(0, 0, 0, 0.25); box-shadow: none; text-shadow: none; }
headerbar:backdrop, .csd headerbar:backdrop, headerbar.default-decoration:backdrop, .csd headerbar.default-decoration:backdrop, .maximized headerbar.default-decoration:backdrop, .maximized .csd headerbar.default-decoration:backdrop, .maximized .default-decoration.titlebar:backdrop:not(headerbar), .default-decoration.titlebar:backdrop:not(headerbar) {
  background-color: %(back)s; background-image: none; color: %(back_fg)s; }
headerbar .title, headerbar .subtitle { color: inherit; text-shadow: none; }
headerbar button, headerbar .linked:not(.vertical):not(.path-bar) > button, headerbar .linked:not(.vertical):not(.path-bar).stack-switcher > button, headerbar .linked:not(.vertical).path-bar > button {
  color: %(fg)s; background-color: transparent; background-image: none; border-color: transparent; box-shadow: none; text-shadow: none; -gtk-icon-shadow: none; }
headerbar .linked:not(.vertical):not(.path-bar) > button, headerbar .linked:not(.vertical):not(.path-bar).stack-switcher > button, headerbar .linked:not(.vertical).path-bar > button {
  background-color: %(soft)s; border-color: rgba(%(rgb)s, 0.22); }
headerbar button:hover, headerbar .linked:not(.vertical):not(.path-bar) > button:hover, headerbar .linked:not(.vertical):not(.path-bar).stack-switcher > button:hover, headerbar .linked:not(.vertical).path-bar > button:hover {
  color: %(fg)s; background-color: %(hover)s; }
headerbar button:active, headerbar button:checked, headerbar .linked:not(.vertical):not(.path-bar) > button:active, headerbar .linked:not(.vertical):not(.path-bar) > button:checked, headerbar .linked:not(.vertical):not(.path-bar).stack-switcher > button:active, headerbar .linked:not(.vertical):not(.path-bar).stack-switcher > button:checked, headerbar .linked:not(.vertical).path-bar > button:active, headerbar .linked:not(.vertical).path-bar > button:checked {
  color: %(fg)s; background-color: %(active)s; border-color: rgba(%(rgb)s, 0.35); }
headerbar button:disabled { color: rgba(%(rgb)s, 0.5); background-color: transparent; }
headerbar button:backdrop, headerbar .linked:not(.vertical):not(.path-bar) > button:backdrop { color: %(back_fg)s; }
headerbar entry, headerbar .linked:not(.vertical) entry { color: @theme_text_color; background-color: @theme_base_color; border-color: rgba(0, 0, 0, 0.35); box-shadow: none; }
headerbar entry:focus, headerbar .linked:not(.vertical) entry:focus { color: @theme_text_color; background-color: @theme_base_color; border-color: %(fg)s; }
"""

# The theme's round accent-coloured close button would vanish into the bar:
# it becomes a disc in the text colour with the bar's colour as its cross.
GTK3 = BARS + """
menubar, .menubar { background-color: %(c)s; background-image: none; color: %(fg)s; box-shadow: none; }
menubar:backdrop, .menubar:backdrop { background-color: %(back)s; color: %(back_fg)s; }
menubar > menuitem, .menubar > menuitem { color: inherit; }
menubar > menuitem:hover, .menubar > menuitem:hover { color: %(fg)s; background-color: %(hover)s; box-shadow: none; }
menubar > menuitem:disabled, .menubar > menuitem:disabled, menubar > menuitem > label:disabled, .menubar > menuitem > label:disabled { color: rgba(%(rgb)s, 0.5); }
""" + "".join(f"""
{bar} button.titlebutton {{ background-size: 18px 18px; background-position: center; background-repeat: no-repeat; }}
{bar} button.titlebutton.minimize, {bar} button.titlebutton.maximize {{ color: %(fg)s; background-color: transparent; background-image: none; }}
{bar} button.titlebutton.minimize:backdrop, {bar} button.titlebutton.maximize:backdrop {{ color: %(back_fg)s; background-image: none; }}
{bar} button.titlebutton.minimize:hover, {bar} button.titlebutton.maximize:hover, {bar} button.titlebutton.minimize:hover:backdrop, {bar} button.titlebutton.maximize:hover:backdrop {{
  color: %(fg)s; background-image: -gtk-gradient(radial, center center, 0, center center, 0.5, to(%(hover)s), to(transparent)); }}
{bar} button.titlebutton.minimize:active, {bar} button.titlebutton.maximize:active, {bar} button.titlebutton.minimize:active:backdrop, {bar} button.titlebutton.maximize:active:backdrop {{
  background-image: -gtk-gradient(radial, center center, 0, center center, 0.5, to(%(active)s), to(transparent)); }}
{bar} button.titlebutton.close {{ color: %(c)s; background-color: transparent; background-image: -gtk-gradient(radial, center center, 0, center center, 0.5, to(%(fg)s), to(transparent)); }}
{bar} button.titlebutton.close:hover, {bar} button.titlebutton.close:active {{ color: %(c)s; background-image: -gtk-gradient(radial, center center, 0, center center, 0.5, to(rgba(%(rgb)s, 0.8)), to(transparent)); }}
{bar} button.titlebutton.close:backdrop {{ color: %(back)s; background-image: -gtk-gradient(radial, center center, 0, center center, 0.5, to(rgba(%(back_rgb)s, 0.6)), to(transparent)); }}
""" for bar in ("headerbar", ".titlebar"))

GTK4 = BARS.replace(" -gtk-icon-shadow: none;", "") + """
headerbar windowcontrols button.minimize, headerbar windowcontrols button.maximize { color: %(fg)s; background-color: transparent; background-image: none; }
headerbar windowcontrols button.minimize:backdrop, headerbar windowcontrols button.maximize:backdrop { color: %(back_fg)s; }
headerbar windowcontrols button.minimize:hover, headerbar windowcontrols button.maximize:hover { background-image: radial-gradient(circle at 50%%, %(hover)s, %(hover)s 65%%, transparent 65%%); }
headerbar windowcontrols button.close, headerbar windowcontrols button.close:hover, headerbar windowcontrols button.close:active { color: %(c)s; background-color: transparent; background-image: radial-gradient(circle at 50%%, %(fg)s, %(fg)s 65%%, transparent 65%%); }
headerbar windowcontrols button.close:backdrop { color: %(back)s; background-image: radial-gradient(circle at 50%%, rgba(%(back_rgb)s, 0.6), rgba(%(back_rgb)s, 0.6) 65%%, transparent 65%%); }
"""

# Mint's libadwaita reads these files from the theme; its rules use the names.
ADWAITA = """
/* Vibe: header bars in the mood's colour */
@define-color headerbar_bg_color %(c)s;
@define-color headerbar_fg_color %(fg)s;
@define-color headerbar_backdrop_color %(back)s;
"""


def _write(path: Path, text: str) -> None:
    if path.is_file() and not path.is_symlink() and path.read_text(encoding="utf-8") == text:
        return
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)


def _copy_part(src: Path, dst: Path, change: dict[str, Callable[[str], str]]) -> None:
    """One folder of the theme: links to the original, except the changed files."""
    dst.mkdir(parents=True, exist_ok=True)
    for entry in src.iterdir():
        target = dst / entry.name
        if entry.name in change:
            _write(target, change[entry.name](entry.read_text(encoding="utf-8")))
        elif not target.exists():
            target.unlink(missing_ok=True)         # a dangling link from an older Mint
            target.symlink_to(entry)


def build_gtk_theme(base: str, colour: Optional[str] = None, themes: Path = SYSTEM_THEMES,
                    out: Optional[Path] = None) -> Optional[str]:
    """Write the copy of `base` in `colour` (default: its own accent); returns
    its name, or None if it can't."""
    accent = accent_colour(base, themes)
    if accent is None:
        return None
    colour = (colour or accent).lower()
    # the colour is in the name: apps only reload when the name changes
    name = f"{PREFIX}{base}-{colour[1:]}"
    dst = (out or user_themes()) / name

    def tinted(rules: str) -> Callable[[str], str]:
        return lambda css: recolour(css, accent, colour) + rules % _shades(css, colour)

    try:
        for part in sorted((themes / base).iterdir()):
            if part.name in ("gtk-3.0", "gtk-4.0"):
                css = tinted(GTK3 if part.name == "gtk-3.0" else GTK4)
                _copy_part(part, dst / part.name, {"gtk.css": css, "gtk-dark.css": css})
            elif part.name == "gtk-2.0":
                plain = lambda text: recolour(text, accent, colour)   # noqa: E731
                _copy_part(part, dst / part.name, {"gtkrc": plain})
            elif part.name.startswith("libadwaita"):
                css = tinted(ADWAITA)
                _copy_part(part, dst / part.name, {"defaults-dark.css": css, "defaults-light.css": css})
        _write(dst / "index.theme", "[Desktop Entry]\nType=X-GNOME-Metatheme\nName=%s\nComment=Made by Vibe\n\n"
               "[X-GNOME-Metatheme]\nGtkTheme=%s\n" % (name, name))
    except (OSError, UnicodeDecodeError) as e:
        log.warning("Cannot write the tinted app theme %s: %s", name, e)
        return None
    return name
