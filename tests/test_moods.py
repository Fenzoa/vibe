import re

import pytest

from vibe import config
from vibe.api import VibeAPI
from vibe.moods import BUILTINS, MAX_MOODS, MoodError, MoodRegistry, derive_palette, from_dict
from vibe.platform import DryRunDesktop
from vibe.services.theme import ThemeModule
from vibe.state import AppState


def new(name="Deep Work", colour="#22aa88", **kw):
    return {"name": name, "colour": colour, **kw}


# ── migration + persistence ─────────────────────────────────────────────────

def test_old_config_without_moods_gets_the_builtins():
    s = AppState()
    s.apply_settings({"current_vibe": "Chill", "mood_playlists": {"Focus": {"uri": "spotify:x", "name": "x"}}})
    assert s.moods.names() == list(BUILTINS)
    assert s.current_vibe == "Chill"
    assert s.mood_playlists == {"Focus": {"uri": "spotify:x", "name": "x"}}


def test_custom_moods_round_trip():
    s = AppState()
    s.moods.add(new(shape="sleep", wave="theta", warmth=3000))
    s.current_vibe = "Deep Work"
    s.save()
    t = AppState()
    t.apply_settings(config.load())
    assert t.moods.names()[-1] == "Deep Work"
    m = t.current_mood()
    assert (m.name, m.shape, m.wave, m.warmth) == ("Deep Work", "sleep", "theta", 3000)


def test_unknown_current_mood_falls_back_to_first():
    s = AppState()
    s.apply_settings({"moods": [new("A"), new("B", "#111111")], "current_vibe": "Focus"})
    assert s.moods.names() == ["A", "B"]
    assert s.current_vibe == "A"


def test_broken_saved_moods_are_skipped_and_empty_list_restores_builtins():
    s = AppState()
    s.apply_settings({"moods": [new("Ok"), {"name": "", "colour": "#000000"}, new("ok"), "junk"]})
    assert s.moods.names() == ["Ok"]
    s.apply_settings({"moods": []})
    assert s.moods.names() == list(BUILTINS)


def test_playlists_of_missing_moods_are_dropped():
    s = AppState()
    s.apply_settings({"moods": [new("A")], "mood_playlists": {"A": {"uri": "spotify:a", "name": "a"},
                                                             "Focus": {"uri": "spotify:f", "name": "f"}}})
    assert list(s.mood_playlists) == ["A"]


# ── validation ──────────────────────────────────────────────────────────────

@pytest.mark.parametrize("bad", [
    {"name": "", "colour": "#000000"},
    {"name": "!!!", "colour": "#000000"},
    {"name": "X", "colour": "red"},
    new(shape="dragon"),
    new(wave="gamma"),
    new(accent="Chartreuse"),
    new(tidy="explode"),
    new(dark="yes"),
    new(colour="#ffd23f"),   # the Guardian's yellow
    new(colour="#e8d230"),
])
def test_bad_mood_data_is_refused(bad):
    with pytest.raises(MoodError):
        from_dict(bad)


def test_builtin_and_swatch_colours_are_allowed():
    import re as _re
    js = (config.UI_DIR / "vibe.js").read_text()
    swatches = _re.search(r"const SWATCHES = \[(.*?)\]", js).group(1)
    for c in _re.findall(r"#[0-9a-f]{6}", swatches) + [m.colour for m in BUILTINS.values()]:
        from_dict(new(colour=c))


def test_values_are_clamped_and_cleaned():
    m = from_dict(new("  Very   long mood name indeed  ", warmth=99999, brightness=0.1,
                      wallpaper="../../etc/passwd.jpg", icon_theme="../x",
                      watch_apps=["Discord", " discord ", "", "Steam"]))
    assert m.name == "Very long mood n"
    assert m.warmth == 6500 and m.brightness == 0.5
    assert m.wallpaper == "passwd.jpg"
    assert m.icon_theme is None
    assert m.watch_apps == ["Discord", "Steam"]


def test_palette_derivation_keeps_hue_and_contrast():
    p = derive_palette("#22aa88")
    assert all(re.match(r"^#[0-9a-f]{6}$", v) for v in p.values())
    lum = lambda h: sum(int(h[i:i + 2], 16) for i in (1, 3, 5))  # noqa: E731
    assert lum(p["p"]) > lum(p["c"]) > lum(p["sub"]) > lum(p["ink"])
    grey = derive_palette("#808080")
    assert len({grey["p"][1:3], grey["p"][3:5], grey["p"][5:7]}) == 1


def test_builtins_keep_their_hand_tuned_palette_until_recoloured():
    r = MoodRegistry()
    assert r.get("Focus").palette()["p"] == "#d9e3ff"
    r.update("Focus", {"colour": "#ff0000"})
    assert r.get("Focus").palette()["p"] != "#d9e3ff"


# ── registry rules ──────────────────────────────────────────────────────────

def test_add_refuses_duplicates_and_too_many():
    r = MoodRegistry()
    with pytest.raises(MoodError):
        r.add(new("focus"))
    with pytest.raises(MoodError):
        r.add(new("Deep-Work")); r.add(new("deep work"))  # same slug  # noqa: E702
    while len(r.names()) < MAX_MOODS:
        r.add(new(f"M{len(r.names())}"))
    with pytest.raises(MoodError):
        r.add(new("One more"))


