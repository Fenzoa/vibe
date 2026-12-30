"""Moods as data: the five built-ins plus any the user makes.

A mood carries everything Vibe changes for it (look, sound, Guardian lists).
Fields left as None mean "don't touch this setting" for that mood; later
stages use them (icon theme, brightness, tidy, silence, per-mood watch lists).

The registry is shared between threads: readers call get()/current()/all(),
which return copies; writers go through add/update/remove/reset.
"""
from __future__ import annotations

import colorsys
import copy
import re
import threading
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path
from typing import Any, Optional

from . import config

SHAPES = ("focus", "chill", "happy", "stress", "sleep")
WAVES = ("alpha", "beta", "theta", "delta")
# Mint-Y/Mint-L accents; None keeps the user's own accent. Brown is Mint-L only.
ACCENTS = ("Aqua", "Blue", "Brown", "Grey", "Orange", "Pink", "Purple", "Red", "Sand", "Teal")
THEME_FAMILIES = ("Mint-Y", "Mint-L")
TIDY = ("off", "minimise", "workspace")
MAX_MOODS = 8
NAME_MAX = 16
HEX = re.compile(r"^#[0-9a-fA-F]{6}$")

WALLPAPER_DIR = config.ASSET_DIR / "wallpapers"


class MoodError(ValueError):
    """A change the registry refuses; the message is shown to the user."""


