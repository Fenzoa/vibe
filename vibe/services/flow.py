"""Flow: Pomodoro, away detection, automatic mood rules and window tidy.

Pomodoro: work runs in the current mood. A break switches to the break mood
(default Chill) and the Guardian rests. When the break ends, the work mood
comes back. The clock stops while Vibe is paused. A mood you pick during
work becomes the work mood; a mood you pick during a break ends the break.

Away: idle time past the limit, or a locked screen, pauses Vibe. The pause
counts from when you left. You resume it yourself. A break doesn't count as
away, and the count starts again after a resume or a break.

Rules (vibe/rules.py) wait while a Pomodoro runs or Vibe is paused.

Tidy, per mood: "minimise" minimises every window on the workspace except
Vibe's and the one in front. "workspace" moves you to an empty workspace and
adds one if none is empty. When the mood ends or Vibe quits, the minimised
windows come back. Windows opened on the tidy workspace move to the
workspace you came from, and an added workspace is removed. The workspace
count is a desktop setting, so the crash restore puts it back too.
"""
from __future__ import annotations

import logging
import threading
import time
from typing import Any, Callable, Optional

from .. import rules
from ..platform.windows import OWN_PID, FakeWindows, Win, Windows

log = logging.getLogger("vibe.flow")

TICK_S = 1.0
AWAY_EVERY_S = 5.0
APP_EVERY_S = 2.0
APP_DWELL_S = 5.0
MAX_STEP_S = 5.0          # a longer gap is a suspend; it doesn't count as time


# ── window tidy ──────────────────────────────────────────────────────────────

class Tidy:
    def __init__(self, windows: Windows, desktop: Any, own_pid: int = OWN_PID) -> None:
        self.w = windows
        self.desktop = desktop
        self.own_pid = own_pid
        self.mode = "off"
        self.minimised: list[int] = []     # bottom to top
        self.home: Optional[int] = None    # workspace before "workspace"
        self.spot: Optional[int] = None    # the tidy workspace
        self.added = False

    def apply(self, mode: str) -> None:
        if mode == self.mode:
            return
        self.undo()
        try:
            if mode == "minimise":
                self._minimise()
            elif mode == "workspace":
                self._workspace()
        except Exception:
            log.exception("Tidy %s failed.", mode)
        self.mode = mode

    def _minimise(self) -> None:
        here = self.w.current_workspace()
        front = self.w.active()
        for win in self.w.list():
            if (win.pid == self.own_pid or win.minimised or win.workspace not in (here, -1)
                    or (front is not None and win.xid == front.xid)):
                continue
            self.w.minimise(win.xid)
            self.minimised.append(win.xid)
        log.info("Tidy: minimised %d windows.", len(self.minimised))

    def _workspace(self) -> None:
        here = self.w.current_workspace()
        count = self.w.workspace_count()
        busy = {w.workspace for w in self.w.list() if w.pid != self.own_pid}
        empty = [i for i in range(count) if i not in busy and i != here]
        if empty:
            spot = empty[0]
        else:
            self.desktop.set_workspace_count(count + 1)
            self.added = True
            spot = count
            deadline = time.monotonic() + 2.0
            while self.w.workspace_count() <= spot and time.monotonic() < deadline:
                time.sleep(0.1)
        self.home, self.spot = here, spot
        self.w.activate_workspace(spot)
        log.info("Tidy: workspace %d (%s), from %d.", spot + 1, "added" if self.added else "empty", here + 1)

    def undo(self) -> None:
        """Put back what apply() did. Safe to call more than once."""
        mode, self.mode = self.mode, "off"
        try:
            if mode == "minimise" and self.minimised:
                front = self.w.active()
                still = {w.xid: w for w in self.w.list()}
                back = [x for x in self.minimised if x in still and still[x].minimised]
                for xid in back:
                    self.w.activate(xid)
                if front is not None and back:
                    self.w.activate(front.xid)   # keep what you were using in front
                log.info("Tidy: %d windows back.", len(back))
            elif mode == "workspace" and self.spot is not None and self.home is not None:
                for w in self.w.list():
                    if w.workspace == self.spot:
                        self.w.move(w.xid, self.home)
                self.w.activate_workspace(self.home)
                if self.added:
                    self.desktop.set_workspace_count(None)
                log.info("Tidy: back to workspace %d.", self.home + 1)
        except Exception:
            log.exception("Tidy: putting windows back failed.")
        finally:
            self.minimised, self.home, self.spot, self.added = [], None, None, False