def test_last_mood_cannot_be_removed():
    r = MoodRegistry()
    for n in list(BUILTINS)[1:]:
        r.remove(n)
    with pytest.raises(MoodError):
        r.remove("Focus")


def test_reset_restores_preset_but_keeps_name():
    r = MoodRegistry()
    r.update("Chill", {"name": "Lounge", "warmth": 3000, "colour": "#000000"})
    m = r.reset("Lounge")
    assert m.name == "Lounge" and m.warmth == 5000 and m.colour == "#33c29a"
    r.add(new("Mine"))
    with pytest.raises(MoodError):
        r.reset("Mine")


def test_readers_get_copies():
    r = MoodRegistry()
    r.get("Focus").warmth = 1
    r.all()[0].name = "Hacked"
    assert r.get("Focus").warmth == 4200


# ── API ─────────────────────────────────────────────────────────────────────

def test_set_vibe_checks_the_registry():
    api = VibeAPI(AppState())
    assert not api.set_vibe("Party")["ok"]
    assert api.save_mood(new("Party"))["ok"]
    assert api.set_vibe("Party")["ok"]
    assert config.load()["current_vibe"] == "Party"


def test_rename_moves_current_mood_playlist_and_history():
    state = AppState()
    api = VibeAPI(state)
    db = api._db()
    db.start_session("Focus")
    db.close()
    api.set_mood_playlist("Focus", "spotify:playlist:F", "Deep")
    r = api.save_mood({"name": "Work"}, "Focus")
    assert r["ok"] and r["mood"]["name"] == "Work"
    assert state.current_vibe == "Work"
    assert state.mood_playlists == {"Work": {"uri": "spotify:playlist:F", "name": "Deep"}}
    db = api._db()
    try:
        assert {r["vibe"] for r in db.weekly_summary()} == {"Work"}
    finally:
        db.close()
    ranked = [x["vibe"] for x in api.get_history()["ranking"]]
    assert "Work" in ranked and "Focus" not in ranked


def test_rename_onto_another_mood_is_refused():
    api = VibeAPI(AppState())
    assert not api.save_mood({"name": "chill"}, "Focus")["ok"]


def test_deleting_current_mood_switches_first():
    state = AppState()
    api = VibeAPI(state)
    state.current_vibe = "Sleep"
    r = api.delete_mood("Sleep")
    assert r["ok"] and state.current_vibe == "Stress"
    state.current_vibe = "Focus"
    assert api.delete_mood("Focus")["current"] == "Chill"


def test_state_push_carries_moods_with_palettes():
    api = VibeAPI(AppState())
    snap = api.get_state()
    focus = snap["moods"][0]
    assert focus["name"] == "Focus" and focus["c"] == "#5f8bff" and focus["ink"] == "#141a33"
    assert focus["wpUrl"].startswith("file://") and focus["wpName"] == "Rainy Library"


def test_import_wallpaper_copies_into_vibe_folder(tmp_path):
    api = VibeAPI(AppState())
    src = tmp_path / "Sunset_Beach.png"
    src.write_bytes(b"png")
    r = api._import_wallpaper(src)
    assert r["ok"] and r["name"] == "Sunset Beach"
    assert r["wallpaper"].startswith(str(config.DATA_DIR))
    other = tmp_path / "other" / "Sunset_Beach.png"
    other.parent.mkdir()
    other.write_bytes(b"different")
    assert api._import_wallpaper(other)["wallpaper"].endswith("Sunset_Beach-1.png")
    assert not api._import_wallpaper(tmp_path / "x.gif")["ok"]


def test_editing_the_current_mood_reapplies_its_look():
    state, desk = AppState(), DryRunDesktop()
    mod = ThemeModule(state, desk)
    mod.tick()
    VibeAPI(state).save_mood({"warmth": 3300, "accent": "Teal"}, "Focus")
    mod.tick()
    assert desk.current["temperature"] == 3300 and desk.current["accent"] == "Teal"


def test_every_api_call_in_the_ui_exists():
    js = (config.UI_DIR / "vibe.js").read_text()
    called = set(re.findall(r'api\("([a-z_]+)"', js))
    assert called, "no api calls found"
    missing = [n for n in called if not callable(getattr(VibeAPI, n, None))]
    assert missing == []


def test_installed_themes_scan(tmp_path):
    from vibe.platform.cinnamon import installed_themes

    def theme(name, index=None, cursors=False):
        d = tmp_path / name
        d.mkdir()
        if index is not None:
            (d / "index.theme").write_text(index)
        if cursors:
            (d / "cursors").mkdir()

    theme("Papirus", "[Icon Theme]\nName=Papirus\nDirectories=16x16/apps\n")
    theme("Bibata", "[Icon Theme]\nName=Bibata\n", cursors=True)
    theme("hicolor", "[Icon Theme]\nDirectories=16x16/apps\n")
    theme("Secret", "[Icon Theme]\nHidden=true\nDirectories=a\n")
    theme("Empty")
    found = installed_themes([tmp_path, tmp_path / "missing"])
    assert found == {"icons": ["Papirus"], "cursors": ["Bibata"]}
