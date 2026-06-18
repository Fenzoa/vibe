from __future__ import annotations

import ctypes
import logging
import signal
import sys
import threading
import time
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import TYPE_CHECKING, Optional

if TYPE_CHECKING:
    import webview as wv

MODULE_DIR = Path(__file__).parent
LOG_FILE   = MODULE_DIR / "vibe.log"
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s  %(levelname)-8s %(name)s  %(message)s",
    handlers=[
        logging.FileHandler(LOG_FILE, encoding="utf-8"),
        logging.StreamHandler(sys.stdout),
    ],
)
log = logging.getLogger("vibe.main")


# ── Enums ────────────────────────────────────────────────────────────────────

class Vibe(str, Enum):
    FOCUS  = "Focus"
    CHILL  = "Chill"
    HAPPY  = "Happy"
    STRESS = "Stress"
    SLEEP  = "Sleep"

VIBE_COLOURS: dict[str, str] = {
    Vibe.FOCUS:  "a78bfa",
    Vibe.CHILL:  "60a5fa",
    Vibe.HAPPY:  "fbbf24",
    Vibe.STRESS: "f87171",
    Vibe.SLEEP:  "34d399",
}


# ── Shared State ─────────────────────────────────────────────────────────────

@dataclass
class AppState:
    """Single source of truth shared across all module threads."""

    lock: threading.Lock = field(default_factory=threading.Lock)

    # Core
    current_vibe: Vibe = Vibe.FOCUS
    running:      bool = True
    muted:        bool = False

    # Chameleon
    dark_mode:    bool = True
    screen_temp_k: int = 4200
    accent_sync:  bool = True
    taskbar_blur: bool = True

    # Sonic
    music_volume:    float = 0.65
    binaural_volume: float = 0.20
    ambient_volume:  float = 0.40
    binaural_wave:   str   = "alpha"
    infinite_loop:   bool  = True
    current_track:   Optional[str] = None   # ← updated by SonicModule.play_next_track
    skip_requested:  bool  = False          # ← set True by VibeAPI.skip_track

    # Sentinel
    dnd_enabled:       bool      = True
    hide_taskbar:      bool      = True
    kill_on_detect:    bool      = False
    scan_interval_s:   int       = 3
    blocked_processes: list[str] = field(
        default_factory=lambda: [
            "Discord.exe", "Steam.exe", "EpicGamesLauncher.exe",
            "Spotify.exe", "TikTok.exe",
        ]
    )

    # Guardian
    guardian_mode:        str       = "gentle"   # gentle | firm | oath
    guardian_enabled:     bool      = True
    selected_books:       list[str] = field(
        default_factory=lambda: ["East of Eden", "Jane Eyre", "Crime and Punishment"]
    )
    ambient_reminder_min: int = 45

    # Analytics
    session_start:   float = field(default_factory=time.time)
    intercept_count: int   = 0
    oath_count:      int   = 0

    # Bridge event — filled by Sentinel, read by Guardian
    sentinel_intercept_event: threading.Event = field(default_factory=threading.Event)
    last_intercepted:         Optional[str]   = None


# ── Module thread runners ─────────────────────────────────────────────────────

def run_chameleon(state: AppState) -> None:
    try:
        from vibe_chameleon import ChameleonModule  # noqa: PLC0415
        ChameleonModule(state).run()
    except ImportError:
        log.warning("vibe_chameleon.py not found — Chameleon disabled.")
    except Exception:
        log.exception("Chameleon crashed.")


def run_sonic(state: AppState) -> None:
    try:
        from vibe_sonic import SonicModule  # noqa: PLC0415
        SonicModule(state).run()
    except ImportError:
        log.warning("vibe_sonic.py not found — Sonic disabled.")
    except Exception:
        log.exception("Sonic crashed.")


def run_sentinel(
    state: AppState,
    ready: threading.Event,
    registry: dict,
) -> None:
    try:
        from vibe_sentinel import SentinelModule  # noqa: PLC0415
        mod = SentinelModule(state)
        registry["sentinel"] = mod
        ready.set()
        mod.run()
    except ImportError:
        log.warning("vibe_sentinel.py not found — Sentinel disabled.")
        ready.set()
    except Exception:
        log.exception("Sentinel crashed.")
        ready.set()


