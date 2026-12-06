from vibe.platform import DryRunDesktop
from vibe.services.theme import ThemeModule
from vibe.state import AppState, Vibe


def test_mood_change_applies_everything_once():
    state, desk = AppState(), DryRunDesktop()
    mod = ThemeModule(state, desk)
    mod.tick()
    mod.tick()
    kinds = [c[0] for c in desk.calls]
    assert sorted(kinds) == ["accent", "dark", "temperature", "wallpaper"]
    assert desk.current["accent"] == "Purple"


def test_dashboard_toggles_take_effect():
    state, desk = AppState(), DryRunDesktop()
    mod = ThemeModule(state, desk)
    mod.tick()
    state.dark_mode = False
    state.screen_temp_k = 3000
    mod.tick()
    assert desk.current["dark"] is False
    assert desk.current["temperature"] == 3000


def test_switching_mood_resets_mood_defaults():
    state, desk = AppState(), DryRunDesktop()
    mod = ThemeModule(state, desk)
    mod.tick()
    state.current_vibe = Vibe.HAPPY
    mod.tick()
    assert desk.current["dark"] is False
    assert desk.current["accent"] == "Sand"
    assert desk.current["wallpaper"].endswith("goldenhour.jpg")


def test_reapply_resends_settings():
    state, desk = AppState(), DryRunDesktop()
    mod = ThemeModule(state, desk)
    mod.tick()
    n = len(desk.calls)
    state.reapply_requested = True
    mod.tick()
    assert len(desk.calls) == n + 4
