import json

import pytest

from vibe.services import silence
from vibe.services.silence import Silencer, SilenceModule
from vibe.state import AppState


class Pactl:
    """A sound server that remembers mutes per key, as the real one does."""

    def __init__(self):
        self.streams, self.clients, self.memory, self.calls = {}, {}, {}, []

    def play(self, index, name, key=None, role="", pid=None):
        key = key or f"sink-input-by-application-name:{name}"
        self.streams[index] = {"index": index, "client": str(1000 + index), "mute": self.memory.get(key, False),
                               "properties": {"application.name": name, "media.role": role,
                                              "module-stream-restore.id": key}}
        self.clients[index] = {"index": 1000 + index, "properties": {"application.process.id": str(pid or index)}}

    def stop(self, index):
        del self.streams[index], self.clients[index]

    def muted(self, index):
        return self.streams[index]["mute"]

    def __call__(self, args):
        if args[0] == "set-sink-input-mute":
            self.calls.append(args)
            s = self.streams.get(int(args[1]))
            if s is None:
                raise OSError("No such entity")
            s["mute"] = self.memory[s["properties"]["module-stream-restore.id"]] = args[2] == "1"
            return ""
        return json.dumps(list((self.streams if args[-1] == "sink-inputs" else self.clients).values()))


@pytest.fixture
def pa():
    return Pactl()


def test_mutes_others_and_gives_them_back(pa):
    pa.play(1, "Brave")
    pa.play(2, "Spotify")
    pa.play(3, "python3", pid=77)
    pa.play(4, "VLC media player")
    pa.play(5, "Zoom", role="phone")
    pa.play(6, "libcanberra", role="event")
    s = Silencer(pa, own_pid=77)
    s.update(True, ["vlc"])
    assert [i for i in pa.streams if pa.muted(i)] == [1]
    assert json.loads(silence.silence_file().read_text())["keys"]
    s.update(False)
    assert not pa.muted(1) and not s.busy and not silence.silence_file().exists()


def test_your_own_mute_and_unmute_are_respected(pa):
    pa.play(1, "Brave")
    pa.play(2, "Totem")
    pa.streams[2]["mute"] = True          # you muted it before
    s = Silencer(pa, own_pid=0)
    s.update(True)
    pa.streams[1]["mute"] = False         # you turned it back on during the mood
    s.update(True)
    assert not pa.muted(1)
    s.update(False)
    assert pa.muted(2) and not pa.muted(1)


def test_a_stream_that_ended_muted_is_unmuted_when_the_app_plays_again(pa):
    pa.play(1, "Brave")
    s = Silencer(pa, own_pid=0)
    s.update(True)
    pa.stop(1)
    s.update(False)
    assert s.busy and silence.silence_file().exists()
    pa.play(9, "Brave")
    assert pa.muted(9)                    # the server remembered
    s.update(False)
    assert not pa.muted(9) and not s.busy


def test_a_track_change_while_silent_stays_silent_and_is_given_back(pa):
    pa.play(1, "Brave")
    s = Silencer(pa, own_pid=0)
    s.update(True)
    pa.stop(1)
    pa.play(2, "Brave")
    s.update(True)
    assert pa.muted(2)
    s.update(False)
    assert not pa.muted(2) and not s.busy


def test_an_allowed_app_sharing_the_remembered_mute_is_heard(pa):
    pa.play(1, "Rhythmbox", key="by-media-role:music")
    s = Silencer(pa, own_pid=0)
    s.update(True)
    pa.stop(1)
    pa.play(2, "Spotify", key="by-media-role:music")
    s.update(True)
    assert not pa.muted(2)


def test_allowing_an_app_while_silent_unmutes_it(pa):
    pa.play(1, "Brave")
    s = Silencer(pa, own_pid=0)
    s.update(True)
    s.update(True, ["brave"])
    assert not pa.muted(1) and not s.busy


def test_a_stream_that_vanishes_before_the_mute_leaves_no_debt(pa):
    pa.play(1, "Brave")
    listing = pa(["-f", "json", "list", "sink-inputs"])
    pa.streams.clear()
    s = Silencer(lambda a: listing if a[-1] == "sink-inputs" else pa(a), own_pid=0)
    s.update(True)
    assert not s.busy and not silence.silence_file().exists()


def test_recover_after_a_crash(pa):
    assert not silence.recover(pa)
    pa.play(1, "Brave")
    Silencer(pa, own_pid=0).update(True)   # ... and the process dies here
    assert pa.muted(1)
    assert silence.recover(pa)
    assert not pa.muted(1) and not silence.silence_file().exists()


def test_the_mood_and_pause_decide(pa):
    state = AppState()
    mod = SilenceModule(state, Silencer(pa, own_pid=0))
    assert not mod.wanted()
    state.moods.update("Focus", {"silence": True})
    assert mod.wanted()
    state.set_paused(True)
    assert not mod.wanted()


def test_quitting_gives_the_sound_back(pa):
    import threading
    import time

    pa.play(1, "Brave")
    state = AppState()
    state.moods.update("Focus", {"silence": True})
    t = threading.Thread(target=SilenceModule(state, Silencer(pa, own_pid=0)).run)
    t.start()
    for _ in range(100):
        if pa.muted(1):
            break
        time.sleep(0.02)
    assert pa.muted(1)
    state.shutdown()
    t.join(5)
    assert not t.is_alive() and not pa.muted(1)


def test_no_sound_server_is_not_a_crash():
    def broken(_args):
        raise OSError("connection refused")

    mod = SilenceModule(AppState(), Silencer(broken))
    mod.tick(True)
    assert not silence.recover(broken)


def test_dry_run_never_mutes(monkeypatch):
    seen = []
    monkeypatch.setattr(silence, "run_pactl", lambda a: seen.append(a) or "[]")
    silence.dry_runner(["set-sink-input-mute", "1", "1"])
    assert seen == []
