from __future__ import annotations

import logging
import os
import shutil

from .base import Desktop
from .dryrun import DryRunDesktop

log = logging.getLogger("vibe.platform")


def is_cinnamon() -> bool:
    return "cinnamon" in os.environ.get("XDG_CURRENT_DESKTOP", "").lower()


def get_desktop(dry_run: bool) -> Desktop:
    if dry_run:
        return DryRunDesktop()
    if is_cinnamon() and shutil.which("gsettings"):
        from .cinnamon import CinnamonDesktop

        return CinnamonDesktop()
    log.warning("Not a Cinnamon session (XDG_CURRENT_DESKTOP=%r); desktop changes are off.",
                os.environ.get("XDG_CURRENT_DESKTOP"))
    return DryRunDesktop()


__all__ = ["Desktop", "DryRunDesktop", "get_desktop", "is_cinnamon"]