# ── Pomodoro ─────────────────────────────────────────────────────────────────

class Pomodoro:
    def __init__(self, state: Any, switch: Callable[[str], None],
                 notice: Callable[[str, str], None]) -> None:
        self.state = state
        self.switch = switch
        self.notice = notice
        self.lock = threading.RLock()

    def _len(self, phase: str) -> float:
        st = self.state
        return 60.0 * {"work": st.pomo_work_min, "break": st.pomo_break_min, "long": st.pomo_long_min}[phase]

    def break_mood(self) -> str:
        st = self.state
        if st.moods.has(st.pomo_break_mood):
            return st.pomo_break_mood
        return "Chill" if st.moods.has("Chill") else st.moods.first()

    def _set(self, phase: str, **kw: Any) -> None:
        with self.state.lock:
            self.state.pomo_phase = phase
            self.state.pomo_left_s = self._len(phase) if phase != "off" else 0.0
            for k, v in kw.items():
                setattr(self.state, f"pomo_{k}", v)

    def round_in_set(self) -> int:
        st = self.state
        return (max(1, st.pomo_round) - 1) % st.pomo_rounds + 1

    def start(self) -> None:
        with self.lock:
            if self.state.pomo_phase != "off":
                return
            self._set("work", round=1, work_mood=self.state.current_vibe)
            log.info("Pomodoro started in %s.", self.state.current_vibe)

    def stop(self) -> None:
        with self.lock:
            st = self.state
            if st.pomo_phase == "off":
                return
            on_break, work = st.on_break, st.pomo_work_mood
            self._set("off", round=0, work_mood="")
            log.info("Pomodoro stopped.")
            if on_break and st.moods.has(work) and st.current_vibe != work:
                self.switch(work)

    def skip(self) -> None:
        with self.lock:
            if self.state.pomo_phase != "off":
                self._advance()

    def tick(self, dt: float) -> None:
        with self.lock:
            st = self.state
            if st.pomo_phase == "off" or st.paused:
                return
            with st.lock:
                st.pomo_left_s = max(0.0, st.pomo_left_s - dt)
            if st.pomo_left_s <= 0:
                self._advance()

    def credit(self, seconds: float) -> None:
        """Give back time spent away before the away pause started."""
        with self.lock:
            st = self.state
            if st.pomo_phase == "work":
                with st.lock:
                    st.pomo_left_s = min(self._len("work"), st.pomo_left_s + seconds)

    def _advance(self) -> None:
        st = self.state
        if st.pomo_phase == "work":
            long = st.pomo_round % st.pomo_rounds == 0
            phase = "long" if long else "break"
            self._set(phase)
            target = self.break_mood()
            mins = int(self._len(phase) // 60)
            log.info("Pomodoro: %s break, %d min, in %s.", "long" if long else "short", mins, target)
            if st.current_vibe != target:
                self.switch(target)
            self.notice(f"{'Long break' if long else 'Break'} · {mins} min",
                        f"Round {self.round_in_set()} of {st.pomo_rounds} done.")
        else:
            work = st.pomo_work_mood if st.moods.has(st.pomo_work_mood) else st.current_vibe
            self._set("work", round=st.pomo_round + 1, work_mood=work)
            log.info("Pomodoro: round %d in %s.", st.pomo_round, work)
            if st.current_vibe != work:
                self.switch(work)
            self.notice(f"Back to {work}", f"Round {self.round_in_set()} of {st.pomo_rounds} · {st.pomo_work_min} min")

    def mood_picked(self, name: str) -> None:
        """You (or a shortcut) picked a mood while the Pomodoro runs."""
        with self.lock:
            st = self.state
            if st.pomo_phase == "work":
                with st.lock:
                    st.pomo_work_mood = name
            elif st.on_break:
                log.info("Pomodoro: break ended early for %s.", name)
                self._set("work", round=st.pomo_round + 1, work_mood=name)


# ── away detection ───────────────────────────────────────────────────────────

class AwayWatch:
    def __init__(self, state: Any, idle_reader: Optional[Callable[[], Optional[int]]],
                 lock_reader: Optional[Callable[[], Optional[bool]]]) -> None:
        self.state = state
        self.read_idle = idle_reader
        self.read_lock = lock_reader
        self.watch_from: Optional[float] = None

    def check(self, now: float) -> Optional[tuple[str, float]]:
        """("locked" | "idle", seconds away) once you count as away, else None."""
        st = self.state
        if self.watch_from is None or st.paused or st.on_break or not st.away_enabled:
            self.watch_from = now
            return None
        if self.read_lock is not None and self.read_lock():
            idle = self._idle_s(now)
            return "locked", idle
        idle = self._idle_s(now)
        if idle >= 60 * st.away_min:
            return "idle", idle
        return None

    def _idle_s(self, now: float) -> float:
        ms = self.read_idle() if self.read_idle is not None else None
        since = now - (self.watch_from or now)
        return 0.0 if ms is None else max(0.0, min(ms / 1000.0, since))


def dbus_lock_reader() -> Optional[Callable[[], Optional[bool]]]:  # pragma: no cover
    try:
        import dbus

        proxy = dbus.SessionBus().get_object("org.cinnamon.ScreenSaver", "/org/cinnamon/ScreenSaver")
        iface = dbus.Interface(proxy, "org.cinnamon.ScreenSaver")
        iface.GetActive()
    except Exception as e:
        log.info("No screen lock state: %s", e)
        return None

    def read() -> Optional[bool]:
        try:
            return bool(iface.GetActive())
        except Exception:
            return None

    log.info("Screen lock state from org.cinnamon.ScreenSaver.")
    return read


# ── the service ──────────────────────────────────────────────────────────────

class FlowModule:
    def __init__(self, state: Any, desktop: Any, windows: Optional[Windows] = None,
                 idle_reader: Any = "auto", lock_reader: Any = "auto",
                 clock: Callable[[], float] = time.time, ready: Optional[threading.Event] = None,
                 own_pid: int = OWN_PID) -> None:
        self.state = state
        self.api: Any = None              # VibeAPI, set by app.main
        self.windows = windows if windows is not None else FakeWindows()
        self.own_pid = own_pid
        self.tidy = Tidy(self.windows, desktop, own_pid)
        self.pomodoro = Pomodoro(state, self._pomo_switch, self._pomo_notice)
        if idle_reader == "auto":
            from .activity import dbus_idle_reader
            idle_reader = dbus_idle_reader()
        if lock_reader == "auto":
            lock_reader = dbus_lock_reader()
        self.away = AwayWatch(state, idle_reader, lock_reader)
        self.clock = clock
        self.ready = ready
        self.last_tick: Optional[float] = None
        self.last_away = 0.0
        self.last_app = 0.0
        self.last_minute: Optional[str] = None
        self.mood = state.current_vibe
        self.moods = state.moods.names()
        # app rules: what's in front, since when, and whether a rule fired for it
        self.front: Optional[Win] = None
        self.front_since = 0.0
        self.front_done = False

    # ── mood changes ─────────────────────────────────────────────────────────

    def _switch(self, name: str, source: str) -> None:
        if self.api is not None:
            self.api.set_vibe(name, source=source)
        else:
            with self.state.lock:
                self.state.current_vibe, self.state.mood_source = name, source
        self.mood = self.state.current_vibe

    def _pomo_switch(self, name: str) -> None:
        self._switch(name, "pomodoro")

    def _notice(self, kind: str, title: str, body: str) -> None:
        if self.api is not None:
            self.api._notice(kind, title, body)

    def _pomo_notice(self, title: str, body: str) -> None:
        self._notice("mood", title, body)

    # ── loop ─────────────────────────────────────────────────────────────────

    def run(self) -> None:
        if self.ready is not None:
            # window calls go through the GTK loop, which runs once the UI is up
            while not self.ready.wait(0.5):
                if not self.state.running:
                    return
        log.info("Flow service started (windows: %s).", self.windows.name)
        while self.state.running:
            try:
                self.tick()
            except Exception:
                log.exception("Flow tick failed.")
            if self.state.wait(TICK_S):
                break
        log.info("Flow service stopped.")

    def tick(self, now: Optional[float] = None) -> None:
        now = self.clock() if now is None else now
        dt = 0.0 if self.last_tick is None else min(MAX_STEP_S, max(0.0, now - self.last_tick))
        self.last_tick = now
        self._follow_mood()
        self.pomodoro.tick(dt)
        if now - self.last_away >= AWAY_EVERY_S:
            self.last_away = now
            self._check_away(now)
        self._time_rules(now)
        if now - self.last_app >= APP_EVERY_S:
            self.last_app = now
            self._app_rules(now)
        self.tidy.apply(self.state.current_mood().tidy)

    def _follow_mood(self) -> None:
        st = self.state
        names = st.moods.names()
        cur = st.current_vibe
        if cur != self.mood:
            renamed = self.mood not in names and len(names) == len(self.moods)
            if not renamed and st.mood_source != "pomodoro" and st.pomo_phase != "off":
                self.pomodoro.mood_picked(cur)
            if renamed and st.pomo_work_mood == self.mood:
                with st.lock:
                    st.pomo_work_mood = cur
            self.mood = cur
        self.moods = names

    def _check_away(self, now: float) -> None:
        hit = self.away.check(now)
        if hit is None:
            return
        why, idle = hit
        log.info("Away (%s, %d s); pausing.", why, idle)
        self.pomodoro.credit(idle)
        if self.api is not None:
            self.api.set_paused(True, source="away", since=now - idle)
        else:
            self.state.set_paused(True, now - idle)
            self.state.pause_reason = "away"

    def _held(self) -> bool:
        st = self.state
        return not st.rules_enabled or st.paused or st.pomo_phase != "off"

    def _fire(self, rule: dict[str, str]) -> None:
        st = self.state
        what = rules.describe(rule)
        if not st.moods.has(rule["mood"]) or st.current_vibe == rule["mood"]:
            return
        log.info("Rule %s -> %s.", what, rule["mood"])
        with st.lock:
            st.last_rule = f"{what} → {rule['mood']}"
        self._switch(rule["mood"], "rule")
        self._notice("mood", rule["mood"], f"Rule: {what}")

    def _time_rules(self, now: float) -> None:
        t = time.localtime(now)
        minute = f"{t.tm_yday} {t.tm_hour:02d}:{t.tm_min:02d}"
        if minute == self.last_minute:
            return
        first = self.last_minute is None
        self.last_minute = minute
        if first:
            return      # a rule fires when its minute comes, not because Vibe started in it
        for rule in self.state.mood_rules:
            if rules.time_matches(rule, t):
                if self._held():
                    log.info("Rule %s held (paused, Pomodoro or rules off).", rules.describe(rule))
                else:
                    self._fire(rule)
                return

    def _app_rules(self, now: float) -> None:
        try:
            win = self.windows.active()
        except Exception as e:
            log.debug("No active window: %s", e)
            return
        if win is None or win.pid == self.own_pid:
            return       # Vibe's own window (or none) doesn't count as switching apps
        if self.front is None or win.xid != self.front.xid:
            with self.state.lock:       # -1 until the first window is seen
                self.state.window_switches += 1
            same_app = self.front is not None and self.front.app == win.app
            self.front, self.front_since = win, now
            if not same_app:
                self.front_done = False
                with self.state.lock:
                    self.state.front_app = win.app or win.instance
        if self.front_done or now - self.front_since < APP_DWELL_S:
            return
        names = win.names()
        rule = next((r for r in self.state.mood_rules if rules.app_matches(r, names)), None)
        if rule is None:
            self.front_done = True
            return
        if self._held():
            return        # try again once the hold ends, while the app is still in front
        self.front_done = True
        self._fire(rule)

    # ── API ──────────────────────────────────────────────────────────────────

    def release(self) -> None:
        """At quit, after the thread has stopped: put windows back."""
        self.tidy.undo()
