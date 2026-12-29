import json

from vibe import config
from vibe.api import VibeAPI
from vibe.state import AppState


class FakeWindow:
    def __init__(self):
        self.js = []

    def evaluate_js(self, code):
        self.js.append(code)


def test_setters_persist():
    api = VibeAPI(AppState())
    api.set_guardian_mode("firm")
    api.add_blocked_process("  Telegram ")
    saved = config.load()
    assert saved["guardian_mode"] == "firm"
    assert "Telegram" in saved["blocked_processes"]


def test_no_exe_suffix_added():
    api = VibeAPI(AppState())
    assert "slack" in api.add_blocked_process("slack")["processes"]


def test_push_calls_the_function_the_dashboard_defines():
    html = (config.UI_DIR / "index.html").read_text()
    assert '<script src="vibe.js"></script>' in html
    assert "window.vibeStateUpdate = " in (config.UI_DIR / "vibe.js").read_text()

    state = AppState()
    state.current_track = "a `${alert(1)}` \\ track"
    api = VibeAPI(state)
    win = FakeWindow()
    api._attach(win)
    api._start_push_loop()
    for _ in range(200):   # the first push also makes the wallpaper previews
        if win.js:
            break
        state.wait(0.05)
    state.shutdown()
    code = win.js[0]
    assert code.startswith("window.vibeStateUpdate(") and code.endswith(")")
    payload = json.loads(code[len("window.vibeStateUpdate("):-1])
    assert payload["currentTrack"] == "a `${alert(1)}` \\ track"
    # kana and other non-ASCII text arrive escaped, so the script's character
    # count equals its byte count (pywebview/WebKit truncated it otherwise)
    assert code.isascii()
    assert payload["moods"][0]["kana"] == "フォーカス"


def test_internal_objects_hidden_from_js():
    api = VibeAPI(AppState())
    public = [n for n in vars(api) if not n.startswith("_")]
    assert public == []


def test_spotify_client_id_validation_and_playlist_mapping():
    api = VibeAPI(AppState())
    assert not api.spotify_set_client_id("nope")["ok"]
    assert api.spotify_set_client_id("f" * 32)["ok"]
    assert api.set_mood_playlist("Focus", "spotify:playlist:abc", "Deep")["ok"]
    assert not api.set_mood_playlist("Focus", "https://evil", "x")["ok"]
    assert not api.set_mood_playlist("Party", "spotify:playlist:abc")["ok"]
    saved = config.load()
    assert saved["spotify_client_id"] == "f" * 32
    assert saved["mood_playlists"] == {"Focus": {"uri": "spotify:playlist:abc", "name": "Deep"}}
    api.set_mood_playlist("Focus", "")
    assert config.load()["mood_playlists"] == {}
    snap = api.get_state()["spotify"]
    assert snap["setUp"] and snap["moodPlaylists"] == {}


def test_every_call_the_dashboard_makes_exists():
    import re

    js = (config.UI_DIR / "vibe.js").read_text()
    called = set(re.findall(r'api\("([a-z_]+)"', js))
    assert called, "no API calls found"
    missing = sorted(n for n in called if not callable(getattr(VibeAPI, n, None)) or n.startswith("_"))
    assert missing == []


def test_quit_destroys_window_only_after_the_call_returns():
    """A window destroyed inside its own JS call hung the process (2026-12-07)."""
    import threading

    destroyed = threading.Event()

    class Win:
        def destroy(self):
            destroyed.set()

    state = AppState()
    api = VibeAPI(state)
    api._attach(Win())
    assert api.quit_app()["ok"]
    assert not destroyed.is_set()          # still there while pywebview answers the call
    assert destroyed.wait(2)
    assert state.running is False


def test_overlay_close_is_deferred_too():
    import threading

    from vibe.overlay import WebviewOverlay

    destroyed = threading.Event()

    class Win:
        def destroy(self):
            destroyed.set()

    ov = WebviewOverlay(threading.Event())
    ov._window = Win()
    ov.close()
    assert not destroyed.is_set() and ov._window is None
    assert destroyed.wait(2)


def test_ui_calls_never_destroy_a_window_directly():
    import inspect

    from vibe import api, overlay

    for mod in (api, overlay):
        src = inspect.getsource(mod).replace("            window.destroy()", "")  # destroy_soon's own body
        assert ".destroy()" not in src, f"{mod.__name__} destroys a window inside a JS call"


def test_dashboard_globals_dont_clash_with_pywebview():
    """pywebview wraps every evaluate_js in a script that declares `var value`
    and `var keys` globally; a top-level let/const of the same name in vibe.js
    makes every state push fail with "duplicate variable"."""
    import inspect
    import re

    import webview.window

    wrapper = inspect.getsource(webview.window.Window.evaluate_js)
    theirs = set(re.findall(r"\bvar (\w+)", wrapper))
    assert {"value", "keys"} <= theirs
    js = (config.UI_DIR / "vibe.js").read_text()
    ours = set(re.findall(r"^(?:let|const|class) (\w+)", js, re.M))
    ours |= {n for decl in re.findall(r"^(?:let|const) ([\w ,=]+?);", js, re.M) for n in re.findall(r"(\w+)\s*(?:=|,|$)", decl)}
    assert not ours & theirs, ours & theirs
