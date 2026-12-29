import sys

import numpy as np

from vibe.services.beat import HOP, RATE, BeatDetector, BeatModule, music_playing
from vibe.state import AppState


def feed(sound):
    det, hits = BeatDetector(), []
    for i in range(0, len(sound) - HOP, HOP):
        if det.feed(sound[i:i + HOP].astype(np.float32)):
            hits.append(i / RATE)
    return hits


def song(seconds=10, bpm=120):
    t = np.arange(int(seconds * RATE)) / RATE
    out = 0.1 * np.sin(2 * np.pi * 200 * t) + 0.02 * np.random.default_rng(1).normal(size=len(t))
    since = t % (60 / bpm)
    return out + 0.5 * np.exp(-since * 18) * np.sin(2 * np.pi * 60 * since)


def test_finds_the_kicks_of_a_120_bpm_song():
    hits = feed(song())
    assert 16 <= len(hits) <= 20
    gaps = np.diff(hits)
    assert np.all(np.abs(gaps - 0.5) < 0.08)


def test_a_steady_tone_or_silence_has_no_beat():
    t = np.arange(8 * RATE) / RATE
    assert feed(0.4 * np.sin(2 * np.pi * 200 * t)) == []
    assert feed(np.zeros(8 * RATE)) == []


def test_only_listens_while_music_plays_and_the_tab_shows():
    st = AppState()
    mod = BeatModule(st, on_beat=lambda s: None)
    assert not mod.wanted()
    st.session_tab, st.current_track = True, "song"
    assert mod.wanted()
    for name, value in [("muted", True), ("paused", True), ("window_shown", False),
                        ("beat_enabled", False), ("session_tab", False)]:
        old = getattr(st, name)
        setattr(st, name, value)
        assert not mod.wanted(), name
        setattr(st, name, old)
    st.spotify_active, st.now_playing = True, {"playing": False}
    assert not music_playing(st)
    st.now_playing = {"playing": True}
    assert music_playing(st)


def test_reads_the_stream_and_reports_beats(tmp_path):
    raw = tmp_path / "song.raw"
    raw.write_bytes((song(4) * 20000).astype("<i2").tobytes())
    st = AppState()
    st.session_tab, st.current_track = True, "song"
    beats = []

    def hit(strength):
        beats.append(strength)
        st.session_tab = False      # stop after the first one

    code = f"import sys,time;sys.stdout.buffer.write(open({str(raw)!r},'rb').read());sys.stdout.flush();time.sleep(30)"
    BeatModule(st, hit, command=[sys.executable, "-c", code]).listen()
    assert len(beats) == 1 and 0 < beats[0] <= 1
