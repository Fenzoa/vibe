"""Control Vibe from outside its window, over the session D-Bus.

The running Vibe owns org.vibe.Vibe on your session bus (only your login
session can reach it) and answers:

    SetMood(s name)   switch mood
    TogglePause()     pause or resume; returns the new state
    Status()          JSON: mood, paused, muted, session seconds, moods
    Show()            bring the window to the front
    Quit()            quit (the desktop is put back as usual)

Try it:  gdbus call --session -d org.vibe.Vibe -o /org/vibe/Vibe -m org.vibe.Vibe.Status

A second `vibe.sh` (a shortcut, the menu entry) finds the running one here,
hands over its --mood/--pause/--show, and exits.
"""
from __future__ import annotations

import json
import logging
from typing import Any, Callable, Optional

log = logging.getLogger("vibe.bus")

BUS_NAME = "org.vibe.Vibe"
OBJECT_PATH = "/org/vibe/Vibe"
INTERFACE = "org.vibe.Vibe"


class BusError(Exception):
    pass


def serve(api: Any, show: Callable[[], None]) -> Optional[Any]:
    """Own the bus name and answer calls on the GTK main loop pywebview runs.
    Returns the service object (keep a reference), or None if that isn't possible."""
    try:
        import dbus
        import dbus.service
        from dbus.mainloop.glib import DBusGMainLoop
    except ImportError as e:
        log.warning("D-Bus control off (%s).", e)
        return None

    # A private connection, so the blocking calls other services make on the
    # shared session bus from their own threads never touch this one.
    try:
        bus = dbus.SessionBus(private=True, mainloop=DBusGMainLoop())
        name = dbus.service.BusName(BUS_NAME, bus, do_not_queue=True)
    except dbus.exceptions.NameExistsException:
        # Only possible with a second Vibe home (VIBE_HOME): the lock is per home.
        log.warning("D-Bus name %s is taken by another Vibe; control from outside is off.", BUS_NAME)
        return None
    except dbus.exceptions.DBusException as e:
        log.warning("D-Bus control off (%s).", e)
        return None

    class Service(dbus.service.Object):  # type: ignore[misc]
        def __init__(self) -> None:
            super().__init__(name, OBJECT_PATH)
            self.bus_name = name   # keeps the name owned

        @dbus.service.method(INTERFACE, in_signature="s", out_signature="s")
        def SetMood(self, mood: str) -> str:
            r = api.set_vibe(str(mood), source="outside")
            if not r.get("ok"):
                raise dbus.exceptions.DBusException(r.get("error", "failed"),
                                                    name=f"{INTERFACE}.Error.UnknownMood")
            return str(r["vibe"])

        @dbus.service.method(INTERFACE, in_signature="", out_signature="b")
        def TogglePause(self) -> bool:
            return bool(api.toggle_pause(source="outside")["paused"])

        @dbus.service.method(INTERFACE, in_signature="", out_signature="s")
        def Status(self) -> str:
            return json.dumps(api.status())

        @dbus.service.method(INTERFACE, in_signature="", out_signature="")
        def Show(self) -> None:
            show()

        @dbus.service.method(INTERFACE, in_signature="", out_signature="")
        def Quit(self) -> None:
            log.info("Quit requested over D-Bus.")
            api.quit_app()

    service = Service()
    log.info("D-Bus control on: %s", BUS_NAME)
    return service


def forward(mood: Optional[str] = None, pause: bool = False, show: bool = False) -> str:
    """Hand a request to the running Vibe. Plain start = Show. Raises BusError."""
    try:
        import dbus
    except ImportError as e:
        raise BusError(str(e)) from e
    try:
        obj = dbus.SessionBus().get_object(BUS_NAME, OBJECT_PATH)
        iface = dbus.Interface(obj, INTERFACE)
        done = []
        if mood:
            done.append(f"mood {iface.SetMood(mood)}")
        if pause:
            done.append("paused" if iface.TogglePause() else "resumed")
        if show or not done:
            iface.Show()
            done.append("shown")
        return ", ".join(done)
    except dbus.exceptions.DBusException as e:
        msg = e.get_dbus_message() or str(e)
        raise BusError(msg) from e
