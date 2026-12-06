"""Crash-safe save/restore of the user's desktop settings.

begin() writes the snapshot to disk *before* Vibe changes anything. A clean
exit calls end(), which restores and deletes the file. If Vibe crashes or is
killed, the file stays, and the next begin() (or `vibe --restore`) puts the
original settings back first.
"""
from __future__ import annotations

import json
import logging
import os
from pathlib import Path
from typing import Any, Optional

from .. import config
from .base import Desktop

log = logging.getLogger("vibe.platform.restore")


def restore_file() -> Path:
    return config.STATE_DIR / "restore.json"


def _write(path: Path, backend: str, snap: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps({"backend": backend, "settings": snap}, indent=2))
    os.replace(tmp, path)


def _read(path: Path) -> Optional[dict[str, Any]]:
    try:
        data = json.loads(path.read_text())
    except FileNotFoundError:
        return None
    except (OSError, ValueError) as e:
        log.error("Restore file %s is unreadable: %s", path, e)
        return None
    return data if isinstance(data, dict) else None


def recover(desktop: Desktop) -> bool:
    """Restore settings left behind by a run that did not exit cleanly."""
    path = restore_file()
    data = _read(path)
    if data is None:
        return False
    if data.get("backend") != desktop.name:
        log.info("Restore file is for backend %r; not applying it to %r.",
                 data.get("backend"), desktop.name)
        return False
    log.warning("Previous run did not exit cleanly; restoring your desktop settings.")
    desktop.restore(data.get("settings", {}))
    path.unlink(missing_ok=True)
    return True


def begin(desktop: Desktop) -> dict[str, Any]:
    if not desktop.crash_safe:
        return desktop.snapshot()
    recover(desktop)
    snap = desktop.snapshot()
    _write(restore_file(), desktop.name, snap)
    return snap


def end(desktop: Desktop, snap: dict[str, Any]) -> None:
    desktop.restore(snap)  # raises if anything failed: keep the file then
    restore_file().unlink(missing_ok=True)
