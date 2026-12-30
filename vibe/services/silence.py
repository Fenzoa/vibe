"""Silence: mutes other apps while a mood with "silence" on is running.

Every few seconds the playing streams are listed with `pactl`. Each one that
isn't allowed (Vibe itself, Spotify, screen readers, calls, system sounds and
the user's own list) is muted once. If you unmute it yourself it stays on.

The sound server remembers a mute per app, also after the app has closed: a
video that ended while muted would come back silent the next day. So a muted
stream that disappears is still owed an unmute, which it gets when the app
plays again. Mutes and debts are written to silence.json before they
happen, so a crash can't leave an app silent (see recover()).
"""
from __future__ import annotations

import json
import logging
import os
import re
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Iterable, Optional

from .. import config

log = logging.getLogger("vibe.silence")

POLL_S = 3.0
PACTL_TIMEOUT_S = 4
ALWAYS_ALLOWED = ("spotify", "spotatui", "librespot", "speech-dispatcher", "orca", "espeak")
# system sounds have their own setting per mood; a call must never go quiet
ALLOWED_ROLES = ("event", "phone", "communication", "a11y")

Runner = Callable[[list[str]], str]


def run_pactl(args: list[str]) -> str:
    out = subprocess.run(["pactl", *args], capture_output=True, text=True, timeout=PACTL_TIMEOUT_S,
                         env={**os.environ, "LC_ALL": "C"})
    if out.returncode != 0:
        raise OSError(out.stderr.strip() or f"pactl exited with {out.returncode}")
    return out.stdout


def dry_runner(args: list[str]) -> str:
    if args[:1] == ["set-sink-input-mute"]:
        log.info("[dry-run] pactl %s", " ".join(args))
        return ""
    return run_pactl(args)


@dataclass(frozen=True)
class Stream:
    index: int
    key: str                 # what the sound server remembers the mute under
    label: str
    names: frozenset[str]
    pid: Optional[int]
    role: str
    muted: bool


def _props(d: Any) -> dict[str, str]:
    p = d.get("properties") if isinstance(d, dict) else None
    return {str(k): str(v) for k, v in p.items()} if isinstance(p, dict) else {}


def list_streams(run: Runner) -> list[Stream]:
    inputs = json.loads(run(["-f", "json", "list", "sink-inputs"]) or "[]")
    if not inputs:
        return []
    # native PipeWire streams carry no process id themselves; their client does
    clients = {str(c.get("index")): _props(c)
               for c in json.loads(run(["-f", "json", "list", "clients"]) or "[]")}
    out = []
    for s in inputs:
        p, c = _props(s), clients.get(str(s.get("client")), {})
        names = [d.get(k, "") for d in (p, c)
                 for k in ("application.name", "application.process.binary", "node.name")]
        label = next((n for n in names if n), "an app")
        pid = p.get("application.process.id") or c.get("application.process.id") or ""
        out.append(Stream(
            index=int(s["index"]), key=p.get("module-stream-restore.id") or f"app:{label}", label=label,
            names=frozenset(n.lower() for n in names if n), pid=int(pid) if pid.isdigit() else None,
            role=p.get("media.role", "").lower(), muted=bool(s.get("mute")),
        ))
    return out


def allowed(stream: Stream, allow: Iterable[str], own_pid: int) -> bool:
    if stream.pid == own_pid or stream.role in ALLOWED_ROLES:
        return True
    return any(re.search(rf"(?<!\w){re.escape(a.lower())}(?!\w)", n)
               for a in (*ALWAYS_ALLOWED, *allow) if a for n in stream.names)


def silence_file() -> Path:
    return config.STATE_DIR / "silence.json"


