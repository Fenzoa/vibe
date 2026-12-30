"""Guardian: interrupts a blocked app with a pause, a passage, or an oath.

The decisions live here and are testable without a window. The full-screen
overlay is an `Overlay` object (see vibe/overlay.py) that shows a Session and
reports the user's choice back through GuardianModule.resolve().

Outcomes
  close   close the blocked app, or the browser window showing the site (allowed at any time)
  unlock  allow the app for `unlock_minutes` (after the pause, or a typed oath)
  dismiss end an ambient reminder (after its pause)
"""
from __future__ import annotations

import json
import logging
import random
import threading
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Optional, Protocol

from .. import config
from .analytics import AnalyticsDB
from ..platform.windows import Windows
from .blocker import close_app
from .sites import find_sites

log = logging.getLogger("vibe.guardian")

PASSAGES_FILE = config.PACKAGE_DIR / "data" / "passages.json"
WAIT_S = {"gentle": 10, "firm": 30, "oath": 0}
AMBIENT_WAIT_S = 10


# ── passages ────────────────────────────────────────────────────────────────

def load_passages(path: Optional[Path] = None) -> list[dict[str, Any]]:
    return json.loads((path or PASSAGES_FILE).read_text(encoding="utf-8"))


def available_books(passages: list[dict[str, Any]]) -> list[str]:
    return sorted({p["book"] for p in passages})


def pick_entry(selected_books: list[str], passages: list[dict[str, Any]],
               rng: random.Random | None = None) -> dict[str, Any]:
    rng = rng or random.Random()
    wanted = {b.lower() for b in selected_books}
    pool = [p for p in passages if p["book"].lower() in wanted]
    return rng.choice(pool or passages)


# Typographic characters a keyboard can't easily produce, mapped one-to-one
# to what people actually type. One-to-one keeps character positions aligned.
_TYPE_EQUIV = str.maketrans({
    "—": "-", "–": "-",
    "‘": "'", "’": "'",
    "“": '"', "”": '"',
    "…": ".",
})


def _norm(s: str) -> str:
    return s.translate(_TYPE_EQUIV)


def oath_diff(typed: str, target: str) -> list[tuple[str, bool]]:
    t_typed, t_target = _norm(typed), _norm(target)
    return [(ch, i < len(t_target) and t_typed[i] == t_target[i]) for i, ch in enumerate(typed)]


def oath_complete(typed: str, target: str) -> bool:
    return _norm(typed) == _norm(target)


# ── sessions ────────────────────────────────────────────────────────────────

@dataclass
class Session:
    kind: str                      # "intercept" | "ambient"
    app: Optional[str]
    mode: str                      # gentle | firm | oath (ambient is always gentle)
    vibe: str
    entry: dict[str, Any]
    unlock_minutes: int
    # the mood's colours and mascot shape, for the popup
    look: dict[str, str] = field(default_factory=dict)
    source: str = "app"            # app | site
    id: str = field(default_factory=lambda: uuid.uuid4().hex)
    opened: float = field(default_factory=time.time)

    @property
    def wait_s(self) -> int:
        return AMBIENT_WAIT_S if self.kind == "ambient" else WAIT_S[self.mode]

    def to_js(self) -> dict[str, Any]:
        e = self.entry
        return {
            "id": self.id,
            "kind": self.kind,
            "app": self.app,
            "source": self.source,
            "mode": self.mode,
            "vibe": self.vibe,
            "look": dict(self.look),
            "waitSeconds": max(0, int(round(self.wait_s - (time.time() - self.opened)))),
            "unlockMinutes": self.unlock_minutes,
            "text": e["text"],
            "book": e["book"],
            "author": e["author"],
            "translator": e.get("translator"),
            "where": e.get("where"),
        }


class Overlay(Protocol):
    def open(self, session: Session) -> None: ...
    def close(self) -> None: ...


# ── module ──────────────────────────────────────────────────────────────────

