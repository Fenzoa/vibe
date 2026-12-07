import base64
import hashlib
import stat
import threading
import time
import urllib.parse
import urllib.request

import pytest

from vibe.services.audio import spotify_owns_music
from vibe.services.spotify import auth
from vibe.services.spotify.auth import Token, TokenStore
from vibe.services.spotify.service import SpotifyService
from vibe.services.spotify.webapi import NotConnected, SpotifyClient, SpotifyError, pick_device
from vibe.state import AppState

CID = "0" * 32


# ── auth ────────────────────────────────────────────────────────────────────

def test_pkce_challenge_matches_verifier():
    v, c = auth.make_pkce()
    assert 43 <= len(v) <= 128
    expect = base64.urlsafe_b64encode(hashlib.sha256(v.encode()).digest()).rstrip(b"=").decode()
    assert c == expect


def test_authorize_url_has_pkce_and_loopback_redirect():
    q = dict(urllib.parse.parse_qsl(urllib.parse.urlparse(auth.authorize_url(CID, "ch", "st")).query))
    assert q["redirect_uri"] == "http://127.0.0.1:8888/callback"
    assert q["code_challenge_method"] == "S256" and q["state"] == "st"
    assert "user-modify-playback-state" in q["scope"]


def test_token_store_is_private(tmp_path):
    store = TokenStore(tmp_path / "t.json")
    store.save(Token("a", "r", time.time() + 100))
    assert stat.S_IMODE(store.path.stat().st_mode) == 0o600
    assert store.load().refresh_token == "r"
    store.clear()
    assert store.load() is None


def test_refresh_keeps_old_refresh_token_if_not_rotated():
    t = Token.from_response({"access_token": "new", "expires_in": 3600}, old_refresh="keep")
    assert t.refresh_token == "keep" and not t.expiring()


def test_login_catches_redirect_and_exchanges_code(monkeypatch):
    port = 18888
    monkeypatch.setattr(auth, "REDIRECT_PORT", port)
    monkeypatch.setattr(auth, "REDIRECT_URI", f"http://127.0.0.1:{port}/callback")
    seen = {}

    class Http:
        def post(self, url, data, timeout):
            seen.update(data)
            class R:
                status_code = 200
                def json(self):
                    return {"access_token": "A", "refresh_token": "R", "expires_in": 3600}
            return R()

    def browser(url):
        q = dict(urllib.parse.parse_qsl(urllib.parse.urlparse(url).query))
        def hit():
            time.sleep(0.2)
            urllib.request.urlopen(f"http://127.0.0.1:{port}/callback?code=C0DE&state={q['state']}").read()
        threading.Thread(target=hit).start()

    token = auth.login(CID, open_browser=browser, http=Http(), timeout=5)
    assert token.access_token == "A"
    assert seen["code"] == "C0DE" and seen["grant_type"] == "authorization_code" and seen["code_verifier"]


def test_login_rejects_wrong_state(monkeypatch):
    port = 18889
    monkeypatch.setattr(auth, "REDIRECT_PORT", port)

    def browser(url):
        def hit():
            time.sleep(0.2)
            urllib.request.urlopen(f"http://127.0.0.1:{port}/callback?code=X&state=forged").read()
        threading.Thread(target=hit).start()

    with pytest.raises(auth.AuthError, match="state"):
        auth.login(CID, open_browser=browser, http=None, timeout=5)


# ── web api ─────────────────────────────────────────────────────────────────

class Resp:
    def __init__(self, status, body=None, headers=None):
        self.status_code, self._body, self.headers = status, body, headers or {}
        self.content = b"x" if body is not None else b""
        self.text = str(body)

    def json(self):
        return self._body


class FakeHttp:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []

    def request(self, method, url, **kw):
        self.calls.append((method, url, kw))
        return self.responses.pop(0)

    def post(self, url, data, timeout):
        self.calls.append(("POST-TOKEN", url, data))
        return Resp(200, {"access_token": "fresh", "expires_in": 3600})


