"""Automatic mood rules: by time of day, or by the app in front.

    {"kind": "time", "at": "23:00", "days": "all" | "weekdays" | "weekends", "mood": "Sleep"}
    {"kind": "app", "app": "code", "mood": "Focus"}

A time rule fires once, when the clock reaches its minute on one of its days.
An app rule fires when a matching app has been in front for a few seconds;
it fires again only after another app has been in front. Neither switches
back: a rule starts a mood, and you or the next rule end it.
"""
from __future__ import annotations

import logging
import re
import time
from typing import Any, Iterable, Optional

log = logging.getLogger("vibe.rules")

KINDS = ("time", "app")
DAYS = ("all", "weekdays", "weekends")
MAX_RULES = 16
APP_MAX = 40
HHMM = re.compile(r"^([01]?\d|2[0-3]):([0-5]\d)$")


class RuleError(ValueError):
    """A rule the editor refuses; the message is shown to the user."""


def clean_rule(d: Any, moods: Optional[Iterable[str]] = None) -> dict[str, str]:
    if not isinstance(d, dict):
        raise RuleError("A rule must be an object.")
    kind = d.get("kind")
    mood = d.get("mood")
    if kind not in KINDS:
        raise RuleError(f"Unknown rule kind {kind!r}.")
    if not isinstance(mood, str) or not mood:
        raise RuleError("Pick a mood for the rule.")
    if moods is not None and mood not in set(moods):
        raise RuleError(f"There is no mood called {mood}.")
    if kind == "time":
        at = d.get("at")
        m = HHMM.match(at) if isinstance(at, str) else None
        if not m:
            raise RuleError("Time must look like 23:00.")
        days = d.get("days", "all")
        if days not in DAYS:
            raise RuleError(f"Unknown days {days!r}.")
        return {"kind": "time", "at": f"{int(m.group(1)):02d}:{m.group(2)}", "days": days, "mood": mood}
    app = d.get("app")
    if not isinstance(app, str) or not app.strip():
        raise RuleError("Name the app, e.g. code or firefox.")
    app = app.strip().lower()
    if len(app) > APP_MAX or any(c.isspace() for c in app):
        raise RuleError("Use the app's one-word name, as the Flow tab shows it.")
    return {"kind": "app", "app": app, "mood": mood}


def clean_rules(values: Any, moods: Optional[Iterable[str]] = None) -> list[dict[str, str]]:
    """Every valid rule, in order; invalid ones are skipped with a warning."""
    if not isinstance(values, list):
        raise TypeError("expected a list of rules")
    names = list(moods) if moods is not None else None
    out: list[dict[str, str]] = []
    for v in values[:MAX_RULES]:
        try:
            out.append(clean_rule(v, names))
        except RuleError as e:
            log.warning("Skipping rule %r: %s", v, e)
    return out


def time_matches(rule: dict[str, str], t: time.struct_time) -> bool:
    if rule["kind"] != "time" or rule["at"] != f"{t.tm_hour:02d}:{t.tm_min:02d}":
        return False
    weekend = t.tm_wday >= 5
    return rule["days"] == "all" or (rule["days"] == "weekends") == weekend


def app_matches(rule: dict[str, str], names: set[str]) -> bool:
    return rule["kind"] == "app" and rule["app"] in names


def describe(rule: dict[str, str]) -> str:
    if rule["kind"] == "time":
        days = {"all": "", "weekdays": " on weekdays", "weekends": " at weekends"}[rule["days"]]
        return f"{rule['at']}{days}"
    return f"{rule['app']} in front"


def rename_mood(rules: list[dict[str, str]], old: str, new: str) -> list[dict[str, str]]:
    return [{**r, "mood": new} if r["mood"] == old else r for r in rules]


def drop_mood(rules: list[dict[str, str]], name: str) -> list[dict[str, str]]:
    return [r for r in rules if r["mood"] != name]
