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
    for _ in range(50):
        if win.js:
            break
        state.wait(0.05)
    state.shutdown()
    code = win.js[0]
    assert code.startswith("window.vibeStateUpdate(") and code.endswith(")")
    payload = json.loads(code[len("window.vibeStateUpdate("):-1])
    assert payload["currentTrack"] == "a `${alert(1)}` \\ track"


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
