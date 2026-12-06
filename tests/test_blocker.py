import time

from vibe.platform import DryRunDesktop
from vibe.services import blocker
from vibe.services.analytics import AnalyticsDB
from vibe.state import AppState


def test_name_matching_handles_linux_15_char_limit():
    blocked = ["EpicGamesLauncher", "Discord"]
    assert blocker.match_blocked("epicgameslaunch", blocked) == "EpicGamesLauncher"
    assert blocker.match_blocked("discord", blocked) == "Discord"
    assert blocker.match_blocked("epic", blocked) is None


def test_unlocked_apps_are_skipped(monkeypatch, tmp_path):
    seen = []
    monkeypatch.setattr(blocker, "scan_processes",
                        lambda names, kill=False: seen.append(list(names)) or [])
    state = AppState(blocked_processes=["Discord", "steam"])
    state.grant_unlock("discord", minutes=5)
    mod = blocker.BlockerModule(state, DryRunDesktop(), AnalyticsDB(tmp_path / "a.db"))
    mod._tick()
    assert seen == [["steam"]]
    assert state.unlock_count == 1


def test_one_intercept_per_app_and_cooldown(monkeypatch, tmp_path):
    monkeypatch.setattr(blocker, "scan_processes",
                        lambda names, kill=False: [("Discord", 1), ("Discord", 2)])
    state = AppState()
    mod = blocker.BlockerModule(state, DryRunDesktop(), AnalyticsDB(tmp_path / "a.db"))
    mod._tick()
    mod._tick()
    assert state.intercept_count == 1
    assert state.last_intercepted == "Discord"
    assert state.sentinel_intercept_event.is_set()


def test_focus_toggles_reach_the_desktop(tmp_path):
    state = AppState(blocked_processes=[])
    desk = DryRunDesktop()
    mod = blocker.BlockerModule(state, desk, AnalyticsDB(tmp_path / "a.db"))
    mod._tick()
    state.hide_panel = True
    mod._tick()
    assert ("panel_autohide", True) in desk.calls
