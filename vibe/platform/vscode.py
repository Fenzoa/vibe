"""VS Code in the mood's colour, through its own settings file.

VS Code follows changes to settings.json at once. Vibe only ever changes the
"workbench.colorCustomizations" entry, and inside it only the names in
colours(); the rest of the file, comments included, stays as it is.
"""
from __future__ import annotations

import json
import logging
import os
import re
from pathlib import Path
from typing import Any, Optional

from .tint import _rgb, darkened, text_on
from .tint_gtk import mix

log = logging.getLogger("vibe.platform.vscode")

SETTINGS = Path.home() / ".config/Code/User/settings.json"
KEY = "workbench.colorCustomizations"
# strings first, so a "//" inside one is not taken for a comment
TOKEN = re.compile(r'"(?:\\.|[^"\\])*"|//[^\n]*|/\*.*?\*/|[{}\[\],:]|[^\s{}\[\],:"/]+|\s+', re.S)


def colours(c: str) -> dict[str, str]:
    fg = text_on(c)
    dim = fg + "b3"
    back = mix(c, "#222226", 0.4)
    back_fg = text_on(back) + "b3"
    over = "#000000" if fg == "#ffffff" else "#ffffff"
    strong = darkened(c)               # carries white text
    return {
        "titleBar.activeBackground": c, "titleBar.activeForeground": fg,
        "titleBar.inactiveBackground": back, "titleBar.inactiveForeground": back_fg,
        "commandCenter.foreground": fg, "commandCenter.activeForeground": fg,
        "commandCenter.background": over + "29", "commandCenter.activeBackground": over + "42",
        "commandCenter.border": fg + "40", "commandCenter.inactiveForeground": back_fg,
        "activityBar.background": c, "activityBar.foreground": fg, "activityBar.inactiveForeground": dim,
        "activityBar.activeBorder": fg, "activityBar.activeBackground": over + "38",
        "activityBarBadge.background": fg, "activityBarBadge.foreground": text_on(fg),
        "statusBar.background": c, "statusBar.foreground": fg,
        "statusBar.noFolderBackground": c, "statusBar.noFolderForeground": fg,
        "statusBarItem.remoteBackground": over + "38", "statusBarItem.remoteForeground": fg,
        "statusBarItem.hoverBackground": over + "38", "statusBarItem.hoverForeground": fg,
        "focusBorder": c, "progressBar.background": c,
        "tab.activeBorderTop": c, "panelTitle.activeBorder": c,
        "button.background": strong, "button.foreground": "#ffffff",
        "badge.background": strong, "badge.foreground": "#ffffff",
    }


OURS = frozenset(colours("#5f8bff"))


# ── settings.json is JSON with comments and trailing commas ───────────────────

def _tokens(text: str) -> list[tuple[int, int, str]]:
    """(start, end, token) without comments and spaces."""
    out, pos = [], 0
    while pos < len(text):
        m = TOKEN.match(text, pos)
        if not m:
            raise ValueError(f"unexpected {text[pos]!r} at {pos}")
        t = m.group()
        if t.strip() and not t.startswith(("//", "/*")):
            out.append((m.start(), m.end(), t))
        pos = m.end()
    return out


def parse(text: str) -> Any:
    toks = [t for _, _, t in _tokens(text)]
    kept = [t for i, t in enumerate(toks) if not (t == "," and i + 1 < len(toks) and toks[i + 1] in "}]")]
    return json.loads(" ".join(kept))


def _entries(text: str) -> tuple[list[tuple[int, int, int, str]], int]:
    """Top-level entries as (start, value start, end, name), and the position
    just after the last token inside the braces."""
    toks = _tokens(text)
    if not isinstance(parse(text), dict):
        raise ValueError("not an object")
    entries, i, last = [], 1, toks[0][1]
    while toks[i][2] != "}":
        if toks[i][2] == ",":
            last, i = toks[i][1], i + 1
            continue
        start, name = toks[i][0], json.loads(toks[i][2])
        first = i = i + 2
        depth = 0
        while True:
            t = toks[i][2]
            depth += (t in ("{", "[")) - (t in ("}", "]"))
            i += 1
            if depth == 0:
                break
        last = toks[i - 1][1]
        entries.append((start, toks[first][0], last, name))
    return entries, last


