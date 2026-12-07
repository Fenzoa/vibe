"""Hook scripts: run the user's own programs when the mood changes.

Vibe looks in ~/.config/vibe/hooks/ for executables named

    <mood>-enter   <mood>-exit   any-enter   any-exit

(an extension such as .sh or .py is allowed; .example and .disabled files
are never run). On a change from Focus to Chill it runs focus-exit, any-exit,
chill-enter, any-enter, one after the other. If the mood has moved on while a
slow hook ran, the rest of that mood's enter hooks are skipped. The starting mood's enter hooks
run at launch and its exit hooks at quit.

Each hook gets VIBE_EVENT (enter|exit), VIBE_REASON (start|change|quit),
VIBE_MOOD (the mood now, empty at quit), VIBE_PREV_MOOD (the mood before,
empty at launch) and VIBE_COLOUR (the current mood's colour). Its output
goes to Vibe's log. A hook that runs longer than 30 s is stopped.

Hooks run in this service's own thread, so a slow hook never holds up the
theme, audio or Guardian. In --dry-run they are listed but not run.
"""
from __future__ import annotations

import logging
import os
import signal
import subprocess
import tempfile
import threading
import time
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Callable, Optional

from .. import config

log = logging.getLogger("vibe.hooks")

POLL_INTERVAL = 0.5
HOOK_TIMEOUT_S = 30.0
# At quit the exit hooks share this budget; app.shutdown waits 8 s for services.
QUIT_BUDGET_S = 5.0
KILL_GRACE_S = 1.0
MAX_LOG_LINES = 40
SKIP_SUFFIXES = {".example", ".disabled", ".bak", ".orig", ".swp", ".md", ".txt"}

README = """\
Vibe hooks
==========

Put executable programs in this folder and Vibe runs them when the mood
changes. Name them after the mood (lower case, spaces as dashes):

  focus-enter     runs when Focus starts
  focus-exit      runs when Focus ends
  any-enter       runs on every mood start
  any-exit        runs on every mood end

An extension is fine (focus-enter.sh). Files ending in .example or
.disabled are never run. Make a hook executable with:

  chmod +x focus-enter

Switching from Focus to Chill runs, in order:
  focus-exit, any-exit, chill-enter, any-enter

The mood you start in gets its enter hooks at launch, and its exit
hooks run at quit (those share 5 seconds, so keep them quick).

Each hook gets these environment variables:

  VIBE_EVENT      enter or exit
  VIBE_REASON     start, change or quit
  VIBE_MOOD       the mood now (empty at quit)
  VIBE_PREV_MOOD  the mood before (empty at launch)
  VIBE_COLOUR     the colour of the mood now, e.g. #2f6bff

Anything a hook prints goes to Vibe's log (Log tab). A hook that runs
longer than 30 seconds is stopped. The Setup tab lists the hooks Vibe
found and how each one did last time.

Vibe puts its own desktop changes back when it quits; it can't know what
your hooks changed, so give each enter hook an exit hook that undoes it.
"""

EXAMPLE = """\
#!/bin/sh
# Example hook. To use it, copy it without the .example ending and make
# it executable:
#
#   cp focus-enter.example focus-enter && chmod +x focus-enter
#
# Vibe then runs it every time Focus starts. Whatever it prints shows
# in Vibe's log.

echo "Focus started (was ${VIBE_PREV_MOOD:-nothing}) at $(date +%H:%M)"

# Ideas:
#   pkill -x telegram-desktop          # close a chat app
#   xdotool search --name Slack windowminimize
"""


def hooks_dir() -> Path:
    # A function, not a constant: tests and VIBE_HOME move CONFIG_DIR.
    return config.CONFIG_DIR / "hooks"


def ensure_folder(folder: Optional[Path] = None) -> Path:
    """Create the folder with a README and a disabled example the first time."""
    folder = folder or hooks_dir()
    if not folder.exists():
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "README").write_text(README, encoding="utf-8")
        example = folder / "focus-enter.example"
        example.write_text(EXAMPLE, encoding="utf-8")
        example.chmod(0o644)  # not executable, and the name keeps it from running anyway
        log.info("Created the hooks folder: %s", folder)
    return folder


