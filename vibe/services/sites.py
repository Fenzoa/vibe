"""Websites on the watch list, recognised by the browser's window title.

A browser shows the title of the tab in front ("Some video - YouTube - Brave"),
so a site is caught while you look at it, not while it sits in a background
tab. Only browser windows are checked: a file called reddit.py in an editor is
not Reddit. Titles are never logged or stored, only the watch-list entry.
"""
from __future__ import annotations

import re
from typing import Iterable, Optional

from ..platform.windows import Win

SITE_MAX = 40
BROWSERS = ("brave", "firefox", "chrome", "chromium", "vivaldi", "opera", "msedge", "microsoft-edge",
            "librewolf", "waterfox", "floorp", "zen", "epiphany", "falkon", "qutebrowser",
            "tor browser", "webapp")
# Parts of a host name that don't say which site it is ("bbc.co.uk" is bbc).
_SECOND_LEVEL = {"co", "com", "org", "net", "ac", "gov", "edu"}
_HOST = re.compile(r"^(?:[a-z][a-z0-9+.-]*://)?((?:[a-z0-9-]+\.)+[a-z]{2,})(?:[:/?#].*)?$", re.I)
# Sites whose titles don't (or don't only) carry their name.
_HINTS = {
    "reddit": (r"\breddit\b", r"(?:^|[\s:(])r/\w+"),
    "x": (r"/ X(?: [-—–] |$)",),
    "twitter": (r"\btwitter\b", r"/ X(?: [-—–] |$)"),
    "ycombinator": (r"\bhacker news\b",),
}
_CASED = {r"/ X(?: [-—–] |$)"}


def clean_site(text: str) -> str:
    """What the user typed as a watch-list entry: "https://www.youtube.com/feed"
    becomes "youtube"; a plain name or phrase stays as it is."""
    s = " ".join(str(text or "").split())
    m = _HOST.match(s)
    if m:
        parts = m.group(1).lower().split(".")
        parts.pop()
        if len(parts) > 1 and parts[-1] in _SECOND_LEVEL:
            parts.pop()
        s = parts[-1]
    return s[:SITE_MAX].strip()


def _title_has(title: str, site: str) -> bool:
    hints = _HINTS.get(site.casefold())
    if hints is None:
        return re.search(rf"(?<!\w){re.escape(site)}(?!\w)", title, re.I) is not None
    return any(re.search(h, title, 0 if h in _CASED else re.I) for h in hints)


def match_title(title: str, sites: Iterable[str]) -> Optional[str]:
    """The watch-list entry this window title belongs to, if any."""
    return next((s for s in sites if s and _title_has(title, s)), None)


def is_browser(win: Win) -> bool:
    return any(re.search(rf"(?<![a-z]){re.escape(b)}(?![a-z])", n)
               for n in (win.app, win.instance) for b in BROWSERS)


def find_sites(wins: Iterable[Win], sites: Iterable[str]) -> list[tuple[str, int]]:
    """(watch-list entry, window id) for every browser window showing a watched
    site. Minimised windows aren't in front of anyone, so they don't count."""
    names = list(sites)
    out: list[tuple[str, int]] = []
    for w in wins:
        if w.minimised or not is_browser(w):
            continue
        site = match_title(w.title, names)
        if site:
            out.append((site, w.xid))
    return out