def client_with(responses, tmp_path, expires_in=3600):
    store = TokenStore(tmp_path / "t.json")
    store.save(Token("old", "R", time.time() + expires_in))
    return SpotifyClient(CID, store, FakeHttp(responses))


def test_playlists_read_new_items_field_and_paginate(tmp_path):
    page1 = {"items": [{"uri": "spotify:playlist:1", "name": "Deep", "items": {"total": 40},
                        "images": [{"url": "big"}, {"url": "small"}], "owner": {"display_name": "me"}}],
             "next": "https://api.spotify.com/v1/me/playlists?offset=50"}
    page2 = {"items": [{"uri": "spotify:playlist:2", "name": "Old", "tracks": {"total": 7}, "images": []}],
             "next": None}
    c = client_with([Resp(200, page1), Resp(200, page2)], tmp_path)
    pls = c.playlists()
    assert [p["count"] for p in pls] == [40, 7]
    assert pls[0]["image"] == "small"


def test_401_refreshes_once_then_retries(tmp_path):
    c = client_with([Resp(401, {"error": {}}), Resp(200, {"id": "u"})], tmp_path)
    assert c.me() == {"id": "u"}
    assert any(call[0] == "POST-TOKEN" for call in c.http.calls)
    assert c.http.calls[-1][2]["headers"]["Authorization"] == "Bearer fresh"


def test_expired_token_refreshes_before_request(tmp_path):
    c = client_with([Resp(200, {"id": "u"})], tmp_path, expires_in=-10)
    c.me()
    assert c.http.calls[0][0] == "POST-TOKEN"


def test_rate_limit_and_errors(tmp_path):
    c = client_with([Resp(429, {}, {"Retry-After": "7"}), Resp(404, {"error": {"reason": "NO_ACTIVE_DEVICE"}})], tmp_path)
    with pytest.raises(SpotifyError) as e:
        c.me()
    assert e.value.retry_after == 7
    with pytest.raises(SpotifyError) as e:
        c.play("d", "spotify:playlist:1")
    assert e.value.status == 404 and e.value.message == "NO_ACTIVE_DEVICE"


def test_not_connected_without_token(tmp_path):
    c = SpotifyClient(CID, TokenStore(tmp_path / "none.json"), FakeHttp([]))
    with pytest.raises(NotConnected):
        c.me()


def test_pick_device_prefers_this_computer():
    devs = [{"id": "phone", "type": "Smartphone", "is_active": True},
            {"id": "other", "type": "Computer", "name": "laptop2"},
            {"id": "me", "type": "Computer", "name": "Mint-Box"}]
    assert pick_device(devs, "mint-box")["id"] == "me"
    assert pick_device(devs[:2], "mint-box")["id"] == "phone"
    assert pick_device([], "x") is None


# ── service ─────────────────────────────────────────────────────────────────

class FakeClient:
    def __init__(self, devices=None):
        self.client_id = CID
        self.connected = True
        self.calls = []
        self._devices = devices if devices is not None else [{"id": "dev", "type": "Computer", "name": "host"}]

    def __getattr__(self, name):
        def rec(*a, **kw):
            self.calls.append((name, a, kw))
            return {"display_name": "Sam"} if name == "me" else None
        return rec

    def devices(self):
        return self._devices

    def set_token(self, t):
        self.connected = True

    def disconnect(self):
        self.connected = False


class FakeMpris:
    def __init__(self):
        self.launched = 0
        self.asked = []

    @staticmethod
    def player_for_device(name):
        from vibe.services.spotify.mpris import player_for_device
        return player_for_device(name)

    def running(self, player="spotify"):
        return True

    def launch(self):
        self.launched += 1
        return True

    def now_playing(self, player="spotify"):
        self.asked.append(player)
        return {"title": "Song", "artist": "Band", "album": "", "art": None, "playing": True, "source": "spotify"}


def make(state=None, client=None):
    state = state or AppState(spotify_client_id=CID)
    client = client or FakeClient()
    svc = SpotifyService(state, client_factory=lambda cid: client, mpris_mod=FakeMpris(), hostname="host")
    return state, client, svc


def names(client):
    return [c[0] for c in client.calls]