class GuardianModule:
    def __init__(self, state: Any, overlay: Overlay, db: Optional[AnalyticsDB] = None,
                 closer: Callable[[str], int] = close_app,
                 passages: Optional[list[dict[str, Any]]] = None,
                 windows: Optional[Windows] = None) -> None:
        self.state = state
        self.windows = windows if windows is not None else Windows()
        self.overlay = overlay
        self.db = db or AnalyticsDB()
        self.closer = closer
        self.passages = passages or load_passages()
        self.active: Optional[Session] = None
        self.last_ambient = time.time()
        self._lock = threading.Lock()

    def _vibe(self) -> str:
        return str(self.state.current_vibe)

    def _look(self) -> dict[str, str]:
        mood = getattr(self.state, "current_mood", None)
        if mood is None:
            return {}
        m = mood()
        return {**m.palette(), "shape": m.shape}

    # ── loop ─────────────────────────────────────────────────────────────────

    def run(self) -> None:
        log.info("Guardian started.")
        evt = self.state.sentinel_intercept_event
        try:
            while self.state.running:
                if evt.wait(timeout=1.0):
                    evt.clear()
                    with self.state.lock:
                        app, source = self.state.last_intercepted, self.state.last_intercept_source
                    if app:
                        self.on_intercept(app, source)
                self.check_ambient()
        finally:
            self.close_active()
            self.db.close()
            log.info("Guardian stopped.")

    def on_intercept(self, app: str, source: str = "app") -> Optional[Session]:
        if not self.state.guardian_enabled or self.state.resting or self.state.is_unlocked(app):
            return None
        return self._open("intercept", app, self.state.guardian_mode, source)

    def check_ambient(self, now: Optional[float] = None) -> Optional[Session]:
        now = now or time.time()
        interval = max(5, int(self.state.ambient_reminder_min)) * 60
        if (now - self.last_ambient < interval or not self.state.guardian_enabled
                or not self.state.ambient_reminders or self.state.resting or self.active is not None):
            return None
        self.last_ambient = now
        return self._open("ambient", None, "gentle")

    def _open(self, kind: str, app: Optional[str], mode: str, source: str = "app") -> Optional[Session]:
        with self._lock:
            if self.active is not None:
                log.info("Guardian: overlay already open; ignoring %s.", app or kind)
                return None
            session = Session(
                kind=kind, app=app, mode=mode, vibe=self._vibe(),
                entry=pick_entry(list(self.state.selected_books), self.passages),
                unlock_minutes=int(self.state.unlock_minutes),
                look=self._look(), source=source,
            )
            self.active = session
        log.info("Guardian: %s for %s (mode %s).", kind, app or "-", mode)
        try:
            self.overlay.open(session)
        except Exception:
            log.exception("Guardian: could not open the overlay.")
            with self._lock:
                self.active = None
            return None
        return session

    # ── outcome (called from the overlay) ───────────────────────────────────

    def resolve(self, session_id: str, outcome: str, typed: str = "") -> dict[str, Any]:
        with self._lock:
            s = self.active
            if s is None or s.id != session_id:
                return {"ok": False, "error": "No such session"}
            waited = time.time() - s.opened >= s.wait_s - 0.5

            if outcome == "close" and s.kind == "intercept":
                pass
            elif outcome == "dismiss" and s.kind == "ambient":
                if not waited:
                    return {"ok": False, "error": "Wait for the pause to finish"}
            elif outcome == "unlock" and s.kind == "intercept":
                if s.mode == "oath":
                    if not oath_complete(typed or "", s.entry["text"]):
                        return {"ok": False, "error": "The passage does not match yet"}
                elif not waited:
                    return {"ok": False, "error": "Wait for the pause to finish"}
            else:
                return {"ok": False, "error": f"'{outcome}' is not allowed here"}
            self.active = None

        if outcome == "close":
            if s.source == "site":
                log.info("Guardian: closed %s (%d windows).", s.app, self._close_site(s.app))
            else:
                log.info("Guardian: closed %s (%d processes).", s.app, self.closer(s.app))
            self.db.log_intercept(s.app, s.vibe, "closed", s.source)
        elif outcome == "unlock":
            self.state.grant_unlock(s.app, s.unlock_minutes)
            if s.mode == "oath":
                with self.state.lock:
                    self.state.oath_count += 1
            log.info("Guardian: %s unlocked for %d min.", s.app, s.unlock_minutes)
            self.db.log_intercept(s.app, s.vibe, "unlocked", s.source)
        self.last_ambient = time.time()
        self._close_overlay()
        return {"ok": True, "outcome": outcome}

    def _close_site(self, site: str) -> int:
        """Close the browser windows that show the site right now."""
        try:
            found = find_sites(self.windows.list(), [site])
            for _name, xid in found:
                self.windows.close(xid)
            return len(found)
        except Exception:
            log.exception("Guardian: could not close the browser window.")
            return 0

    def close_active(self) -> None:
        with self._lock:
            had = self.active is not None
            self.active = None
        if had:
            self._close_overlay()

    def _close_overlay(self) -> None:
        try:
            self.overlay.close()
        except Exception:
            log.exception("Guardian: could not close the overlay.")
