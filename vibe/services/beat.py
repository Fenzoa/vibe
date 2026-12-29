"""Beat: tells the dashboard when the music hits, so the mascot can dance.

It listens to what the speakers play (the output's monitor source, never the
microphone) through `parec`. Nothing is stored: each block of sound becomes
one loudness number for the bass and is dropped. It only runs while music
plays and the Session tab can be seen, and Sound has a switch for it.
"""
from __future__ import annotations

import logging
import os
import select
import shutil
import subprocess
import time
from collections import deque
from typing import Any, Callable, Optional

import numpy as np

log = logging.getLogger("vibe.beat")

RATE = 8000
HOP = 256                       # 32 ms
WINDOW = 1024
BASS_HZ = (40.0, 150.0)         # below the 200 Hz tone Vibe plays itself
MIN_GAP_S = 0.28                # at most ~210 beats a minute
FLOOR = 1e-4                    # quieter than this is silence
IDLE_POLL_S = 0.7
QUIET_RESTART_S = 20.0          # the default output may have changed
PAREC = ["parec", "--device=@DEFAULT_MONITOR@", "--format=s16le", f"--rate={RATE}", "--channels=1",
         "--latency-msec=30", "--client-name=Vibe", "--stream-name=Beat (speaker output only)"]


class BeatDetector:
    """Feed it HOP samples at a time; returns a strength (0-1] on a beat, else 0."""

    def __init__(self) -> None:
        self.buf = np.zeros(WINDOW, dtype=np.float32)
        self.shape = np.hanning(WINDOW).astype(np.float32)
        freqs = np.fft.rfftfreq(WINDOW, 1 / RATE)
        self.band = (freqs >= BASS_HZ[0]) & (freqs <= BASS_HZ[1])
        self.past: deque[float] = deque(maxlen=int(1.4 * RATE / HOP))
        self.since = 0.0
        self.level = 0.0

    def feed(self, hop: np.ndarray) -> float:
        self.buf = np.concatenate([self.buf[len(hop):], hop])
        spec = np.abs(np.fft.rfft(self.buf * self.shape))[self.band] / WINDOW
        level = float(np.sqrt(np.mean(spec ** 2)))
        before, self.level = self.level, level
        self.since += len(hop) / RATE
        mean = sum(self.past) / len(self.past) if self.past else 0.0
        warm = len(self.past) >= 12
        self.past.append(level)
        if not warm or level < FLOOR or self.since < MIN_GAP_S:
            return 0.0
        if level < 1.35 * mean or level < 1.08 * before:
            return 0.0
        self.since = 0.0
        return min(1.0, max(0.3, (level / max(mean, FLOOR) - 1) / 2))


def music_playing(state: Any) -> bool:
    if state.silent:
        return False
    if state.spotify_active:
        return bool((state.now_playing or {}).get("playing"))
    return bool(state.local_music and state.current_track)


class BeatModule:
    def __init__(self, state: Any, on_beat: Optional[Callable[[float], None]] = None,
                 command: Optional[list[str]] = None) -> None:
        self.state = state
        self.on_beat = on_beat          # set by app.main once the window exists
        self.command = command or PAREC

    def wanted(self) -> bool:
        st = self.state
        return bool(st.running and st.beat_enabled and st.session_tab and st.window_shown
                    and self.on_beat is not None and music_playing(st))

    def run(self) -> None:
        if shutil.which(self.command[0]) is None:
            log.info("No %s; the mascot won't follow the music.", self.command[0])
            return
        log.info("Beat service started.")
        while self.state.running:
            if self.wanted():
                self.listen()
            if self.state.wait(IDLE_POLL_S):
                break
        log.info("Beat service stopped.")

    def listen(self) -> None:
        """Follow the beat until it isn't wanted any more or the stream ends."""
        proc = subprocess.Popen(self.command, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        assert proc.stdout is not None
        fd = proc.stdout.fileno()
        log.info("Listening for the beat.")
        det, data, heard = BeatDetector(), b"", time.monotonic()
        size = HOP * 2
        try:
            while self.wanted():
                if select.select([fd], [], [], 0.5)[0]:
                    chunk = os.read(fd, 65536)
                    if not chunk:
                        self.state.wait(3)      # don't restart a failing parec in a tight loop
                        return
                    data += chunk
                strength = 0.0
                while len(data) >= size:
                    hop = np.frombuffer(data[:size], dtype="<i2").astype(np.float32) / 32768
                    data = data[size:]
                    strength = max(strength, det.feed(hop))
                    if det.level >= FLOOR:
                        heard = time.monotonic()
                if strength and self.on_beat is not None:
                    self.on_beat(strength)
                if time.monotonic() - heard > QUIET_RESTART_S:
                    return
        finally:
            proc.terminate()
            try:
                proc.wait(2)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()
            proc.stdout.close()
            log.info("Stopped listening.")
