import json

import pytest

from test_cinnamon import FakeGSettings, make
from vibe.platform import tint, tint_gtk, vscode
from vibe.platform.cinnamon import CODE

GTK = "org.cinnamon.desktop.interface gtk-theme"


def fake_theme(root, name="Mint-Y-Dark-Blue"):
    base = root / name
    for part, files in {"gtk-3.0": ("gtk.css", "gtk-dark.css"), "gtk-4.0": ("gtk.css",), "gtk-2.0": ("gtkrc",),
                        "libadwaita-1.5": ("defaults-dark.css", "base.css"), "cinnamon": ("cinnamon.css",)}.items():
        (base / part).mkdir(parents=True)
        for f in files:
            (base / part / f).write_text("@define-color theme_selected_bg_color #0c75de;\n@define-color wm_bg #222226;\n")
    (base / "gtk-3.0/assets").mkdir()


def test_app_theme_is_the_original_recoloured_with_coloured_bars(tmp_path):
    fake_theme(tmp_path / "sys")
    out = tmp_path / "mine"
    for _ in range(2):                         # twice: no error
        assert tint_gtk.build_gtk_theme("Mint-Y-Dark-Blue", "#5F8BFF", tmp_path / "sys", out) == "Vibe-Mint-Y-Dark-Blue-5f8bff"
    mine = out / "Vibe-Mint-Y-Dark-Blue-5f8bff"
    for f in ("gtk-3.0/gtk.css", "gtk-3.0/gtk-dark.css", "gtk-4.0/gtk.css", "libadwaita-1.5/defaults-dark.css"):
        css = (mine / f).read_text()
        assert "#0c75de" not in css and "#5f8bff" in css and "%" not in css.replace("50%", "").replace("65%", "")
        assert css.count("{") == css.count("}")
    assert (mine / "gtk-3.0/assets").is_symlink() and (mine / "libadwaita-1.5/base.css").is_symlink()
    assert "#0c75de" in (tmp_path / "sys/Mint-Y-Dark-Blue/gtk-3.0/gtk.css").read_text()      # Mint's own untouched
    assert not (mine / "cinnamon").exists()
    assert tint_gtk.build_gtk_theme("Nope", None, tmp_path / "sys", out) is None


@pytest.mark.parametrize("c", ["#5f8bff", "#ff6a3d", "#33c29a", "#9a7bff", "#ff7eb6", "#ffffff", "#101010"])
def test_text_on_every_bar_reads(c):
    def ratio(a, b):
        x, y = sorted((tint.contrast_with_white(a), tint.contrast_with_white(b)))
        return y / x
    s = tint_gtk._shades("", c)
    assert ratio(s["fg"], s["c"]) >= 4 and ratio(s["back_fg"], s["back"]) >= 4


def test_windows_follow_the_mood_and_go_back():
    gs = FakeGSettings()
    desk = make(gs, app_theme=lambda b, c: f"Vibe-{b}-{c[1:]}")
    snap = desk.snapshot()
    desk.set_tint_colour("#5f8bff")
    desk.set_window_tint(True)
    desk.set_accent("Blue")
    assert gs.store[GTK] == "'Vibe-Mint-Y-Dark-Blue-5f8bff'"
    assert gs.store["org.cinnamon.theme name"] == "'Mint-Y-Dark-Blue'"       # the panel has its own switch
    desk.set_window_tint(False)
    assert gs.store[GTK] == "'Mint-Y-Dark-Blue'"
    desk.set_window_tint(True)
    desk.restore(snap)
    assert gs.store == gs.original


FILES = {
    "missing": None,
    "empty": "",
    "bare": "{}",
    "one line": '{"a": 1}',
    "no newline": '{\n    "a": {"/^curl http://x$/": true}\n}',
    "comments": '// mine\n{\n  "a": "http://x", // {not} a "brace"\n  /* b, */\n  "b": [1, 2,],\n}\n',
    "own colours last": '{\n  "a": 1,\n  "workbench.colorCustomizations": {\n    // mine\n    "titleBar.activeBackground": "#111111",\n    "editor.background": "#000000",\n  }\n}\n',
    "own colours first": '{\n  "workbench.colorCustomizations": { "editor.background": "#000000" },\n  "a": 1\n}\n',
}


@pytest.mark.parametrize("before", FILES.values(), ids=FILES.keys())
def test_vscode_colours_go_in_and_out_without_a_trace(tmp_path, before):
    path = tmp_path / "settings.json"
    if before is not None:
        path.write_text(before)
    code = vscode.CodeTint(path)
    desk = make(FakeGSettings(), code=code)
    snap = desk.snapshot()
    desk.set_code_tint(True)
    for c in ("#5f8bff", "#ff6a3d"):
        desk.set_tint_colour(c)
        now = vscode.parse(path.read_text())
        assert now[vscode.KEY]["titleBar.activeBackground"] == c
    old = vscode.parse(before) if before else {}
    assert {k: v for k, v in now.items() if k != vscode.KEY} == {k: v for k, v in old.items() if k != vscode.KEY}
    assert now[vscode.KEY].get("editor.background") == old.get(vscode.KEY, {}).get("editor.background")
    make(FakeGSettings(), code=code).restore(snap)           # as after a crash
    if before and before != "{}" and before != '{"a": 1}':
        assert path.read_text() == before
    assert vscode.parse(path.read_text()) == old


def test_vscode_keeps_what_the_user_changes_meanwhile(tmp_path):
    path = tmp_path / "settings.json"
    path.write_text('{\n    "a": 1\n}\n')
    code = vscode.CodeTint(path)
    code.set_colour("#5f8bff")
    s = json.loads(path.read_text())
    s["b"] = 2
    s[vscode.KEY]["editor.background"] = "#000000"
    path.write_text(json.dumps(s))
    code.set_colour("#ff6a3d")
    code.restore("")
    assert json.loads(path.read_text()) == {"a": 1, "b": 2, vscode.KEY: {"editor.background": "#000000"}}


def test_broken_vscode_settings_are_left_alone(tmp_path):
    path = tmp_path / "settings.json"
    path.write_text('{ "a": ')
    desk = make(FakeGSettings(), code=vscode.CodeTint(path))
    assert CODE not in desk.snapshot()
    desk.set_code_tint(True)
    desk.set_accent("Blue")
    assert path.read_text() == '{ "a": '


def test_no_vscode_means_nothing_is_written(tmp_path):
    code = vscode.CodeTint(tmp_path / "Code/User/settings.json")
    assert not code.ready()
    assert CODE not in make(FakeGSettings(), code=code).snapshot()


def test_vscode_handles_bom_and_keeps_inline_comment_on_its_line(tmp_path):
    path = tmp_path / "settings.json"
    before = '\ufeff{\n  "a": 1 // keep on a\n}\n'
    path.write_text(before, encoding="utf-8")
    code = vscode.CodeTint(path)
    code.set_colour("#5f8bff")
    written = path.read_text(encoding="utf-8")
    assert '"a": 1, // keep on a\n' in written
    assert vscode.parse(written)[vscode.KEY]["titleBar.activeBackground"] == "#5f8bff"
    code.restore("")
    assert vscode.parse(path.read_text(encoding="utf-8")) == {"a": 1}


def test_vscode_ready_checks_symlink_target_parent(tmp_path):
    import os

    ro = tmp_path / "ro"
    ro.mkdir()
    real = ro / "settings.json"
    real.write_text("{}")
    link = tmp_path / "link.json"
    link.symlink_to(real)
    ro.chmod(0o555)
    try:
        assert not vscode.CodeTint(link).ready() or os.geteuid() == 0
    finally:
        ro.chmod(0o755)
