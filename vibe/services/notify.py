"""Desktop notifications (libnotify), app name "Vibe", icon = the mood's mascot.

Kinds, each with its own switch in Setup:
    mood     a mood change made outside the window (shortcut, D-Bus)
    pause    pause/resume made outside the window
    summary  today's minutes per mood, when Vibe quits

Cinnamon drops every notification while "display notifications" is off,
critical ones too, and that is what Vibe's Do Not Disturb turns off. So
while DND is on, a notice shows for a few seconds as the panel icon's
label instead. The quit summary is sent after the desktop is put back,
so it shows whenever the user's own setting allows.
"""
from __future__ import annotations

import logging
from typing import Any, Callable, Optional

log = logging.getLogger("vibe.notify")

KINDS = ("mood", "pause", "summary")
APP = "Vibe"
TIMEOUT_MS = 5000


def summary_text(history: dict[str, Any]) -> Optional[str]:
    """'Focus 1 h 20 min · Chill 30 min · 3 catches' for today, or None."""
    days = history.get("days") or []
    if not days:
        return None
    moods = {k: v for k, v in (days[-1].get("moods") or {}).items() if v >= 1}
    if not moods:
        return None

    def fmt(m: float) -> str:
        h, mm = divmod(int(round(m)), 60)
        return f"{h} h {mm} min" if h else f"{mm} min"

    parts = [f"{k} {fmt(v)}" for k, v in sorted(moods.items(), key=lambda kv: -kv[1])]
    caught = len(history.get("today") or [])
    if caught:
        parts.append(f"{caught} catch{'es' if caught != 1 else ''}")
    return " · ".join(parts)


class Notifier:
    def __init__(self, state: Any, flash: Optional[Callable[[str], bool]] = None,
                 icon_for: Optional[Callable[[], str]] = None, dry_run: bool = False,
                 backend: Any = "auto") -> None:
        self.state = state
        self.flash = flash          # the panel icon's flash: True if it showed
        self.icon_for = icon_for    # path of the current mascot icon
        self.dry_run = dry_run
        self._notify = self._load() if backend == "auto" else backend
        self.sent: list[tuple[str, str, str]] = []

    def _load(self) -> Any:
        try:
            import gi
            gi.require_version("Notify", "0.7")
            from gi.repository import Notify
        except (ImportError, ValueError) as e:
            log.warning("Notifications off (%s).", e)
            return None
        if not Notify.is_initted() and not Notify.init(APP):
            log.warning("Notifications off (no notification service).")
            return None
        return Notify

    def enabled(self, kind: str) -> bool:
        return kind in (self.state.notify_kinds or [])

    def send(self, kind: str, title: str, body: str = "", dnd: Optional[bool] = None,
             force: bool = False) -> str:
        """Returns how it went out: off | panel | dry-run | sent | failed."""
        if not force and not self.enabled(kind):
            return "off"
        dnd = self.state.dnd_enabled if dnd is None else dnd
        if dnd:
            if self.flash is not None and self.flash(title):
                return "panel"
            return "off"
        self.sent.append((kind, title, body))
        if self.dry_run:
            log.info("[dry-run] notification: %s / %s", title, body)
            return "dry-run"
        if self._notify is None:
            return "failed"
        try:
            from gi.repository import GLib

            icon = self.icon_for() if self.icon_for else ""
            n = self._notify.Notification.new(title, body, icon)
            n.set_app_name(APP)
            n.set_timeout(TIMEOUT_MS)
            # pywebview's GTK app has no id; without this hint libnotify reads
            # the id anyway and prints GLib warnings for every notification.
            n.set_hint("desktop-entry", GLib.Variant("s", "vibe"))
            n.show()
            return "sent"
        except Exception as e:
            log.warning("Notification failed: %s", e)
            return "failed"
