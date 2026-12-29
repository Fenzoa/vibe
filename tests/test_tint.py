import json
from pathlib import Path

import pytest

from test_cinnamon import FakeGSettings, make
from vibe.platform import tint
from vibe.platform.cinnamon import BRAVE

THEME = "org.cinnamon.theme name"
COLOURS = {"Mint-Y-Dark-Blue": "#0c75de", "Mint-Y-Dark-Red": "#e82127"}


def fake_theme(root: Path, name="Mint-Y-Dark-Blue", colour="#0c75de"):
    (root / name / "gtk-3.0").mkdir(parents=True)
    (root / name / "gtk-3.0/gtk.css").write_text(f"@define-color theme_selected_bg_color {colour};")
    shell = root / name / "cinnamon"
    (shell / "dark-assets").mkdir(parents=True)
    (shell / "cinnamon.css").write_text("stage { color: red; }\n")
    return shell


@pytest.mark.parametrize("accent", ["#0c75de", "#c5a07c", "#ff7139", "#1f9ede", "#8c5dd9", "#ffffff"])
def test_text_stays_readable(accent):
    assert tint.contrast_with_white(tint.darkened(accent)) >= 4.5
    if tint.text_on(accent) == tint.INK:       # contrast of ink on the colour
        assert tint.contrast_with_white(tint.INK) / tint.contrast_with_white(accent) >= 4


def test_menu_highlights_take_the_colour_too():
    css = tint.recolour("a { color: #0C75DE; b: rgba(12, 117, 222, 0.8); }", "#0c75de", "#000080")
    assert css == "a { color: #000080; b: rgba(0, 0, 128, 0.8); }"


def test_saved_moods_get_the_nearest_accent_once(tmp_path):
    from vibe import config
    f = tmp_path / "c.json"
    mine = [{"preset": "Focus", "accent": "Purple"}, {"preset": "Chill", "accent": "Red"}, {"preset": None, "accent": "Teal"}]
    f.write_text(json.dumps({"moods": mine}))
    assert [m["accent"] for m in config.load(f)["moods"]] == ["Blue", "Red", "Teal"]
    f.write_text(json.dumps({"moods": mine, "accents_matched": True}))
    assert config.load(f)["moods"] == mine


def test_panel_theme_is_the_original_plus_a_coloured_panel(tmp_path):
    fake_theme(tmp_path / "sys")
    out = tmp_path / "mine"
    assert tint.build_panel_theme("Mint-Y-Dark-Blue", "#5f8bff", tmp_path / "sys", out) == "Vibe-Mint-Y-Dark-Blue-5f8bff"
    shell = out / "Vibe-Mint-Y-Dark-Blue-5f8bff/cinnamon"
    css = (shell / "cinnamon.css").read_text()
    assert css.startswith("stage { color: red; }") and "background-color: #5f8bff" in css
    assert css.count("{") == css.count("}")
    assert (shell / "dark-assets").is_dir()
    tint.build_panel_theme("Mint-Y-Dark-Blue", "#5f8bff", tmp_path / "sys", out)      # again: no error
    assert tint.build_panel_theme("Nope", None, tmp_path / "sys", out) is None


@pytest.fixture
def brave(tmp_path):
    path, calls = tmp_path / "vibe-theme.json", []
    path.write_text("{}\n")
    return tint.BraveTint(path, find=lambda: ["brave"], spawn=calls.append), path, calls


def desk_with(gs, brave=None):
    return make(gs, brave=brave, panel_theme=lambda b, c: "Vibe-" + b, accent_colour=COLOURS.get)


def test_panel_tint_follows_the_accent_and_goes_back():
    gs = FakeGSettings()
    desk = desk_with(gs)
    snap = desk.snapshot()
    desk.set_panel_tint(True)
    desk.set_accent("Blue")
    assert gs.store[THEME] == "'Vibe-Mint-Y-Dark-Blue'"
    assert gs.store["org.cinnamon.desktop.interface gtk-theme"] == "'Mint-Y-Dark-Blue'"
    desk.set_panel_tint(False)
    assert gs.store[THEME] == "'Mint-Y-Dark-Blue'"
    desk.restore(snap)
    assert gs.store == gs.original


def test_brave_is_coloured_refreshed_and_put_back(brave):
    b, path, calls = brave
    desk = desk_with(FakeGSettings(), b)
    snap = desk.snapshot()
    desk.set_browser_tint(True)
    desk.set_accent("Blue")
    assert json.loads(path.read_text()) == {"BrowserThemeColor": "#0c75de"}
    assert calls[-1] == ["brave", *tint.REFRESH]
    desk.set_tint_colour("#5f8bff")            # the mood's own colour wins
    assert json.loads(path.read_text()) == {"BrowserThemeColor": "#5f8bff"}
    desk.set_browser_tint(False)
    assert json.loads(path.read_text()) == {}
    desk.set_browser_tint(True)
    desk.restore(snap)
    assert json.loads(path.read_text()) == {}


def test_brave_is_put_back_after_a_crash(brave):
    b, path, _ = brave
    snap = desk_with(FakeGSettings(), b).snapshot()
    path.write_text('{"BrowserThemeColor": "#0c75de"}')
    desk_with(FakeGSettings(), b).restore(snap)
    assert json.loads(path.read_text()) == {}


def test_no_setup_means_brave_is_left_alone(tmp_path):
    b = tint.BraveTint(tmp_path / "missing.json", find=lambda: ["brave"], spawn=pytest.fail)
    desk = desk_with(FakeGSettings(), b)
    assert BRAVE not in desk.snapshot()
    desk.set_browser_tint(True)
    desk.set_accent("Blue")
    assert not b.path.exists()


def test_finds_the_open_brave(tmp_path):
    def proc(pid, cmdline):
        (tmp_path / pid).mkdir()
        (tmp_path / pid / "cmdline").write_bytes(cmdline)
    proc("self", b"")
    proc("10", b"python3\0/app/brave/brave\0")
    assert tint.running_brave(tmp_path) is None
    proc("11", b"/app/brave/brave --no-default-browser-check\0")
    assert tint.running_brave(tmp_path) == ["flatpak", "run", "com.brave.Browser"]