@dataclass
class Mood:
    name: str
    colour: str
    shape: str = "focus"
    kana: str = ""
    note: str = ""
    wave: str = "alpha"
    # bundled file name (assets/wallpapers) or an absolute path; "" leaves it alone
    wallpaper: str = ""
    theme_family: Optional[str] = None    # Mint-Y / Mint-L; None keeps yours
    accent: Optional[str] = None
    dark: bool = True
    warmth: int = 6500                 # 6500 = no tint
    icon_theme: Optional[str] = None
    cursor_theme: Optional[str] = None
    text_scale: Optional[float] = None
    animations: Optional[bool] = None
    event_sounds: Optional[bool] = None
    brightness: Optional[float] = None
    tidy: str = "off"
    silence: bool = False
    watch_apps: Optional[list[str]] = None   # None = the shared watch list, apps and sites
    watch_sites: list[str] = field(default_factory=list)   # only used with watch_apps
    # hand-tuned palette for the built-ins; derived from colour when None
    pale: Optional[str] = None
    ink: Optional[str] = None
    sub: Optional[str] = None
    # which built-in this mood started from, so it can be reset
    preset: Optional[str] = None

    @property
    def slug(self) -> str:
        return slugify(self.name)

    def palette(self) -> dict[str, str]:
        derived = derive_palette(self.colour)
        return {
            "c": self.colour.lower(),
            "p": self.pale or derived["p"],
            "ink": self.ink or derived["ink"],
            "sub": self.sub or derived["sub"],
        }

    def wallpaper_path(self) -> Optional[Path]:
        if not self.wallpaper:
            return None
        p = Path(self.wallpaper)
        return p if p.is_absolute() else WALLPAPER_DIR / p.name

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def slugify(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-") or "mood"


# ── palette ───────────────────────────────────────────────────────────────────

def _hex(r: float, g: float, b: float) -> str:
    return "#" + "".join(f"{round(max(0.0, min(1.0, v)) * 255):02x}" for v in (r, g, b))


def derive_palette(colour: str) -> dict[str, str]:
    """Pale card, dark ink and mid "sub" tones in the colour's hue,
    matching how the built-in palettes were tuned by hand."""
    r, g, b = (int(colour[i:i + 2], 16) / 255 for i in (1, 3, 5))
    h, _l, s = colorsys.rgb_to_hls(r, g, b)
    s = max(s, 0.35) if s > 0.05 else s      # keep greys grey
    return {
        "c": colour.lower(),
        "p": _hex(*colorsys.hls_to_rgb(h, 0.92, min(1.0, s))),
        "ink": _hex(*colorsys.hls_to_rgb(h, 0.13, min(0.6, s))),
        "sub": _hex(*colorsys.hls_to_rgb(h, 0.36, min(0.45, s))),
    }


# ── built-ins ─────────────────────────────────────────────────────────────────

# The accent of each built-in is the Mint one nearest its colour. These are the
# ones they had before; config.load() swaps them once in saved moods.
OLD_ACCENTS = {"Focus": "Purple", "Chill": "Blue", "Happy": "Sand", "Stress": "Red", "Sleep": "Teal"}


def match_accents(saved: Any) -> None:
    for d in saved if isinstance(saved, list) else []:
        if isinstance(d, dict):
            preset = d.get("preset")
            if isinstance(preset, str) and preset in OLD_ACCENTS and d.get("accent") == OLD_ACCENTS[preset]:
                d["accent"] = BUILTINS[preset].accent


BUILTINS: dict[str, Mood] = {m.name: m for m in [
    Mood("Focus", "#5f8bff", "focus", "フォーカス", "Born 09:00 sharp. Reads the docs first.",
         "alpha", "rainylibrary.jpg", accent="Blue", dark=True, warmth=4200,
         pale="#d9e3ff", ink="#141a33", sub="#3c4a80", preset="Focus"),
    Mood("Chill", "#33c29a", "chill", "チル", "Melts on warm afternoons. Owns no alarm clock.",
         "theta", "oceanhorizon.jpg", accent="Teal", dark=True, warmth=5000,
         pale="#d3f3e8", ink="#0b3326", sub="#1f6b52", preset="Chill"),
    Mood("Happy", "#ff7eb6", "happy", "ハッピー", "Birthday every Friday. Hums off-key.",
         "beta", "goldenhour.jpg", accent="Pink", dark=False, warmth=5800,
         pale="#ffdcea", ink="#3a0f22", sub="#8a2d58", preset="Happy"),
    Mood("Stress", "#ff6a3d", "stress", "ストレス", "Always boiling. Calms down to theta waves.",
         "theta", "amberember.jpg", accent="Orange", dark=True, warmth=3200,
         pale="#ffdccf", ink="#3a1000", sub="#8a3416", preset="Stress"),
    Mood("Sleep", "#9a7bff", "sleep", "スリープ", "Night shift. Prefers 2700 K and delta.",
         "delta", "movinggalaxy.jpg", accent="Purple", dark=True, warmth=2700,
         pale="#e6defd", ink="#1f1440", sub="#5040a0", preset="Sleep"),
]}

WALLPAPER_NAMES = {
    "rainylibrary.jpg": "Rainy Library", "oceanhorizon.jpg": "Ocean Horizon",
    "goldenhour.jpg": "Golden Hour", "amberember.jpg": "Amber Ember",
    "movinggalaxy.jpg": "Moving Galaxy",
}


def builtin_list() -> list[Mood]:
    return [copy.deepcopy(m) for m in BUILTINS.values()]


# ── validation ────────────────────────────────────────────────────────────────

_FIELDS = {f.name for f in fields(Mood)}


def is_yellow(colour: str) -> bool:
    """Yellow belongs to the Guardian alone (DESIGN.md); moods may not use it."""
    r, g, b = (int(colour[i:i + 2], 16) / 255 for i in (1, 3, 5))
    h, l, s = colorsys.rgb_to_hls(r, g, b)
    return 42 <= h * 360 <= 68 and s > 0.45 and 0.3 < l < 0.85


def _str_list(v: Any, what: str) -> list[str]:
    if not isinstance(v, list) or not all(isinstance(x, str) for x in v):
        raise MoodError(f"{what} must be a list of names")
    out: list[str] = []
    for x in (x.strip()[:64] for x in v):
        if x and x.lower() not in (o.lower() for o in out):
            out.append(x)
    return out


def from_dict(data: dict[str, Any]) -> Mood:
    """Build a Mood from saved or UI data, checking every field."""
    if not isinstance(data, dict):
        raise MoodError("A mood must be an object")
    d = {k: v for k, v in data.items() if k in _FIELDS}
    name = d.get("name")
    if not isinstance(name, str) or not name.strip():
        raise MoodError("A mood needs a name")
    d["name"] = " ".join(name.split())[:NAME_MAX]
    if not re.search(r"[A-Za-z0-9]", d["name"]):
        raise MoodError("Use at least one letter or digit in the name")
    colour = d.get("colour")
    if not isinstance(colour, str) or not HEX.match(colour):
        raise MoodError("Colour must look like #5f8bff")
    d["colour"] = colour.lower()
    if is_yellow(d["colour"]):
        raise MoodError("Yellow belongs to the Guardian; pick another colour")
    for key in ("pale", "ink", "sub"):
        if d.get(key) is not None and not (isinstance(d[key], str) and HEX.match(d[key])):
            d[key] = None
    choices = {"shape": SHAPES, "wave": WAVES, "theme_family": THEME_FAMILIES, "tidy": TIDY}
    for key, allowed in choices.items():
        if key == "theme_family" and d.get(key) is None:
            continue
        if key in d and d[key] not in allowed:
            raise MoodError(f"Unknown {key.replace('_', ' ')} '{d[key]}'")
    if d.get("accent") is not None and d["accent"] not in ACCENTS:
        raise MoodError(f"Unknown accent '{d['accent']}'")
    for key in ("kana", "note"):
        if key in d:
            d[key] = str(d[key] or "")[:60]
    if "wallpaper" in d:
        wp = str(d["wallpaper"] or "")
        if wp and not Path(wp).is_absolute():
            wp = Path(wp).name          # bundled: a bare file name only
        d["wallpaper"] = wp
    for key in ("dark", "silence"):
        if key in d and not isinstance(d[key], bool):
            raise MoodError(f"{key} must be on or off")
    for key in ("animations", "event_sounds"):
        if d.get(key) is not None and not isinstance(d[key], bool):
            raise MoodError(f"{key.replace('_', ' ')} must be on, off or unchanged")
    if "warmth" in d:
        if isinstance(d["warmth"], bool) or not isinstance(d["warmth"], (int, float)):
            raise MoodError("Warmth must be a number")
        d["warmth"] = max(2700, min(6500, int(d["warmth"])))
    if d.get("brightness") is not None:
        if isinstance(d["brightness"], bool) or not isinstance(d["brightness"], (int, float)):
            raise MoodError("Brightness must be a number")
        d["brightness"] = round(max(0.5, min(1.0, float(d["brightness"]))), 2)
    if d.get("text_scale") is not None:
        if isinstance(d["text_scale"], bool) or not isinstance(d["text_scale"], (int, float)):
            raise MoodError("Text size must be a number")
        d["text_scale"] = round(max(0.8, min(1.5, float(d["text_scale"]))), 2)
    for key in ("icon_theme", "cursor_theme"):
        if d.get(key) is not None:
            v = str(d[key]).strip()
            if not v or "/" in v or v.startswith("."):
                d[key] = None
            else:
                d[key] = v[:64]
    if d.get("watch_apps") is not None:
        d["watch_apps"] = _str_list(d["watch_apps"], "Watched apps")
    if "watch_sites" in d:
        d["watch_sites"] = _str_list(d["watch_sites"] or [], "Watched sites")
    if d.get("preset") not in BUILTINS:
        d["preset"] = None
    return Mood(**d)


# ── registry ──────────────────────────────────────────────────────────────────

class MoodRegistry:
    def __init__(self, moods: Optional[list[Mood]] = None) -> None:
        self._lock = threading.RLock()
        self._moods: list[Mood] = moods if moods is not None else builtin_list()

    # reading (copies, so callers never hold shared objects)

    def all(self) -> list[Mood]:
        with self._lock:
            return [copy.deepcopy(m) for m in self._moods]

    def names(self) -> list[str]:
        with self._lock:
            return [m.name for m in self._moods]

    def get(self, name: str) -> Optional[Mood]:
        with self._lock:
            m = self._find(name)
            return copy.deepcopy(m) if m else None

    def has(self, name: str) -> bool:
        with self._lock:
            return self._find(name) is not None

    def first(self) -> str:
        with self._lock:
            return self._moods[0].name

    def index(self, name: str) -> int:
        with self._lock:
            for i, m in enumerate(self._moods):
                if m.name == name:
                    return i
            return 0

    def _find(self, name: str) -> Optional[Mood]:
        for m in self._moods:
            if m.name == name:
                return m
        return None

    def _clash(self, mood: Mood, ignore: Optional[str] = None) -> None:
        for m in self._moods:
            if m.name == ignore:
                continue
            if m.name.lower() == mood.name.lower() or m.slug == mood.slug:
                raise MoodError(f"There is already a mood called {m.name}")

    # writing

    def add(self, data: dict[str, Any]) -> Mood:
        mood = from_dict(data)
        with self._lock:
            if len(self._moods) >= MAX_MOODS:
                raise MoodError(f"Vibe holds at most {MAX_MOODS} moods")
            self._clash(mood)
            self._moods.append(mood)
            return copy.deepcopy(mood)

    def update(self, name: str, data: dict[str, Any]) -> Mood:
        with self._lock:
            old = self._find(name)
            if old is None:
                raise MoodError(f"Unknown mood '{name}'")
            merged = {**old.to_dict(), **data}
            # a new colour drops the hand-tuned palette that went with the old one
            if merged["colour"].lower() != old.colour.lower() and not {"pale", "ink", "sub"} & data.keys():
                merged.update(pale=None, ink=None, sub=None)
            mood = from_dict(merged)
            self._clash(mood, ignore=name)
            self._moods[self._moods.index(old)] = mood
            return copy.deepcopy(mood)

    def remove(self, name: str) -> None:
        with self._lock:
            m = self._find(name)
            if m is None:
                raise MoodError(f"Unknown mood '{name}'")
            if len(self._moods) == 1:
                raise MoodError("Keep at least one mood")
            self._moods.remove(m)

    def reset(self, name: str) -> Mood:
        """Put a mood made from a built-in back to that built-in's values,
        keeping its current name."""
        with self._lock:
            m = self._find(name)
            if m is None:
                raise MoodError(f"Unknown mood '{name}'")
            if m.preset not in BUILTINS:
                raise MoodError(f"{name} is your own mood; there is no preset to go back to")
            fresh = copy.deepcopy(BUILTINS[m.preset])
            fresh.name = m.name
            self._moods[self._moods.index(m)] = fresh
            return copy.deepcopy(fresh)

    # persistence

    def to_list(self) -> list[dict[str, Any]]:
        with self._lock:
            return [m.to_dict() for m in self._moods]

    def load(self, data: Any) -> list[str]:
        """Replace the moods with saved ones. Bad entries are skipped and
        reported; if nothing usable is left the built-ins come back."""
        problems: list[str] = []
        loaded: list[Mood] = []
        if not isinstance(data, list):
            problems.append("moods is not a list")
            data = []
        for item in data:
            try:
                mood = from_dict(item)
                if any(m.name.lower() == mood.name.lower() or m.slug == mood.slug for m in loaded):
                    raise MoodError(f"duplicate {mood.name}")
                if len(loaded) >= MAX_MOODS:
                    raise MoodError("too many moods")
                loaded.append(mood)
            except MoodError as e:
                problems.append(str(e))
        with self._lock:
            self._moods = loaded or builtin_list()
        return problems
