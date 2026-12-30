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
    api.add_watch("  Telegram ")
    saved = config.load()
    assert saved["guardian_mode"] == "firm"
    assert "Telegram" in saved["blocked_processes"]


def test_no_exe_suffix_added():
    api = VibeAPI(AppState())
    assert api.add_watch("slack")["name"] == "slack"
    assert "slack" in api.get_state()["blockedProcesses"]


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


# ── watch lists ──────────────────────────────────────────────────────────────

def test_a_mood_can_have_its_own_watch_list_and_go_back():
    st = AppState(blocked_processes=["steam"], blocked_sites=["youtube"])
    api = VibeAPI(st)
    assert not api.add_watch("slack", "app", "Focus")["ok"]      # still on the shared list
    assert api.set_own_watch("Focus", True)["ok"]
    assert st.watch_lists() == (["steam"], ["youtube"])          # starts as a copy
    assert api.add_watch("https://www.reddit.com/r/linux", "site", "Focus")["name"] == "reddit"
    assert api.remove_watch("steam", "app", "Focus")["ok"]
    assert st.watch_lists() == ([], ["youtube", "reddit"])       # empty is not "shared"
    assert st.blocked_processes == ["steam"] and st.blocked_sites == ["youtube"]
    st.current_vibe = "Chill"
    assert st.watch_lists() == (["steam"], ["youtube"])

    again = AppState()
    again.apply_settings(config.load())
    again.current_vibe = "Focus"
    assert again.watch_lists() == ([], ["youtube", "reddit"])

    assert api.set_own_watch("Focus", False)["ok"]
    st.current_vibe = "Focus"
    assert st.watch_lists() == (["steam"], ["youtube"])


def test_watch_edits_are_checked():
    api = VibeAPI(AppState())
    assert not api.add_watch(" ")["ok"]
    assert not api.add_watch("x", "folder")["ok"]
    assert not api.add_watch("x", "app", "Party")["ok"]
    assert not api.set_own_watch("Party", True)["ok"]
    api.add_watch("YouTube", "site")
    api.add_watch("youtube.com", "site")
    assert api.get_state()["blockedSites"] == ["YouTube"]


def test_editing_a_mood_keeps_its_watch_list():
    st = AppState(blocked_sites=["youtube"])
    api = VibeAPI(st)
    api.set_own_watch("Focus", True)
    api.save_mood({"warmth": 4000, "silence": True}, "Focus")
    m = st.moods.get("Focus")
    assert m.watch_sites == ["youtube"] and m.silence


def test_silence_allow_list_is_saved():
    api = VibeAPI(AppState())
    api.add_silence_allow("vlc")
    api.add_silence_allow("VLC")
    assert config.load()["silence_allow"] == ["vlc"]
    api.remove_silence_allow("vlc")
    assert config.load()["silence_allow"] == []


def test_deleting_break_mood_resets_pomo_break_mood():
    st = AppState()
    api = VibeAPI(st)
    st.pomo_break_mood = "Chill"
    assert api.delete_mood("Chill")["ok"]
    assert st.pomo_break_mood != "Chill" and st.moods.has(st.pomo_break_mood)


def test_hidden_add_form_is_actually_hidden_in_css():
    css = (config.UI_DIR / "vibe.css").read_text()
    assert ".add[hidden] { display: none; }" in css
