"""Windows and workspaces, for the per-mood window tidy and app rules.

The real backend uses libwnck (X11). Wnck belongs to the GTK main thread, so
a call from a service thread is handed to that thread and waited for. At quit
the GTK loop has ended and the main thread calls in directly.

The fake backend records what it would do; --dry-run and the tests use it.
"""
from __future__ import annotations

import logging
import os
import threading
from dataclasses import dataclass, replace
from typing import Any, Callable, Optional

log = logging.getLogger("vibe.platform.windows")

CALL_TIMEOUT_S = 3.0


@dataclass(frozen=True)
class Win:
    xid: int
    pid: int
    workspace: int          # -1: on every workspace (pinned)
    minimised: bool
    app: str                # class group, lower case (e.g. "code")
    instance: str           # class instance, lower case
    title: str = ""

    def names(self) -> set[str]:
        """Names an app rule can match: window class, instance and process name."""
        out = {self.app, self.instance}
        try:
            with open(f"/proc/{self.pid}/comm") as f:
                out.add(f.read().strip().lower())
        except OSError:
            pass
        return {n for n in out if n}


class Windows:
    """Interface. Window lists are bottom-to-top in stacking order."""

    name = "none"

    def list(self) -> list[Win]:
        return []

    def active(self) -> Optional[Win]:
        return None

    def minimise(self, xid: int) -> None: ...

    def activate(self, xid: int) -> None:
        """Raise and focus a window, un-minimising it."""

    def close(self, xid: int) -> None:
        """Ask a window to close, as its close button does."""

    def move(self, xid: int, workspace: int) -> None: ...

    def workspace_count(self) -> int:
        return 1

    def current_workspace(self) -> int:
        return 0

    def activate_workspace(self, index: int) -> None: ...


class FakeWindows(Windows):
    name = "fake"

    def __init__(self, wins: Optional[list[Win]] = None, workspaces: int = 4,
                 active: Optional[int] = None) -> None:
        self.wins = list(wins or [])
        self.count = workspaces
        self.current = 0
        self.active_xid = active
        self.calls: list[tuple[str, Any]] = []

    def _rec(self, what: str, *args: Any) -> None:
        self.calls.append((what, *args))
        log.info("[dry-run] window %s %s", what, " ".join(map(str, args)))

    def _set(self, xid: int, **kw: Any) -> None:
        self.wins = [replace(w, **kw) if w.xid == xid else w for w in self.wins]

    def list(self) -> list[Win]:
        return list(self.wins)

    def active(self) -> Optional[Win]:
        return next((w for w in self.wins if w.xid == self.active_xid), None)

    def minimise(self, xid: int) -> None:
        self._rec("minimise", xid)
        self._set(xid, minimised=True)
        if self.active_xid == xid:
            self.active_xid = None

    def activate(self, xid: int) -> None:
        self._rec("activate", xid)
        self._set(xid, minimised=False)
        self.active_xid = xid

    def close(self, xid: int) -> None:
        self._rec("close", xid)
        self.wins = [w for w in self.wins if w.xid != xid]

    def move(self, xid: int, workspace: int) -> None:
        self._rec("move", xid, workspace)
        self._set(xid, workspace=workspace)

    def workspace_count(self) -> int:
        return self.count

    def current_workspace(self) -> int:
        return self.current

    def activate_workspace(self, index: int) -> None:
        self._rec("workspace", index)
        self.current = index


class WnckWindows(Windows):  # pragma: no cover - needs a live X session
    name = "wnck"

    def __init__(self) -> None:
        import gi

        gi.require_version("Wnck", "3.0")
        from gi.repository import GLib, Wnck

        self._GLib, self._Wnck = GLib, Wnck
        # A pager may minimise and activate other apps' windows without the
        # window manager's focus-stealing rules getting in the way.
        Wnck.set_client_type(Wnck.ClientType.PAGER)
        self._screen: Any = None

    def _call(self, fn: Callable[[Any], Any]) -> Any:
        def run() -> Any:
            if self._screen is None:
                self._screen = self._Wnck.Screen.get_default()
            self._screen.force_update()
            out = fn(self._screen)
            self._flush()
            return out

        if threading.current_thread() is threading.main_thread():
            return run()
        done = threading.Event()
        box: dict[str, Any] = {}

        def on_main() -> bool:
            try:
                box["out"] = run()
            except Exception as e:
                box["err"] = e
            done.set()
            return False

        self._GLib.idle_add(on_main)
        if not done.wait(CALL_TIMEOUT_S):
            raise TimeoutError("the GTK main loop didn't answer")
        if "err" in box:
            raise box["err"]
        return box.get("out")

    @staticmethod
    def _flush() -> None:
        from gi.repository import Gdk

        display = Gdk.Display.get_default()
        if display is not None:
            display.flush()

    def _win(self, w: Any, screen: Any) -> Win:
        ws = w.get_workspace()
        return Win(
            xid=int(w.get_xid()), pid=int(w.get_pid()),
            workspace=-1 if ws is None or w.is_pinned() else ws.get_number(),
            minimised=bool(w.is_minimized()),
            app=(w.get_class_group_name() or "").lower(),
            instance=(w.get_class_instance_name() or "").lower(),
            title=w.get_name() or "",
        )

    def _normal(self, w: Any) -> bool:
        return w.get_window_type() == self._Wnck.WindowType.NORMAL and not w.is_skip_tasklist()

    def _find(self, screen: Any, xid: int) -> Any:
        return next((w for w in screen.get_windows() if w.get_xid() == xid), None)

    def list(self) -> list[Win]:
        return self._call(lambda s: [self._win(w, s) for w in s.get_windows_stacked() if self._normal(w)])

    def active(self) -> Optional[Win]:
        def get(s: Any) -> Optional[Win]:
            w = s.get_active_window()
            return self._win(w, s) if w is not None and self._normal(w) else None
        return self._call(get)

    def minimise(self, xid: int) -> None:
        def do(s: Any) -> None:
            w = self._find(s, xid)
            if w is not None:
                w.minimize()
        self._call(do)

    def activate(self, xid: int) -> None:
        def do(s: Any) -> None:
            w = self._find(s, xid)
            if w is not None:
                w.activate(self._time())
        self._call(do)

    def close(self, xid: int) -> None:
        def do(s: Any) -> None:
            w = self._find(s, xid)
            if w is not None:
                w.close(self._time())
        self._call(do)

    def move(self, xid: int, workspace: int) -> None:
        def do(s: Any) -> None:
            w, ws = self._find(s, xid), s.get_workspace(workspace)
            if w is not None and ws is not None:
                w.move_to_workspace(ws)
        self._call(do)

    def workspace_count(self) -> int:
        return self._call(lambda s: int(s.get_workspace_count()))

    def current_workspace(self) -> int:
        def get(s: Any) -> int:
            ws = s.get_active_workspace()
            return ws.get_number() if ws is not None else 0
        return self._call(get)

    def activate_workspace(self, index: int) -> None:
        def do(s: Any) -> None:
            ws = s.get_workspace(index)
            if ws is not None:
                ws.activate(self._time())
        self._call(do)

    @staticmethod
    def _time() -> int:
        from gi.repository import Gtk

        return int(Gtk.get_current_event_time())


def get_windows(desktop_name: str) -> Windows:
    """Real windows only with the Cinnamon backend; otherwise the fake."""
    if desktop_name == "cinnamon":
        try:
            return WnckWindows()
        except Exception as e:  # pragma: no cover
            log.warning("Window tidy and app rules are off: %s", e)
            return Windows()
    return FakeWindows()


OWN_PID = os.getpid()
