"""Colour beyond the stock accent: a tinted Cinnamon panel and Brave's frame.

Panel: Mint's themes only use the accent for small highlights, so Vibe writes
its own copy of the Cinnamon part ("Vibe-<theme>-<colour>") with a coloured panel into
the user's themes folder. The gtk theme is untouched.

Brave: the BrowserThemeColor policy. Policies live in /etc, so
`./install.sh --brave` creates one small file there that the user owns; Vibe
only ever writes that file, and does nothing when it isn't there.
"""
from __future__ import annotations

import json
import logging
import os
import re
import subprocess
import threading
from pathlib import Path
from typing import Callable, Optional

log = logging.getLogger("vibe.platform.tint")

SYSTEM_THEMES = Path("/usr/share/themes")
PREFIX = "Vibe-"
BRAVE_POLICY = Path("/etc/brave/policies/managed/vibe-theme.json")
SELECTED = re.compile(r"@define-color\s+theme_selected_bg_color\s+(#[0-9a-fA-F]{6})\b")


def user_themes() -> Path:
    # where Cinnamon looks first, so not one of Vibe's own (VIBE_HOME) folders
    return Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share") / "themes"


def accent_colour(theme: str, themes: Path = SYSTEM_THEMES) -> Optional[str]:
    """The accent a Mint theme really uses, e.g. #0c75de for Mint-Y-Dark-Blue."""
    try:
        m = SELECTED.search((themes / theme / "gtk-3.0" / "gtk.css").read_text(encoding="utf-8"))
    except OSError:
        return None
    return m.group(1).lower() if m else None


# ── panel ─────────────────────────────────────────────────────────────────────

def _rgb(colour: str) -> tuple[int, int, int]:
    return int(colour[1:3], 16), int(colour[3:5], 16), int(colour[5:7], 16)


def contrast_with_white(colour: str) -> float:
    lin = [c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4
           for c in (v / 255 for v in _rgb(colour))]
    return 1.05 / (0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2] + 0.05)


INK = "#14141c"


def text_on(colour: str) -> str:
    """White where it reads well (4.5:1), else near-black, like Vibe's own cards."""
    return "#ffffff" if contrast_with_white(colour) >= 4.5 else INK


def darkened(colour: str) -> str:
    """The colour, darkened only as far as white text on it needs (4.5:1)."""
    r, g, b = _rgb(colour)
    for step in range(100, 0, -2):
        c = "#" + "".join(f"{round(v * step / 100):02x}" for v in (r, g, b))
        if contrast_with_white(c) >= 4.5:
            return c
    return "#000000"


def recolour(css: str, accent: str, colour: str) -> str:
    """The theme's own highlights (menus, sliders, selected days) in `colour`.
    They carry white text, so they get the darkened shade."""
    new = darkened(colour)
    css = re.sub(re.escape(accent), new, css, flags=re.I)
    old_rgb, new_rgb = _rgb(accent), _rgb(new)
    return re.sub(r"rgba\(\s*%d,\s*%d,\s*%d," % old_rgb, "rgba(%d, %d, %d," % new_rgb, css)


def panel_css(c: str) -> str:
    """Rules added after the theme's own: the panel in exactly this colour.
    What the theme draws there in the accent takes the text colour instead,
    or it would vanish into the panel."""
    fg = text_on(c)
    rgb = "%d, %d, %d" % _rgb(fg)
    # towards the opposite of the text, so labels get clearer, not fainter
    over = "0, 0, 0" if fg == "#ffffff" else "255, 255, 255"
    hover, active = f"rgba({over}, 0.22)", f"rgba({over}, 0.32)"
    boxes = (".window-list-item-box", ".grouped-window-list-item-box")

    def each(*states: str) -> str:
        return ", ".join(b + s for b in boxes for s in states)

    return f"""
/* Vibe: panel in the mood's colour */
#panel {{ color: {fg}; }}
.panel-top, .panel-bottom, .panel-left, .panel-right {{ background-color: {c}; color: {fg}; box-shadow: none; }}
.panel-status-button, .panel-button {{ color: {fg}; }}
.applet-box, .applet-label, .applet-icon {{ color: {fg}; }}
.applet-box:hover, .applet-box:checked {{ color: {fg}; background-color: {hover}; }}
.applet-box:hover .applet-label, .applet-box:checked .applet-label, .applet-box:hover > .applet-icon, .applet-box:checked > .applet-icon {{ color: {fg}; }}
.applet-separator-line, .applet-separator-line-vertical {{ background: rgba({rgb}, 0.35); }}
.applet-cornerbar {{ background-color: rgba({rgb}, 0.25); border-color: rgba({rgb}, 0.25); }}
.panel-launchers .launcher:hover {{ background-color: {hover}; }}
{each("")} {{ color: {fg}; }}
{each(":hover")} {{ color: {fg}; background-color: {hover}; }}
{each(":active", ":checked", ":focus")} {{ color: {fg}; border-color: {fg}; background-color: {active}; }}
{each(" .progress")} {{ background-color: rgba({rgb}, 0.35); }}
.grouped-window-list-badge {{ background-color: {fg}; }}
.grouped-window-list-number-label {{ color: {c}; }}
.workspace-button {{ color: {fg}; border-color: rgba({rgb}, 0.35); background-color: rgba({over}, 0.10); }}
.workspace-button:outlined, .workspace-button:hover {{ color: {fg}; background-color: {active}; }}
.workspace-graph .workspace {{ border-color: rgba({rgb}, 0.35); background-color: rgba({over}, 0.15); }}
.workspace-graph .workspace:active {{ border-color: {fg}; }}
"""


