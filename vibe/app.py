"""Entry point: python -m vibe [--dry-run] [--debug]."""
from __future__ import annotations

import argparse
import fcntl
import logging
import os
import signal
import sys
import threading
import time
from typing import Any, Callable, Optional

from . import config
from .platform import Desktop, get_desktop
from .platform import restore as desktop_restore
from .state import AppState

log = logging.getLogger("vibe.app")

SHUTDOWN_TIMEOUT_S = 8.0

# Set once the pywebview GUI loop is running; extra windows wait for it.
UI_READY = threading.Event()


def setup_logging(debug: bool) -> None:
    config.ensure_dirs()
    logging.basicConfig(
        level=logging.DEBUG if debug else logging.INFO,
        format="%(asctime)s  %(levelname)-8s %(name)s  %(message)s",
        handlers=[
            logging.FileHandler(config.LOG_FILE, encoding="utf-8"),
            logging.StreamHandler(sys.stdout),
        ],
    )


def name_the_app() -> None:
    """Call the windows "vibe". The panel matches a window to the menu entry
    (and its icon) by this name; without it GTK uses the script's, __main__.py.
    Must run before anything starts GTK."""
    try:
        import gi

        gi.require_version("Gdk", "3.0")
        from gi.repository import Gdk, GLib
    except (ImportError, ValueError) as e:
        log.warning("Window name not set (%s).", e)
        return
    GLib.set_prgname("vibe")
    GLib.set_application_name("Vibe")
    Gdk.set_program_class("vibe")


def acquire_single_instance_lock() -> Optional[Any]:
    """Return an open lock file, or None if another Vibe is already running."""
    fh = open(config.LOCK_FILE, "w")
    try:
        fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        fh.close()
        return None
    return fh  # keep it open for the life of the process


# ── services ────────────────────────────────────────────────────────────────

def run_theme(state: AppState, desktop: Desktop) -> None:
    from .services.theme import ThemeModule

    ThemeModule(state, desktop).run()


def run_audio(state: AppState, desktop: Desktop) -> None:
    try:
        from .services.audio import SonicModule
    except ImportError as e:
        log.warning("Audio disabled (%s).", e)
        return
    SonicModule(state).run()


def run_blocker(state: AppState, desktop: Desktop, windows: Any = None) -> None:
    from .services.blocker import BlockerModule

    BlockerModule(state, desktop, windows=windows, ready=UI_READY).run()


def run_guardian(state: AppState, desktop: Desktop, windows: Any = None) -> None:
    from .overlay import WebviewOverlay
    from .services.guardian import GuardianModule

    overlay = WebviewOverlay(UI_READY)
    guardian = GuardianModule(state, overlay, windows=windows)
    overlay.resolver = guardian.resolve
    guardian.run()


def run_activity(state: AppState, desktop: Desktop) -> None:
    from .services.activity import ActivityModule

    ActivityModule(state).run()


SERVICES: dict[str, Callable[[AppState, Desktop], None]] = {
    "Theme": run_theme,
    "Audio": run_audio,
    "Blocker": run_blocker,
    "Guardian": run_guardian,
    "Activity": run_activity,
}


def _guarded(name: str, fn: Callable[[AppState, Desktop], None],
             state: AppState, desktop: Desktop) -> None:
    try:
        fn(state, desktop)
    except Exception:
        log.exception("%s crashed.", name)


def start_service(name: str, state: AppState, desktop: Desktop) -> threading.Thread:
    t = threading.Thread(
        target=_guarded, args=(name, SERVICES[name], state, desktop), name=name, daemon=True
    )
    t.start()
    log.info("Service started: %s", name)
    return t


def health_monitor(state: AppState, desktop: Desktop,
                   threads: dict[str, threading.Thread], disabled: set[str]) -> None:
    """Restart a service that crashed. Services that exit on purpose (missing
    dependency) mark themselves disabled by returning within the first second."""
    while not state.wait(10):
        for name, t in list(threads.items()):
            if name in disabled or t.is_alive() or not state.running:
                continue
            log.warning("%s stopped unexpectedly; restarting.", name)
            threads[name] = start_service(name, state, desktop)


# ── main ────────────────────────────────────────────────────────────────────