def parse_name(name: str) -> Optional[tuple[str, str]]:
    """'focus-enter.sh' -> ('focus', 'enter'); None if it isn't a hook name."""
    if name.startswith(".") or name.endswith("~") or name == "README":
        return None
    stem, dot, suffix = name.partition(".")
    if dot and "." + suffix.rsplit(".", 1)[-1].lower() in SKIP_SUFFIXES:
        return None
    target, dash, event = stem.rpartition("-")
    if not dash or not target or event not in ("enter", "exit"):
        return None
    return target, event


def is_executable(p: Path) -> bool:
    return p.is_file() and os.access(p, os.X_OK)


@dataclass
class HookResult:
    file: str
    event: str
    reason: str
    started: float       # epoch seconds
    seconds: float
    status: str          # ok | failed | timeout | error | dry-run
    code: Optional[int]
    output: str          # last line it printed


class HooksModule:
    def __init__(self, state: Any, dry_run: bool = False, folder: Optional[Path] = None,
                 timeout: float = HOOK_TIMEOUT_S, quit_budget: float = QUIT_BUDGET_S,
                 clock: Callable[[], float] = time.monotonic) -> None:
        self.state = state
        self.dry_run = dry_run
        self._folder = folder
        self.timeout = timeout
        self.quit_budget = quit_budget
        self.clock = clock
        self.entered: Optional[str] = None   # the mood whose enter hooks ran last
        self.results: dict[str, HookResult] = {}
        self._lock = threading.Lock()
        self._warned: set[str] = set()

    @property
    def folder(self) -> Path:
        return self._folder or hooks_dir()

    # ── service loop ─────────────────────────────────────────────────────────

    def run(self) -> None:
        log.info("Hooks service started (%s).", self.folder)
        try:
            ensure_folder(self.folder)
        except OSError as e:
            log.warning("Could not create the hooks folder: %s", e)
        while self.state.running:
            self.tick()
            self.state.wait(POLL_INTERVAL)
        if self.entered is not None:
            deadline = self.clock() + self.quit_budget
            self.fire("exit", "quit", now="", prev=self.entered, deadline=deadline)
        log.info("Hooks service stopped.")

    def tick(self) -> None:
        mood = self.state.current_mood().name
        if mood == self.entered:
            return
        prev = self.entered
        if prev is not None:
            self.fire("exit", "change", now=mood, prev=prev)
            # The exit hooks may have taken a while: enter the mood it is now.
            mood = self.state.current_mood().name
        self.entered = mood
        self.fire("enter", "start" if prev is None else "change", now=mood, prev=prev or "")

    # ── running ──────────────────────────────────────────────────────────────

    def find(self, event: str, mood: str) -> list[Path]:
        """Hooks for this event, mood-specific first, then any-, each sorted by name."""
        from ..moods import slugify

        wanted = [slugify(mood), "any"]
        try:
            files = sorted(p for p in self.folder.iterdir() if p.is_file())
        except OSError:
            return []
        out: list[Path] = []
        for target in wanted:
            for p in files:
                if parse_name(p.name) != (target, event):
                    continue
                if is_executable(p):
                    out.append(p)
                elif p.name not in self._warned:
                    self._warned.add(p.name)
                    log.warning("Hook %s is not executable; run: chmod +x %s", p.name, p)
        return out

    def fire(self, event: str, reason: str, now: str, prev: str,
             deadline: Optional[float] = None) -> None:
        about = prev if event == "exit" else now
        hooks = self.find(event, about)
        if not hooks:
            return
        colour = ""
        if now:
            m = self.state.moods.get(now)
            colour = m.colour if m is not None else ""
        env = {
            **os.environ,
            "VIBE_EVENT": event, "VIBE_REASON": reason,
            "VIBE_MOOD": now, "VIBE_PREV_MOOD": prev, "VIBE_COLOUR": colour,
        }
        for i, path in enumerate(hooks):
            if event == "enter" and i and self.state.running and self.state.current_mood().name != now:
                # A slow hook ran past the mood: the rest of its enter hooks are out of date.
                log.info("Hooks %s skipped: %s has already ended.",
                         ", ".join(p.name for p in hooks[i:]), now)
                break
            if deadline is not None and self.clock() >= deadline:
                log.warning("Hook %s skipped: no time left at quit.", path.name)
                continue
            self._record(self.run_one(path, env, event, reason, deadline))

    def run_one(self, path: Path, env: dict[str, str], event: str, reason: str,
                deadline: Optional[float] = None) -> HookResult:
        started_wall = time.time()
        t0 = self.clock()
        if self.dry_run:
            log.info("[dry-run] Hook %s would run (%s, %s).", path.name, event, reason)
            return HookResult(path.name, event, reason, started_wall, 0.0, "dry-run", None, "")

        end = t0 + self.timeout
        if deadline is not None:
            end = min(end, deadline)
        log.info("Hook %s (%s, %s).", path.name, event, reason)
        with tempfile.TemporaryFile() as out:
            try:
                proc = subprocess.Popen(
                    [str(path)], cwd=str(self.folder), env=env,
                    stdin=subprocess.DEVNULL, stdout=out, stderr=subprocess.STDOUT,
                    start_new_session=True,  # its own process group, so a timeout stops its children too
                )
            except OSError as e:
                log.warning("Hook %s could not start: %s", path.name, e)
                return HookResult(path.name, event, reason, started_wall, 0.0, "error", None, str(e))

            timed_out = False
            stop_seen = False
            while True:
                try:
                    proc.wait(timeout=0.1)
                    break
                except subprocess.TimeoutExpired:
                    pass
                if not stop_seen and not self.state.running and deadline is None:
                    # Quitting while an enter hook runs: don't hold the quit up for long.
                    stop_seen = True
                    end = min(end, self.clock() + self.quit_budget)
                if self.clock() >= end:
                    timed_out = True
                    _stop_group(proc)
                    break

            out.seek(0)
            lines = out.read(64 * 1024).decode("utf-8", errors="replace").splitlines()
        seconds = round(self.clock() - t0, 2)
        for line in lines[:MAX_LOG_LINES]:
            log.info("  %s: %s", path.name, line)
        if len(lines) > MAX_LOG_LINES:
            log.info("  %s: (%d more lines)", path.name, len(lines) - MAX_LOG_LINES)
        last = lines[-1].strip()[:200] if lines else ""

        if timed_out:
            log.warning("Hook %s stopped after %.0f s.", path.name, seconds)
            return HookResult(path.name, event, reason, started_wall, seconds, "timeout", None, last)
        code = proc.returncode
        if code != 0:
            log.warning("Hook %s exited with %s.", path.name, code)
        return HookResult(path.name, event, reason, started_wall, seconds,
                          "ok" if code == 0 else "failed", code, last)

    def _record(self, r: HookResult) -> None:
        with self._lock:
            self.results[r.file] = r

    # ── for the Setup tab ────────────────────────────────────────────────────

    def describe(self) -> list[dict[str, Any]]:
        with self._lock:
            results = dict(self.results)
        return describe(self.folder, results)


def describe(folder: Path, results: Optional[dict[str, HookResult]] = None) -> list[dict[str, Any]]:
    """Every file in the folder (except the README), with what Vibe makes of it."""
    results = results or {}
    try:
        files = sorted(p for p in folder.iterdir() if p.is_file() and p.name != "README")
    except OSError:
        return []
    out = []
    for p in files:
        parsed = parse_name(p.name)
        last = results.get(p.name)
        out.append({
            "file": p.name,
            "target": parsed[0] if parsed else "",
            "event": parsed[1] if parsed else "",
            "hook": parsed is not None,
            "executable": is_executable(p),
            "last": asdict(last) if last else None,
        })
    return out


def _stop_group(proc: subprocess.Popen) -> None:  # type: ignore[type-arg]
    for sig in (signal.SIGTERM, signal.SIGKILL):
        try:
            os.killpg(proc.pid, sig)
        except ProcessLookupError:
            return
        except OSError:
            proc.kill()
        try:
            proc.wait(timeout=KILL_GRACE_S)
            return
        except subprocess.TimeoutExpired:
            continue
