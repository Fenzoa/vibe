"""Interface every desktop backend implements.

Services never touch the desktop directly; they call these methods so that
the Cinnamon backend and the dry-run backend are interchangeable.
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Optional


class Desktop(ABC):
    name = "base"
    # Whether begin() keeps a crash-recovery file for this backend.
    crash_safe = True

    # ── save / restore ───────────────────────────────────────────────────────

    @abstractmethod
    def snapshot(self) -> dict[str, Any]:
        """Return the user's current settings for everything this backend changes."""

    def read_current(self) -> dict[str, Any]:
        """Read the same settings as snapshot() without remembering them."""
        return self.snapshot()

    @abstractmethod
    def restore(self, snap: dict[str, Any]) -> None:
        """Put back settings captured by snapshot()."""

    # ── changes ──────────────────────────────────────────────────────────────

    @abstractmethod
    def set_wallpaper(self, image: Path) -> None: ...

    @abstractmethod
    def set_dark_mode(self, dark: bool) -> None: ...

    @abstractmethod
    def set_accent(self, accent: Optional[str]) -> None:
        """accent is a colour name such as 'Purple' or 'Teal'; None restores the user's."""

    def set_tint_colour(self, colour: Optional[str]) -> None:
        """The mood's own #rrggbb for the panel, windows, Brave and VS Code; None uses the theme's accent."""

    def set_panel_tint(self, enabled: bool) -> None:
        """Colour the whole panel, not just its highlights."""

    def set_browser_tint(self, enabled: bool) -> None:
        """Colour Brave's window (needs install.sh --brave)."""

    def set_window_tint(self, enabled: bool) -> None:
        """Colour title bars and the highlights inside apps."""

    def set_code_tint(self, enabled: bool) -> None:
        """Colour VS Code's bars."""

    @abstractmethod
    def set_temperature(self, kelvin: int) -> None:
        """Warm the screen; 6500 means no tint."""

    @abstractmethod
    def set_dnd(self, enabled: bool) -> None: ...

    @abstractmethod
    def set_panel_autohide(self, hidden: bool) -> None: ...

    # ── optional per-mood extras ─────────────────────────────────────────────
    # None means "the user's own value": a backend puts back its original
    # only if Vibe changed it earlier, and otherwise leaves it alone.

    @contextmanager
    def batch(self):
        """Group several changes so the backend can write the theme once."""
        yield

    def set_theme_family(self, family: Optional[str]) -> None:
        """'Mint-Y' or 'Mint-L'."""

    def set_icon_theme(self, name: Optional[str]) -> None: ...

    def set_cursor_theme(self, name: Optional[str]) -> None: ...

    def set_text_scale(self, factor: Optional[float]) -> None: ...

    def set_animations(self, enabled: Optional[bool]) -> None: ...

    def set_event_sounds(self, enabled: Optional[bool]) -> None: ...

    def set_brightness(self, factor: Optional[float]) -> None:
        """Dim the screen to `factor` (0.5 to 1.0) of the user's brightness."""

    def set_workspace_count(self, count: Optional[int]) -> None:
        """Number of workspaces (window tidy adds one); None puts yours back."""
