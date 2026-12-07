import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")


@pytest.fixture(autouse=True)
def isolated_dirs(tmp_path, monkeypatch):
    """Point every config/data/state path at a temp dir."""
    from vibe import config

    for name, sub in [("CONFIG_DIR", "config"), ("DATA_DIR", "data"), ("STATE_DIR", "state"), ("CACHE_DIR", "cache")]:
        monkeypatch.setattr(config, name, tmp_path / sub)
    monkeypatch.setattr(config, "CONFIG_FILE", tmp_path / "config" / "config.json")
    monkeypatch.setattr(config, "DB_FILE", tmp_path / "data" / "analytics.db")
    monkeypatch.setattr(config, "LOG_FILE", tmp_path / "state" / "vibe.log")
    monkeypatch.setattr(config, "LOCK_FILE", tmp_path / "state" / "vibe.lock")
    config.ensure_dirs()
    yield


@pytest.fixture(autouse=True, scope="session")
def home_untouched():
    """Fail loudly if any test writes to the real XDG folders."""
    real = [Path.home() / ".config" / "vibe", Path.home() / ".local" / "share" / "vibe",
            Path.home() / ".local" / "state" / "vibe"]
    before = {p: p.exists() for p in real}
    yield
    for p in real:
        assert p.exists() == before[p], f"test suite touched {p}"