class Silencer:
    """What Vibe has muted, and the rules for muting and unmuting."""

    def __init__(self, run: Runner = run_pactl, path: Optional[Path] = None, own_pid: Optional[int] = None,
                 save: bool = True) -> None:
        self.run = run
        self.path = path or silence_file()
        self.own_pid = own_pid if own_pid is not None else os.getpid()
        self.save_enabled = save
        self.muted: dict[int, str] = {}      # stream -> key, muted by Vibe and still there
        self.owed: set[str] = set()          # keys of muted streams that went away
        self.seen: set[int] = set()          # streams listed before
        # streams dealt with in this silent spell: one you unmute yourself stays on
        self.judged: set[int] = set()
        self._load()

    @property
    def busy(self) -> bool:
        return bool(self.muted or self.owed)

    # ── the record on disk ───────────────────────────────────────────────────

    def _load(self) -> None:
        """Streams muted by an earlier run count as owed, whether or not they
        still exist: the ids may belong to other streams by now."""
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            self.owed = {str(k) for k in data["keys"]}
        except FileNotFoundError:
            pass
        except (OSError, ValueError, KeyError, TypeError) as e:
            log.warning("Ignoring unreadable %s: %s", self.path, e)

    def _save(self) -> None:
        if not self.save_enabled:
            return
        keys = sorted({*self.muted.values(), *self.owed})
        if not keys:
            self.path.unlink(missing_ok=True)
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps({"keys": keys}), encoding="utf-8")
        os.replace(tmp, self.path)

    def _set(self, s: Stream, on: bool) -> bool:
        try:
            self.run(["set-sink-input-mute", str(s.index), "1" if on else "0"])
            return True
        except (OSError, subprocess.SubprocessError) as e:
            log.info("%s %s failed: %s", "Muting" if on else "Unmuting", s.label, e)   # it may have just ended
            return False

    # ── rules ────────────────────────────────────────────────────────────────

    def update(self, on: bool, allow: Iterable[str] = ()) -> None:
        """Mute what should be quiet (on), or give everything back (off)."""
        streams = list_streams(self.run)
        here = {s.index for s in streams}
        before = (dict(self.muted), set(self.owed))
        for index in [i for i in self.muted if i not in here]:
            self.owed.add(self.muted.pop(index))
        self.seen &= here
        allow = list(allow)
        settled: set[str] = set()
        for s in streams:
            quiet = on and not allowed(s, allow, self.own_pid)
            mine = s.index in self.muted
            # muted from its first moment because the server remembered our mute
            inherited = s.index not in self.seen and s.muted and s.key in self.owed
            self.seen.add(s.index)
            if quiet:
                if mine:
                    continue
                if inherited:
                    self.muted[s.index] = s.key
                elif not s.muted and s.index not in self.judged:
                    self.muted[s.index] = s.key
                    self._save()                      # before the mute: a crash can't lose it
                    if self._set(s, True):
                        log.info("Silenced %s.", s.label)
                    else:
                        del self.muted[s.index]
                        self._save()
                self.judged.add(s.index)
            elif mine or inherited:
                if not s.muted or self._set(s, False):
                    self.muted.pop(s.index, None)
                    settled.add(s.key)
                    if s.muted:
                        log.info("%s can be heard again.", s.label)
        self.judged = self.judged & here if on else set()
        # an app that has been given back owes nothing, unless another stream of it is still muted
        self.owed -= settled - set(self.muted.values())
        if (self.muted, self.owed) != before:
            self._save()


def recover(run: Runner = run_pactl) -> bool:
    """`vibe --restore`: unmute what a crashed run left silent."""
    if not silence_file().exists():
        return False
    s = Silencer(run)
    try:
        s.update(False)
    except (OSError, ValueError, subprocess.SubprocessError) as e:
        log.warning("Could not unmute other apps: %s", e)
        return False
    if s.owed:
        log.info("Still to unmute, once they play again: %d apps.", len(s.owed))
    return True


class SilenceModule:
    def __init__(self, state: Any, silencer: Optional[Silencer] = None, dry_run: bool = False) -> None:
        self.state = state
        self.silencer = silencer or Silencer(dry_runner if dry_run else run_pactl, save=not dry_run)
        self._failed = ""

    def wanted(self) -> bool:
        return bool(self.state.current_mood().silence) and not self.state.paused

    def tick(self, on: bool) -> None:
        try:
            self.silencer.update(on, self.state.silence_allow)
            self._failed = ""
        except (OSError, ValueError, KeyError, subprocess.SubprocessError) as e:
            if str(e) != self._failed:               # once, not every three seconds
                log.warning("Can't list playing apps: %s", e)
                self._failed = str(e)

    def run(self) -> None:
        log.info("Silence service started.")
        was, last = False, 0.0
        try:
            while self.state.running:
                on = self.wanted()
                now = time.monotonic()
                if on != was or ((on or self.silencer.busy) and now - last >= POLL_S):
                    self.tick(on)
                    was, last = on, now
                self.state.wait(0.5)
        finally:
            if self.silencer.busy:
                self.tick(False)
            log.info("Silence service stopped.")