def test_mood_with_playlist_starts_it_with_shuffle_and_volume():
    state, client, svc = make()
    state.mood_playlists = {"Focus": {"uri": "spotify:playlist:F", "name": "Deep"}}
    state.music_volume = 0.4
    svc.tick()
    assert ("play", ("dev",), {"context_uri": "spotify:playlist:F"}) in client.calls
    assert ("shuffle", (True, "dev"), {}) in client.calls
    assert ("volume", (40, "dev"), {}) in client.calls
    assert state.spotify_active and state.spotify_user == "Sam"
    svc.tick()
    assert state.current_track == "Song — Band"
    assert names(client).count("play") == 1  # not restarted every tick


def test_switching_to_unmapped_mood_pauses_and_hands_back():
    state, client, svc = make()
    state.mood_playlists = {"Focus": {"uri": "spotify:playlist:F", "name": "Deep"}}
    svc.tick()
    state.current_vibe = "Chill"
    svc.tick()
    assert names(client)[-1] == "pause"
    assert not state.spotify_active


def test_mute_pauses_and_unmute_resumes_volume_follows_fader():
    state, client, svc = make()
    state.mood_playlists = {"Focus": {"uri": "spotify:playlist:F", "name": "Deep"}}
    svc.tick()
    state.muted = True
    svc.tick(); svc.tick()
    assert names(client).count("pause") == 1
    state.muted = False
    state.music_volume = 0.9
    svc.tick()
    assert ("play", ("dev",), {}) in client.calls
    assert ("volume", (90, "dev"), {}) in client.calls


def test_skip_goes_to_next_track():
    state, client, svc = make()
    state.mood_playlists = {"Focus": {"uri": "spotify:playlist:F", "name": "Deep"}}
    svc.tick()
    state.skip_requested = True
    svc.tick()
    assert "next" in names(client) and not state.skip_requested


def test_no_device_launches_spotify_then_gives_up_cleanly(monkeypatch):
    from vibe.services.spotify import service as svc_mod
    monkeypatch.setattr(svc_mod, "DEVICE_WAIT_S", 0.1)
    state, client, svc = make(client=FakeClient(devices=[]))
    svc._mpris.running = lambda player="spotify": False
    state.mood_playlists = {"Focus": {"uri": "spotify:playlist:F", "name": "Deep"}}
    svc.tick()
    assert svc._mpris.launched == 1
    assert not state.spotify_active and state.spotify_status == "Spotify app not open"


def test_status_without_setup_or_login():
    state, client, svc = make(state=AppState())
    svc.tick()
    assert state.spotify_status == "not set up"
    state.spotify_client_id = CID
    client.connected = False
    svc.tick()
    assert state.spotify_status == "not connected"


def test_api_error_404_resets_device():
    state, client, svc = make()
    svc._on_api_error(SpotifyError(404, "NO_ACTIVE_DEVICE"))
    assert svc.device_id is None and state.spotify_status == "Spotify app not open"


def test_local_music_yields_to_spotify():
    s = AppState(spotify_client_id=CID)
    s.mood_playlists = {"Focus": {"uri": "spotify:playlist:F", "name": "x"}}
    s.spotify_status = "connected"
    assert spotify_owns_music(s, "Focus")
    assert not spotify_owns_music(s, "Chill")
    s.spotify_status = "Spotify app not open"
    assert not spotify_owns_music(s, "Focus")  # fall back to local music


def test_local_music_waits_for_spotify_at_startup_and_can_be_switched_off():
    from vibe.services.audio import local_music_allowed
    s = AppState(spotify_client_id=CID)  # status starts as "starting"
    s.mood_playlists = {"Focus": {"uri": "spotify:playlist:F", "name": "x"}}
    assert not local_music_allowed(s, "Focus")
    s.spotify_status = "not connected"
    assert local_music_allowed(s, "Focus")
    s.local_music = False
    assert not local_music_allowed(s, "Chill")