def build_panel_theme(base: str, colour: Optional[str] = None, themes: Path = SYSTEM_THEMES, out: Optional[Path] = None) -> Optional[str]:
    """Write the copy of `base` in `colour` (default: its own accent); returns
    its name, or None if it can't."""
    src = themes / base / "cinnamon"
    accent = accent_colour(base, themes)
    if accent is None or not (src / "cinnamon.css").is_file():
        return None
    colour = (colour or accent).lower()
    # the colour is in the name: Cinnamon only reloads when the name changes
    name = f"{PREFIX}{base}-{colour[1:]}"
    dst = (out or user_themes()) / name / "cinnamon"
    try:
        css = recolour((src / "cinnamon.css").read_text(encoding="utf-8"), accent, colour) + panel_css(colour)
        dst.mkdir(parents=True, exist_ok=True)
        # the stylesheet names its images by relative path
        for entry in src.iterdir():
            link = dst / entry.name
            if entry.name != "cinnamon.css" and not link.exists():
                link.unlink(missing_ok=True)       # a dangling link from an older Mint
                link.symlink_to(entry)
        target = dst / "cinnamon.css"
        if not target.is_file() or target.read_text(encoding="utf-8") != css:
            tmp = dst / "cinnamon.css.tmp"
            tmp.write_text(css, encoding="utf-8")
            os.replace(tmp, target)
    except OSError as e:
        log.warning("Cannot write the tinted panel theme %s: %s", name, e)
        return None
    return name


# ── Brave ─────────────────────────────────────────────────────────────────────

REFRESH = ["--refresh-platform-policy", "--no-startup-window"]


def running_brave(proc: Path = Path("/proc")) -> Optional[list[str]]:
    """The command that talks to the Brave that is open now, or None."""
    for d in proc.iterdir():
        if not d.name.isdigit():
            continue
        try:
            exe = (d / "cmdline").read_bytes().split(b"\0")[0].decode(errors="replace")
        except OSError:
            continue
        # some Brave processes keep their whole command line in one string
        exe = exe.split(" ")[0]
        if exe == "/app/brave/brave":
            return ["flatpak", "run", "com.brave.Browser"]
        if exe.startswith("/opt/brave.com/") and exe.endswith("/brave"):
            return [exe]
    return None


def _spawn(cmd: list[str]) -> None:
    p = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL, start_new_session=True)
    threading.Thread(target=p.wait, daemon=True).start()


class BraveTint:
    def __init__(self, path: Path = BRAVE_POLICY,
                 find: Callable[[], Optional[list[str]]] = running_brave,
                 spawn: Callable[[list[str]], None] = _spawn) -> None:
        self.path = path
        self._find = find
        self._spawn = spawn

    def ready(self) -> bool:
        return self.path.is_file() and os.access(self.path, os.W_OK)

    def read(self) -> str:
        return self.path.read_text(encoding="utf-8").strip() or "{}"

    def set_colour(self, colour: Optional[str]) -> None:
        self.write(json.dumps({"BrowserThemeColor": colour} if colour else {}))

    def write(self, raw: str) -> None:
        if self.read() == raw:
            return
        # in place: the folder is root's, only the file is ours
        self.path.write_text(raw + "\n", encoding="utf-8")
        log.info("Brave theme = %s", raw)
        # Brave in Flatpak doesn't notice the file change by itself
        cmd = self._find()
        if cmd:
            self._spawn([*cmd, *REFRESH])
