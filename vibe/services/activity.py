"""Records, minute by minute, how much of each minute you were at the keyboard.

The dashboard's timeline draws one bar per minute from this: window switches
slice the bar into thinner lines, a gap is a minute away. The switches are
counted by the Flow service (AppState.window_switches). Idle time comes from Cinnamon's idle
monitor over D-Bus (milliseconds since the last input). Without it, minutes
are stored as -1 (unknown) and drawn as plain session bars.
"""
from __future__ import annotations

import logging
import time
from typing import Any, Callable, Optional

log = logging.getLogger("vibe.activity")

SAMPLE_S = 5
# Input within this window counts the sample as active (reading and thinking
# without touching the keyboard is still work).
ACTIVE_WITHIN_MS = 60_000

IDLE_MONITORS = [
    ("org.cinnamon.Muffin.IdleMonitor", "/org/cinnamon/Muffin/IdleMonitor/Core",
     "org.cinnamon.Muffin.IdleMonitor"),
    ("org.gnome.Mutter.IdleMonitor", "/org/gnome/Mutter/IdleMonitor/Core",
     "org.gnome.Mutter.IdleMonitor"),
]


def dbus_idle_reader() -> Optional[Callable[[], Optional[int]]]:
    """A function returning idle milliseconds, or None if no monitor exists."""
    try:
        import dbus
        bus = dbus.SessionBus()
    except Exception as e:  # pragma: no cover - depends on the session
        log.info("No D-Bus session for idle time: %s", e)
        return None
    for name, path, iface in IDLE_MONITORS:
        try:
            if not bus.name_has_owner(name):
                continue
            proxy = dbus.Interface(bus.get_object(name, path), iface)
            proxy.GetIdletime()

            def read(proxy: Any = proxy) -> Optional[int]:
                try:
                    return int(proxy.GetIdletime())
                except Exception:
                    return None
            log.info("Idle time from %s.", name)
            return read
        except Exception as e:
            log.debug("Idle monitor %s unusable: %s", name, e)
    log.info("No idle monitor found; timeline minutes will be unmeasured.")
    return None


class ActivityModule:
    def __init__(self, state: Any, db: Any = None,
                 idle_reader: Any = "auto", clock: Callable[[], float] = time.time) -> None:
        self.state = state
        if db is None:
            from .analytics import AnalyticsDB
            db = AnalyticsDB()
        self.db = db
        self.read_idle = dbus_idle_reader() if idle_reader == "auto" else idle_reader
        self.clock = clock
        self.minute: Optional[int] = None
        self.samples = 0
        self.active = 0
        self.vibe = ""
        self.switch_base = -1      # AppState.window_switches when the minute began
        self.switch_seen = -1      # ... and at the latest sample

    def _vibe(self) -> str:
        v = self.state.current_vibe
        return v.value if hasattr(v, "value") else str(v)

    def sample(self) -> None:
        if getattr(self.state, "paused", False):
            return  # paused minutes leave a gap in the timeline
        now = self.clock()
        switches = self.state.window_switches
        minute = int(now // 60 * 60)
        if self.minute is not None and minute != self.minute:
            self.flush()
        if self.minute != minute:
            # a switch between the last sample and the minute's start belongs to
            # this minute; after a pause or suspend, start from now
            follows = self.minute is not None and minute - self.minute == 60
            self.switch_base = self.switch_seen if follows and self.switch_seen >= 0 else switches
            self.minute, self.samples, self.active = minute, 0, 0
        elif self.switch_base < 0:
            self.switch_base = switches
        self.switch_seen = switches
        self.vibe = self._vibe()
        self.samples += 1
        if self.read_idle is not None:
            idle = self.read_idle()
            if idle is not None and idle < ACTIVE_WITHIN_MS:
                self.active += 1

    def flush(self) -> None:
        if self.minute is None or self.samples == 0:
            return
        if self.read_idle is None:
            active_s = -1
        else:
            active_s = round(60 * self.active / self.samples)
        known = self.switch_base >= 0 and self.switch_seen >= 0
        self.db.record_activity(self.minute, self.vibe, active_s,
                                self.switch_seen - self.switch_base if known else -1)

    def run(self) -> None:
        log.info("Activity recorder started.")
        try:
            while self.state.running:
                self.sample()
                if self.state.wait(SAMPLE_S):
                    break
        finally:
            self.flush()
            self.db.close()
            log.info("Activity recorder stopped.")
