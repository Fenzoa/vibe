"""Full-screen Guardian overlay as a pywebview window (replaces Tkinter)."""
from __future__ import annotations

import logging
import threading
from typing import Any, Callable, Optional

from . import config
from .services.guardian import Session

log = logging.getLogger("vibe.overlay")

Resolver = Callable[[str, str, str], dict[str, Any]]


class OverlayAPI:
    """Exposed to guardian.html as window.pywebview.api."""

    def __init__(self, host: "WebviewOverlay") -> None:
        self._host = host

    def get_session(self) -> Optional[dict[str, Any]]:
        s = self._host._session
        return s.to_js() if s else None

    def resolve(self, outcome: str, typed: str = "") -> dict[str, Any]:
        s = self._host._session
        if s is None or self._host.resolver is None:
            return {"ok": False, "error": "No active session"}
        return self._host.resolver(s.id, outcome, typed or "")


class WebviewOverlay:
    def __init__(self, ui_ready: threading.Event) -> None:
        self.resolver: Optional[Resolver] = None
        self._ui_ready = ui_ready
        self._session: Optional[Session] = None
        self._window: Any = None
        self._allow_close = False
        self._api = OverlayAPI(self)

    def open(self, session: Session) -> None:
        import webview

        if not self._ui_ready.wait(timeout=15):
            raise RuntimeError("UI not ready")
        self._session = session
        self._allow_close = False
        win = webview.create_window(
            "Vibe Guardian",
            url=(config.UI_DIR / "guardian.html").as_uri(),
            js_api=self._api,
            fullscreen=True,
            on_top=True,
            frameless=True,
            focus=True,
            background_color="#000000",
        )
        if win is None:
            raise RuntimeError("create_window returned None")
        # Returning False cancels a close (Alt+F4, window manager) until resolved.
        win.events.closing += lambda: self._allow_close
        self._window = win

    def close(self) -> None:
        win, self._window = self._window, None
        self._session = None
        self._allow_close = True
        if win is not None:
            # usually called from the overlay's own JS call (resolve): see api.destroy_soon
            from .api import destroy_soon

            destroy_soon(win)