def run_guardian(
    state: AppState,
    sentinel_ready: threading.Event,
    registry: dict,
) -> None:
    try:
        from vibe_guardian import GuardianModule, register_sentinel_bridge  # noqa: PLC0415
        mod = GuardianModule(state)
        sentinel_ready.wait(timeout=6.0)
        sentinel = registry.get("sentinel")
        if sentinel is not None:
            register_sentinel_bridge(state, sentinel)
            log.info("Sentinel → Guardian bridge wired.")
        mod.run()
    except ImportError:
        log.warning("vibe_guardian.py not found — Guardian disabled.")
    except Exception:
        log.exception("Guardian crashed.")


# ── Health monitor ────────────────────────────────────────────────────────────

def health_monitor(
    state: AppState,
    threads: dict[str, tuple],
    extra:   dict[str, tuple],
) -> None:
    while state.running:
        time.sleep(10)
        for name, (fn, t) in list(threads.items()):
            if not t.is_alive() and state.running:
                log.warning("Thread %s died — restarting.", name)
                args = (state, *extra.get(name, ()))
                nt = threading.Thread(target=fn, args=args, name=name, daemon=True)
                nt.start()
                threads[name] = (fn, nt)


# ── Entry point ───────────────────────────────────────────────────────────────

def main() -> None:
    # Single-instance guard (Windows only)
    try:
        mutex = ctypes.windll.kernel32.CreateMutexW(  # type: ignore[attr-defined]
            None, False, "VibeAppSingleInstance"
        )
        if ctypes.windll.kernel32.GetLastError() == 183:  # type: ignore[attr-defined]
            ctypes.windll.user32.MessageBoxW(  # type: ignore[attr-defined]
                0,
                "Vibe is already running. Check your system tray.",
                "Vibe — Already Running",
                0x30,
            )
            sys.exit(0)
    except Exception:
        pass  # Non-Windows / unit-test environment

    try:
        import webview
    except ImportError:
        log.error("pywebview not installed. Run:  pip install pywebview")
        sys.exit(1)

    from vibe_api import VibeAPI  # noqa: PLC0415

    state    = AppState()
    registry: dict[str, object] = {}
    sentinel_ready = threading.Event()
    api = VibeAPI(state)

    module_defs: list[tuple[str, object, tuple]] = [
        ("Chameleon", run_chameleon, ()),
        ("Sonic",     run_sonic,     ()),
        ("Sentinel",  run_sentinel,  (sentinel_ready, registry)),
        ("Guardian",  run_guardian,  (sentinel_ready, registry)),
    ]

    module_registry: dict[str, tuple] = {}
    for name, fn, extra_args in module_defs:
        t = threading.Thread(
            target=fn,
            args=(state, *extra_args),  # type: ignore[arg-type]
            name=name,
            daemon=True,
        )
        t.start()
        module_registry[name] = (fn, t)
        log.info("Thread started: %s", name)

    extra_map: dict[str, tuple] = {
        "Sentinel": (sentinel_ready, registry),
        "Guardian": (sentinel_ready, registry),
    }
    threading.Thread(
        target=health_monitor,
        args=(state, module_registry, extra_map),
        name="HealthMonitor",
        daemon=True,
    ).start()

    dashboard_path = (MODULE_DIR / "dashboard" / "index.html").resolve()
    if not dashboard_path.exists():
        log.error("dashboard/index.html not found at %s", dashboard_path)
        sys.exit(1)

    window = webview.create_window(  # type: ignore[assignment]
        title="Vibe — Atmospheric Productivity",
        url=dashboard_path.as_uri(),
        js_api=api,
        width=1080,
        height=720,
        min_size=(900, 620),
        resizable=True,
        frameless=False,
        background_color="#09090d",
    )
    assert window is not None, "webview.create_window returned None"

    api.set_window(window)  
   
    def on_closing() -> None:
        log.info("Window closing — shutting down modules.")
        with state.lock:
            state.running = False

    window.events.closing += on_closing  # type: ignore[attr-defined]

    def handle_signal(sig: int, frame: object) -> None:
        log.info("Signal %s received — exiting.", sig)
        with state.lock:
            state.running = False
        window.destroy()  # type: ignore[attr-defined]

    signal.signal(signal.SIGINT,  handle_signal)
    signal.signal(signal.SIGTERM, handle_signal)

    log.info("Launching pywebview window.")
    webview.start(debug=False, gui="edgechromium")   
    log.info("Vibe App exited cleanly.")


if __name__ == "__main__":
    main()