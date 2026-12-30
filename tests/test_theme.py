from vibe.platform import DryRunDesktop
from vibe.services.theme import ThemeModule
from vibe.state import AppState


def test_mood_change_applies_everything_once():
    state, desk = AppState(), DryRunDesktop()
    mod = ThemeModule(state, desk)
    mod.tick()
    mod.tick()
    kinds = [c[0] for c in desk.calls]
    assert sorted(kinds) == ["accent", "browser_tint", "code_tint", "dark", "panel_tint", "temperature", "tint", "wallpaper", "window_tint"]
    assert desk.current["accent"] == "Blue" and desk.current["tint"] == "#5f8bff"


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
    state.current_vibe = "Happy"
    mod.tick()
    assert desk.current["dark"] is False
    assert desk.current["accent"] == "Pink" and desk.current["tint"] == "#ff7eb6"
    assert desk.current["wallpaper"].endswith("goldenhour.jpg")


def test_reapply_resends_settings():
    state, desk = AppState(), DryRunDesktop()
    mod = ThemeModule(state, desk)
    mod.tick()
    n = len(desk.calls)
    state.reapply_requested = True
    mod.tick()
    assert len(desk.calls) == n + 9


def test_mood_extras_reach_the_desktop_and_yours_puts_them_back():
    from vibe.api import VibeAPI

    state, desk = AppState(), DryRunDesktop()
    mod = ThemeModule(state, desk)
    mod.tick()
    assert all(desk.current[k] is None for k in ("icon_theme", "brightness", "theme_family"))
    VibeAPI(state).save_mood({"name": "Night", "colour": "#334455", "icon_theme": "Papirus",
                              "brightness": 0.6, "animations": False, "theme_family": "Mint-L"})
    state.current_vibe = "Night"
    mod.tick()
    assert desk.current["icon_theme"] == "Papirus" and desk.current["brightness"] == 0.6
    assert desk.current["animations"] is False and desk.current["theme_family"] == "Mint-L"
    state.current_vibe = "Focus"
    mod.tick()
    assert desk.current["icon_theme"] is None and desk.current["brightness"] is None


def test_turning_accent_sync_off_restores_users_accent():
    from test_cinnamon import FakeGSettings, make

    gs = FakeGSettings()
    desk = make(gs)
    desk.snapshot()
    state = AppState()
    mod = ThemeModule(state, desk)
    mod.tick()
    assert gs.store["org.cinnamon.desktop.interface gtk-theme"] == "'Mint-Y-Dark-Blue'"
    state.accent_sync = False
    mod.tick()
    assert gs.store["org.cinnamon.desktop.interface gtk-theme"] == "'Mint-Y-Dark-Orange'"
    assert gs.store["org.cinnamon.theme name"] == "'Mint-Y-Dark-Orange'"