def test_chosen_device_is_used_and_never_replaced():
    tui = {"id": "tui", "type": "Computer", "name": "spotatui"}
    local = {"id": "dev", "type": "Computer", "name": "host"}
    state, client, svc = make(client=FakeClient(devices=[local, tui]))
    state.spotify_device = "spotatui"
    state.mood_playlists = {"Focus": {"uri": "spotify:playlist:F", "name": "Deep"}}
    svc.tick()
    assert svc.device_id == "tui"
    svc.tick()
    assert svc._mpris.asked[-1] == "spotatui"  # now playing read from spotatui


def test_chosen_device_missing_does_not_fall_back_or_launch():
    state, client, svc = make(client=FakeClient(devices=[{"id": "dev", "type": "Computer", "name": "host"}]))
    state.spotify_device = "spotatui"
    state.mood_playlists = {"Focus": {"uri": "spotify:playlist:F", "name": "Deep"}}
    svc.tick()
    assert "play" not in names(client)
    assert svc._mpris.launched == 0
    assert state.spotify_status == "spotatui is not running"
    assert not state.spotify_active


def test_mpris_player_names():
    from vibe.services.spotify.mpris import player_for_device
    assert player_for_device("") == "spotify"
    assert player_for_device("spotatui") == "spotatui"
    assert player_for_device("Living Room TV") == "spotify"


# ── regressions from the first live test ─────────────────────────────────────

def test_player_command_with_non_json_200_body_is_fine(tmp_path):
    bad = Resp(200, None); bad.content = b"x1"; bad.json = lambda: (_ for _ in ()).throw(ValueError("Extra data"))
    c = client_with([bad], tmp_path)
    assert c.play("dev", "spotify:playlist:1") is None


def test_transient_502_is_retried_once(tmp_path, monkeypatch):
    from vibe.services.spotify import webapi
    monkeypatch.setattr(webapi, "RETRY_DELAY_S", 0)
    c = client_with([Resp(503, {"error": {"message": "Turnstile Unavailable"}}), Resp(200, {"id": "u"})], tmp_path)
    assert c.me() == {"id": "u"}


def test_local_app_preferred_over_stale_other_device(monkeypatch):
    from vibe.services.spotify import service as svc_mod
    monkeypatch.setattr(svc_mod, "DEVICE_WAIT_S", 5)
    stale = {"id": "tui", "type": "Computer", "name": "spotatui", "is_active": True}
    local = {"id": "dev", "type": "Computer", "name": "host"}
    client = FakeClient(devices=[stale])
    state, client, svc = make(client=client)
    svc._mpris.running = lambda player="spotify": False

    def launch():
        client._devices = [stale, local]  # the desktop app registers itself
        return True

    svc._mpris.launch = launch
    state.mood_playlists = {"Focus": {"uri": "spotify:playlist:F", "name": "Deep"}}
    svc.tick()
    assert svc.device_id == "dev"


def test_failure_after_play_does_not_restart_playlist():
    state, client, svc = make()
    state.mood_playlists = {"Focus": {"uri": "spotify:playlist:F", "name": "Deep"}}

    def boom(*a, **k):
        raise SpotifyError(500, "volume broke")

    client.volume = boom
    svc.safe_tick()
    svc.backoff_until = 0  # make the second tick really run
    svc.safe_tick()
    assert names(client).count("play") == 1


def test_pause_with_nothing_playing_asks_once_and_never_starts_music():
    """Spotify answers 403 to a pause when nothing plays; Vibe used to ask
    again every 30 s, and resuming must not start music that wasn't playing."""
    from vibe.services.spotify.webapi import SpotifyError

    state, client, svc = make()
    state.mood_playlists = {"Focus": {"uri": "spotify:playlist:F", "name": "Deep"}}
    svc.tick()
    client.calls.clear()
    tries = []

    def refuse(*a, **kw):
        tries.append(a)
        raise SpotifyError(403, "Player command failed: Restriction violated")

    client.pause = refuse
    state.set_paused(True)
    svc.tick(); svc.tick(); svc.tick()
    assert len(tries) == 1 and "refused" not in state.spotify_status
    state.set_paused(False)
    svc.tick()
    assert "play" not in names(client)
