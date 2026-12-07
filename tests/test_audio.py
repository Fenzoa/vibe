import numpy as np
import pytest

pytest.importorskip("pygame")
from vibe.services.audio import BINAURAL_BEATS, ambient_for, synthesise_binaural


@pytest.mark.parametrize("wave", list(BINAURAL_BEATS))
def test_binaural_loop_has_no_dip_and_joins_cleanly(wave):
    a = synthesise_binaural(beat_hz=BINAURAL_BEATS[wave]).astype(float)
    rms = lambda x: np.sqrt((x ** 2).mean())
    middle = rms(a[44_100:44_100 + 2_205])
    assert rms(a[-2_205:]) > 0.9 * middle
    assert rms(a[:2_205]) > 0.9 * middle
    # The sample after the last one (the loop start) continues the waveform:
    # the step across the seam is no bigger than a normal step.
    step = np.abs(np.diff(a, axis=0)).max()
    assert np.abs(a[0] - a[-1]).max() <= step + 1


def test_ambient_prefers_named_file(tmp_path):
    for n in ("a.mp3", "b.mp3", "focus.ogg", "notes.txt"):
        (tmp_path / n).write_bytes(b"")
    assert ambient_for("Focus", tmp_path).name == "focus.ogg"
    assert ambient_for("Chill", tmp_path).suffix in {".mp3", ".ogg"}


def test_ambient_shipped_files_cover_every_mood():
    for vibe in ("Focus", "Chill", "Happy", "Stress", "Sleep"):
        assert ambient_for(vibe) is not None


def test_switching_local_music_off_stops_it():
    import threading
    import time

    from vibe.services.audio import SonicModule
    from vibe.state import AppState, Vibe

    s = AppState(current_vibe=Vibe.CHILL)
    s.spotify_status = "not set up"
    m = SonicModule(s)
    t = threading.Thread(target=m.run, daemon=True)
    t.start()
    try:
        for _ in range(60):
            if m.music_ch is not None and m.music_ch.get_busy():
                break
            time.sleep(0.1)
        assert m.music_ch.get_busy()
        s.local_music = False
        time.sleep(1.5)
        assert not m.music_ch.get_busy()
    finally:
        s.shutdown()
        t.join(5)
