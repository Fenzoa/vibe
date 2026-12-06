from __future__ import annotations

from .base import Desktop
from .dryrun import DryRunDesktop


def get_desktop(dry_run: bool) -> Desktop:
    if dry_run:
        return DryRunDesktop()
    # The Cinnamon backend arrives in phase 2; until then every run is a dry run.
    return DryRunDesktop()


__all__ = ["Desktop", "DryRunDesktop", "get_desktop"]