def parse_args(argv: Optional[list[str]] = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(prog="vibe", description="Mood-driven focus environment.")
    p.add_argument("--dry-run", action="store_true",
                   help="run everything but leave the desktop untouched")
    p.add_argument("--debug", action="store_true", help="verbose log + web inspector")
    p.add_argument("--test-guardian", metavar="APP", nargs="?", const="TestApp",
                   help="open the Guardian overlay for a fake app a few seconds after start")
    p.add_argument("--mood", metavar="NAME", help="switch to this mood (starts Vibe if needed)")
    p.add_argument("--pause", action="store_true", help="pause or resume the running Vibe")
    p.add_argument("--show", action="store_true", help="bring the Vibe window to the front")
    p.add_argument("--remove-shortcuts", action="store_true",
                   help="remove Vibe's global shortcuts from Cinnamon, then exit")
    p.add_argument("--restore", action="store_true",
                   help="put back desktop settings left behind by a crash, then exit")
    return p.parse_args(argv)


def main(argv: Optional[list[str]] = None) -> None:
    args = parse_args(argv)
    setup_logging(args.debug)

    if args.remove_shortcuts:
        from .services.shortcuts import Shortcuts

        n = Shortcuts().remove()
        print(f"Removed {n} Vibe shortcuts." if n else "No Vibe shortcuts to remove.")
        return

    lock = acquire_single_instance_lock()
    if lock is None:
        if args.restore:
            print("Vibe is running; quit it first.", file=sys.stderr)
            sys.exit(1)
        from .services.bus import BusError, forward

        try:
            print(f"Vibe is already running: {forward(args.mood, args.pause, args.show)}.")
        except BusError as e:
            print(f"Vibe is already running, but it didn't answer: {e}", file=sys.stderr)
            sys.exit(1)
        sys.exit(0)

    if args.restore:
        desktop = get_desktop(args.dry_run)
        from .services import silence

        done = desktop_restore.recover(desktop)
        if not args.dry_run:
            done = silence.recover() or done
        print("Desktop settings restored." if done else "Nothing to restore.")
        return

    try:
        name_the_app()
        import webview
    except ImportError:
        log.error("pywebview is not installed. Run: pip install -r requirements.txt")
        sys.exit(1)

    from .api import VibeAPI

    from .services.spotify.service import SpotifyService

    state = AppState()
    state.apply_settings(config.load())
    if args.mood:
        name = next((n for n in state.moods.names() if n.lower() == args.mood.lower()), None)
        if name:
            state.current_vibe, state.mood_source = name, "outside"
        else:
            log.warning("No mood called %r; starting in %s.", args.mood, state.current_vibe)
    if args.pause:
        state.set_paused(True)
    spotify = SpotifyService(state)
    SERVICES["Spotify"] = lambda st, _desk: spotify.run()
    from .services.hooks import HooksModule

    hooks = HooksModule(state, dry_run=args.dry_run)
    SERVICES["Hooks"] = lambda st, _desk: hooks.run()
    desktop = get_desktop(args.dry_run)
    log.info("Desktop backend: %s", desktop.name)
    original = desktop_restore.begin(desktop)
    from .platform.windows import get_windows
    from .services.flow import FlowModule

    windows = get_windows(desktop.name)
    SERVICES["Blocker"] = lambda st, desk: run_blocker(st, desk, windows)
    SERVICES["Guardian"] = lambda st, desk: run_guardian(st, desk, windows)
    flow = FlowModule(state, desktop, windows=windows, ready=UI_READY)
    SERVICES["Flow"] = lambda st, _desk: flow.run()

    from .services.silence import SilenceModule

    silence = SilenceModule(state, dry_run=args.dry_run)
    SERVICES["Silence"] = lambda st, _desk: silence.run()

    from .services.beat import BeatModule

    beat = BeatModule(state)
    SERVICES["Beat"] = lambda st, _desk: beat.run()

    threads: dict[str, threading.Thread] = {}
    for name in SERVICES:
        threads[name] = start_service(name, state, desktop)

    # A service that returned straight away (e.g. no tkinter) is disabled, not crashed.
    state.wait(1.0)
    disabled = {n for n, t in threads.items() if not t.is_alive()}
    threading.Thread(target=health_monitor, args=(state, desktop, threads, disabled),
                     name="HealthMonitor", daemon=True).start()

    index = config.UI_DIR / "index.html"
    from .services import shortcuts

    keys = shortcuts.Shortcuts(shortcuts.dry_runner if args.dry_run else shortcuts.run_gsettings)
    if state.shortcuts_enabled:
        # the moods or the folder may have changed since last time
        threading.Thread(target=shortcuts.sync, args=(state, keys), name="Shortcuts", daemon=True).start()
    api = VibeAPI(state, spotify, desktop=desktop, original=original, hooks=hooks, shortcuts=keys)
    if state.shortcuts_enabled:
        api._shortcut_moods = state.moods.names()  # synced above; only a mood edit re-syncs
    window = webview.create_window(
        title="Vibe",
        url=index.as_uri(),
        js_api=api,
        width=1080,
        height=720,
        min_size=(900, 620),
        background_color="#09090d",
    )
    assert window is not None
    api._attach(window)
    api._flow = flow
    flow.api = api
    from .services import bus

    bus_service = bus.serve(api, show=api._show_window)  # noqa: F841 (kept alive for the run)

    from .services import notify, tray as tray_mod

    tray = tray_mod.Tray(state, api)
    api._tray = tray

    def mascot_icon() -> str:
        if not tray._symbols:
            tray._symbols = tray_mod.logo_symbols()
        return str(tray_mod.icon_file(state.current_mood(), state.paused, tray._symbols))

    api._notifier = notify.Notifier(state, flash=tray.flash, icon_for=mascot_icon, dry_run=args.dry_run)

    def on_closing() -> Optional[bool]:
        # With the panel icon on, closing the window hides it; Vibe keeps running.
        if state.running and state.tray_enabled and tray.icon is not None:
            api._hide_window()
            return False
        state.shutdown()
        return None

    window.events.closing += on_closing

    def handle_signal(sig: int, _frame: object) -> None:
        log.info("Signal %s received; exiting.", sig)
        state.shutdown()
        try:
            window.destroy()
        except Exception:
            pass

    signal.signal(signal.SIGINT, handle_signal)
    signal.signal(signal.SIGTERM, handle_signal)

    def on_ui_ready() -> None:
        UI_READY.set()
        beat.on_beat = api._beat
        api._start_push_loop()
        if state.tray_enabled:
            api._start_tray()
        if args.test_guardian:
            def fire() -> None:
                if not state.wait(3):
                    with state.lock:
                        state.last_intercepted = args.test_guardian
                    state.sentinel_intercept_event.set()
            threading.Thread(target=fire, daemon=True).start()

    log.info("Opening window.")
    try:
        webview.start(on_ui_ready, gui="gtk", debug=args.debug)
    finally:
        shutdown(state, desktop, original, threads, before_restore=flow.release)
        quit_summary(api)
    exit_now()


def quit_summary(api: Any) -> None:
    """Today's minutes per mood, after the desktop (and the user's DND) is back."""
    from .services.notify import summary_text

    n = getattr(api, "_notifier", None)
    if n is None or not n.enabled("summary"):
        return
    try:
        text = summary_text(api.get_history(1))
        if text:
            n.send("summary", "Vibe: today", text, dnd=False)
    except Exception:
        log.exception("Quit summary failed.")


def exit_now() -> None:
    """End the process once everything is put back. A thread that is still
    waiting (a pywebview call into a closed window, a stuck network request)
    would otherwise keep Python from exiting, with no window left to quit."""
    stray = [t.name for t in threading.enumerate()
             if t is not threading.main_thread() and not t.daemon and t.is_alive()]
    if stray:
        log.warning("Exiting with threads still running: %s", ", ".join(stray))
    logging.shutdown()
    sys.stdout.flush()
    sys.stderr.flush()
    os._exit(0)


def shutdown(state: AppState, desktop: Desktop, original: dict[str, Any],
             threads: dict[str, threading.Thread],
             before_restore: Optional[Callable[[], None]] = None) -> None:
    state.shutdown()
    deadline = time.monotonic() + SHUTDOWN_TIMEOUT_S
    for name, t in threads.items():
        t.join(timeout=max(0.1, deadline - time.monotonic()))
        if t.is_alive():
            log.warning("%s did not stop in time.", name)
    if before_restore is not None:
        try:
            before_restore()   # windows back (tidy) before the workspace count is restored
        except Exception:
            log.exception("Putting windows back failed.")
    try:
        desktop_restore.end(desktop, original)
        log.info("Desktop settings restored.")
    except Exception:
        log.exception("Restoring desktop settings failed; run `python -m vibe --restore`.")
    state.save()
    log.info("Vibe exited.")


if __name__ == "__main__":
    main()