def get_entry(text: str) -> Optional[str]:
    """The colour entry exactly as written, or None. The last one counts."""
    found = [text[v:end] for _, v, end, name in _entries(text)[0] if name == KEY]
    return found[-1] if found else None


def put_entry(text: str, value: Optional[str]) -> str:
    """The file with that entry replaced, added, or (None) taken out."""
    entries, last = _entries(text)
    mine = [i for i, e in enumerate(entries) if e[3] == KEY]
    if mine:
        start, v, end, _ = entries[mine[-1]]
        if value is not None:
            return text[:v] + value + text[end:]
        i, toks = mine[-1], _tokens(text)
        after = next(t for t in toks if t[0] >= end)
        if after[2] == ",":            # with the comma after it
            return text[:start].rstrip() + text[after[1]:]
        if i > 0:                      # it was last: with the comma before it
            comma = next(s for s, _, t in toks if t == "," and s >= entries[i - 1][2])
            return text[:comma] + text[comma + 1:start].rstrip() + text[end:]
        return text[:start].rstrip() + text[end:]
    if value is None:
        return text
    trailing = text[last - 1] == ","   # keep the user's trailing comma
    comma = "," if entries and not trailing else ""
    tail = text[last:]
    comment = re.match(r"([ \t]*//[^\n]*)(.*)", tail, re.S)
    if comment:
        # keep a trailing comment on the line it belonged to
        return text[:last] + f'{comma}{comment.group(1)}\n    "{KEY}": {value}{"," if trailing else ""}' + comment.group(2)
    return text[:last] + f'{comma}\n    "{KEY}": {value}{"," if trailing else ""}' + (tail if "\n" in tail.split("}")[0] else "\n" + tail.lstrip(" \t"))


class CodeTint:
    """`raw` values are the user's own entry as text; "" means there was none."""

    def __init__(self, path: Path = SETTINGS) -> None:
        self.path = path

    def ready(self) -> bool:
        try:
            target = self.path.resolve()
        except OSError:
            return False
        if not target.parent.is_dir() or not os.access(target.parent, os.W_OK):
            return False
        return not target.exists() or os.access(target, os.W_OK)

    def _text(self) -> str:
        try:
            text = self.path.read_text(encoding="utf-8-sig")
        except FileNotFoundError:
            text = ""
        return text if text.strip() else "{\n}\n"

    def read(self) -> str:
        return get_entry(self._text()) or ""

    def set_colour(self, colour: str, mine: str = "") -> None:
        """Vibe's colours on top of the user's own entry `mine`."""
        # other colours the user changed meanwhile are kept
        now = self._object(self.read())
        base = {**self._object(mine), **{k: v for k, v in now.items() if k not in OURS}}
        value = json.dumps({**base, **colours(colour)}, indent=4, ensure_ascii=False).replace("\n", "\n    ")
        self._save(value)
        log.info("VS Code colour = %s", colour)

    def restore(self, mine: str) -> None:
        now, orig = self._object(self.read()), self._object(mine)
        others = {k: v for k, v in now.items() if k not in OURS}
        if others == {k: v for k, v in orig.items() if k not in OURS}:
            self._save(mine or None)   # exactly as it was, comments too
        else:
            back = {**others, **{k: v for k, v in orig.items() if k in OURS}}
            self._save(json.dumps(back, indent=4, ensure_ascii=False).replace("\n", "\n    ") if back else None)
        log.info("VS Code colours back to yours")

    @staticmethod
    def _object(raw: str) -> dict[str, Any]:
        value = parse(raw) if raw else {}
        return value if isinstance(value, dict) else {}

    def _save(self, value: Optional[str]) -> None:
        old = self._text()
        new = put_entry(old, value)
        if new == old:
            return
        parse(new)                     # never leave a file VS Code can't read
        target = self.path.resolve()   # settings.json may be a link into dotfiles
        tmp = target.with_name(target.name + ".vibe-tmp")
        tmp.write_text(new, encoding="utf-8")
        if target.exists():
            tmp.chmod(target.stat().st_mode & 0o777)
        os.replace(tmp, target)
