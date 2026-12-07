from __future__ import annotations

import logging
import random
import threading
import time
from pathlib import Path
from typing import Optional

log = logging.getLogger("vibe.sonic")

try:
    import pygame
    import pygame.mixer
    import pygame.sndarray
    import numpy as np
except ImportError as exc:
    log.error("Missing dependency: %s.  Run:  pip install pygame numpy", exc)
    raise

# ── Constants ─────────────────────────────────────────────────────────────────
SAMPLE_RATE     = 44_100
BIT_DEPTH       = 16
STEREO          = 2
BUFFER_SIZE     = 4096          # bumped from 2048 — reduces underruns/crackles
POLL_INTERVAL   = 0.4           # seconds between tick() calls
BINAURAL_BASE_HZ   = 200.0
BINAURAL_DURATION  = 30.0       # seconds per synthesised segment

BINAURAL_BEATS: dict[str, float] = {
    "alpha": 10.0,
    "beta":  20.0,
    "theta":  6.0,
    "delta":  2.0,
}

from .. import config

ASSET_DIR  = config.ASSET_DIR / "audio"
MUSIC_DIR  = ASSET_DIR / "music"
AMBIENT_DIR = ASSET_DIR / "ambient"

SUPPORTED_EXTS = {".mp3", ".wav", ".ogg", ".flac"}

# Peak level of the generated tone. Loudness is set only by the channel
# volume (the Tone fader), so the level is never applied twice.
BINAURAL_LEVEL = 0.5


def ambient_for(vibe: str, folder: Optional[Path] = None, index: int = 0) -> Optional[Path]:
    """Ambient track for a mood: assets/audio/ambient/<mood>.* if present,
    otherwise one of the shared tracks, picked by the mood's place in the list
    so it is the same every time."""
    folder = folder or AMBIENT_DIR
    if not folder.is_dir():
        return None
    files = sorted(f for f in folder.iterdir() if f.suffix.lower() in SUPPORTED_EXTS)
    for f in files:
        if f.stem.lower() == vibe.lower():
            return f
    if not files:
        return None
    return files[index % len(files)]


# ── Mixer init ────────────────────────────────────────────────────────────────

def init_mixer() -> bool:
    try:
        pygame.mixer.pre_init(
            frequency=SAMPLE_RATE,
            size=-BIT_DEPTH,
            channels=STEREO,
            buffer=BUFFER_SIZE,
        )
        pygame.init()
        pygame.mixer.init()
        pygame.mixer.set_num_channels(8)
        log.info(
            "pygame mixer ready — %d Hz, %d-bit, %d ch, buffer=%d",
            SAMPLE_RATE, BIT_DEPTH, STEREO, BUFFER_SIZE,
        )
        return True
    except Exception as e:
        log.error("Mixer init failed: %s", e)
        return False


# ── Binaural synthesis ────────────────────────────────────────────────────────

def synthesise_binaural(
    beat_hz:    float = 10.0,
    duration:   float = BINAURAL_DURATION,
    base_hz:    float = BINAURAL_BASE_HZ,
    volume:     float = BINAURAL_LEVEL,
    sample_rate: int  = SAMPLE_RATE,
) -> "np.ndarray":
    """Return a stereo int16 numpy array for one seamlessly looping segment.

    Both tones complete a whole number of cycles in `duration` (200 Hz and
    200+beat Hz over 30 s), so the end joins the start without a click and
    no fade is needed. A fade would dip the sound every loop.
    """
    n = int(sample_rate * duration)
    t = np.arange(n) / sample_rate
    left  = np.sin(2.0 * np.pi * base_hz * t)
    right = np.sin(2.0 * np.pi * (base_hz + beat_hz) * t)

    scale  = volume * 32_767.0
    stereo = np.column_stack([
        (left * scale).astype(np.int16),
        (right * scale).astype(np.int16),
    ])
    return stereo


def make_binaural_sound(wave: str) -> Optional["pygame.mixer.Sound"]:
    beat_hz = BINAURAL_BEATS.get(wave, BINAURAL_BEATS["alpha"])
    try:
        arr   = synthesise_binaural(beat_hz=beat_hz)
        sound = pygame.sndarray.make_sound(arr)
        return sound
    except Exception as e:
        log.error("Binaural synthesis error: %s", e)
        return None


# ── Streaming music player ────────────────────────────────────────────────────

class MusicStream:
    """pygame.mixer.music behind the small Channel-like interface the module
    uses. Streams from disk instead of decoding whole files into memory."""

    def set_volume(self, v: float) -> None:
        pygame.mixer.music.set_volume(v)

    def get_busy(self) -> bool:
        return bool(pygame.mixer.music.get_busy())

    def fadeout(self, ms: int) -> None:
        pygame.mixer.music.fadeout(ms)

    def play_file(self, path: Path) -> None:
        pygame.mixer.music.load(str(path))
        pygame.mixer.music.play()


# "starting" covers the first second after launch, before the Spotify
# service has reported, so local music doesn't start and then get cut off.
SPOTIFY_LIVE_STATUSES = {"starting", "connected", "playing", "starting Spotify"}


def local_music_allowed(state, vibe: str) -> bool:
    return bool(getattr(state, "local_music", True)) and not spotify_owns_music(state, vibe)


def spotify_owns_music(state, vibe: str) -> bool:
    """True when Spotify plays this mood, so local music must stay silent.
    Also true in the moment after a mood change, before Spotify reports in."""
    if getattr(state, "spotify_active", False):
        return True
    return bool(
        getattr(state, "spotify_enabled", False)
        and (getattr(state, "mood_playlists", {}) or {}).get(vibe)
        and getattr(state, "spotify_status", "") in SPOTIFY_LIVE_STATUSES
    )


# ── Playlist ──────────────────────────────────────────────────────────────────

def music_folders(slug: str) -> list[Path]:
    """Bundled songs first, then the user's own folder for the mood."""
    return [MUSIC_DIR / slug, user_music_dir() / slug]


def user_music_dir() -> Path:
    """The user's own music: ~/.local/share/vibe/music/<mood slug>/"""
    return config.DATA_DIR / "music"


class Playlist:
    def __init__(self, vibe: str, slug: Optional[str] = None) -> None:
        self.vibe  = vibe
        self.slug  = slug or vibe.lower()
        self.files: list[Path] = []
        self.queue: list[Path] = []
        self.last:  Optional[Path] = None
        self._scan()

    def _scan(self) -> None:
        for folder in music_folders(self.slug):
            if folder.is_dir():
                self.files += [
                    f for f in sorted(folder.iterdir())
                    if f.suffix.lower() in SUPPORTED_EXTS
                ]
        if not self.files:
            log.info("No local songs for %s (add some to %s)", self.vibe, user_music_dir() / self.slug)
            return
        log.info("Playlist %s — %d tracks", self.vibe, len(self.files))
        self._reshuffle()

    def _reshuffle(self) -> None:
        pool = list(self.files)
        # Avoid replaying the last track immediately after a reshuffle
        if self.last and len(pool) > 1 and pool[0] == self.last:
            pool[0], pool[1] = pool[1], pool[0]
        random.shuffle(pool)
        self.queue = pool

    def next(self) -> Optional[Path]:
        if not self.queue:
            if not self.files:
                return None
            self._reshuffle()
        track      = self.queue.pop(0)
        self.last  = track
        return track

    @property
    def has_tracks(self) -> bool:
        return bool(self.files)


# ── SonicModule ───────────────────────────────────────────────────────────────

class SonicModule:
    """
    Channels are initialised in run() after the mixer is ready.
    All helpers check for None before using them so Pylance is satisfied
    and runtime is safe even if init fails.
    """

    def __init__(self, state) -> None:
        self.state = state

        self.music_ch:   Optional[MusicStream] = None
        self.binaural_ch: Optional["pygame.mixer.Channel"] = None
        self.ambient_ch: Optional["pygame.mixer.Channel"] = None

        self.mixer_ok      = False
        self.current_vibe: Optional[str] = None
        self.mood_wave: Optional[str] = None
        self.current_ambient: Optional[Path] = None
        self.ambient_sound:   Optional["pygame.mixer.Sound"] = None
        self.playlist:        Optional[Playlist] = None

        # Binaural thread state
        self.binaural_thread: Optional[threading.Thread] = None
        self.binaural_stop   = threading.Event()
        self.current_wave:    Optional[str] = None  # stamped BEFORE new thread starts
        self.current_bin_vol: float = -1.0

    # ── Lifecycle ─────────────────────────────────────────────────────────────

    def run(self) -> None:
        self.mixer_ok = init_mixer()
        if not self.mixer_ok:
            log.error("Mixer unavailable — Sonic disabled.")
            while self.state.running:
                self.state.wait(5)
            return

        self.music_ch    = MusicStream()
        self.binaural_ch = pygame.mixer.Channel(1)
        self.ambient_ch  = pygame.mixer.Channel(2)

        self._apply_vibe(self.state.current_mood())
        self._start_binaural_thread()

        try:
            while self.state.running:
                self._tick()
                self.state.wait(POLL_INTERVAL)
        finally:
            self._shutdown()

    # ── Tick ──────────────────────────────────────────────────────────────────

    def _tick(self) -> None:
        mood   = self.state.current_mood()
        vibe   = mood.name
        muted  = self.state.silent
        mv     = 0.0 if muted else float(self.state.music_volume)
        ambient_on = bool(getattr(self.state, "ambient_enabled", True))
        av     = 0.0 if muted or not ambient_on else float(self.state.ambient_volume)
        bv     = 0.0 if muted else float(self.state.binaural_volume)
        wave   = self.state.binaural_wave

        # Vibe change — reload playlist, ambient, default wave
        if vibe != self.current_vibe:
            self._apply_vibe(mood)
        elif mood.wave != self.mood_wave:
            # the mood's wave was edited in the Moods tab
            self.mood_wave = mood.wave
            with self.state.lock:
                self.state.binaural_wave = mood.wave

        # Volume updates
        if self.music_ch    is not None: self.music_ch.set_volume(mv)
        if self.ambient_ch  is not None: self.ambient_ch.set_volume(av)
        if self.binaural_ch is not None: self.binaural_ch.set_volume(bv)

        # Binaural wave change — restart thread only if wave actually differs.
        # self.current_wave is stamped in restart_binaural_thread() BEFORE the
        # new thread is spawned, so this branch fires at most once per change.
        if wave != self.current_wave:
            self._restart_binaural_thread()

        # "spotify" here means: local music must stay silent (Spotify plays,
        # or local music is switched off).
        spotify = not local_music_allowed(self.state, vibe)
        if spotify and self.music_ch is not None and self.music_ch.get_busy():
            self.music_ch.fadeout(600)
        if not ambient_on and self.ambient_ch is not None and self.ambient_ch.get_busy():
            self.ambient_ch.fadeout(600)

        # Skip requested from UI (VibeAPI.skip_track sets this flag).
        # While Spotify plays, the Spotify service handles skip instead.
        if not spotify and getattr(self.state, "skip_requested", False):
            with self.state.lock:
                self.state.skip_requested = False
            if (
                self.playlist is not None
                and self.playlist.has_tracks
                and not muted
            ):
                self._fadeout_music(ms=400)
                self._play_next_track(mv)

        # Auto-advance music when track finishes
        if (
            not spotify
            and self.music_ch is not None
            and not self.music_ch.get_busy()
            and self.playlist is not None
            and self.playlist.has_tracks
            and not muted
        ):
            self._play_next_track(mv)

        # Restart ambient if it stopped (infinite-loop mode)
        if (
            self.ambient_ch is not None
            and not self.ambient_ch.get_busy()
            and self.ambient_sound is not None
            and self.state.infinite_loop
            and ambient_on
            and not muted
        ):
            self.ambient_ch.play(self.ambient_sound, loops=-1)
            self.ambient_ch.set_volume(av)

    # ── Vibe apply ────────────────────────────────────────────────────────────

    def _apply_vibe(self, mood) -> None:
        vibe = mood.name
        mv = 0.0 if self.state.silent else float(self.state.music_volume)
        av = 0.0 if self.state.silent else float(self.state.ambient_volume)

        self.playlist = Playlist(vibe, mood.slug)
        if (self.playlist.has_tracks and self.music_ch is not None
                and local_music_allowed(self.state, vibe)):
            self._fadeout_music(ms=800)
            self._play_next_track(mv)

        new_amb = ambient_for(mood.slug, index=self.state.moods.index(vibe))
        if new_amb is None:
            log.warning("No ambient tracks in %s", AMBIENT_DIR)
        elif new_amb != self.current_ambient:
            self._switch_ambient(new_amb, av)

        with self.state.lock:
            self.state.binaural_wave = mood.wave

        self.current_vibe = vibe
        self.mood_wave = mood.wave

    # ── Music helpers ─────────────────────────────────────────────────────────

    def _fadeout_music(self, ms: int = 500) -> None:
        if self.music_ch is not None and self.music_ch.get_busy():
            self.music_ch.fadeout(ms)
            time.sleep(ms / 1000.0 + 0.05)

    def _play_next_track(self, volume: float) -> None:
        if self.music_ch is None or self.playlist is None:
            return
        track = self.playlist.next()
        if track is None:
            return
        try:
            self.music_ch.play_file(track)
            self.music_ch.set_volume(volume)
            # Expose the current track name to the UI via shared state
            self.state.current_track = track.stem
            log.info("Now playing: %s", track.name)
        except Exception as e:
            log.error("Failed to play %s: %s", track.name, e)

    # ── Ambient helpers ───────────────────────────────────────────────────────

    def _switch_ambient(self, path: Path, volume: float) -> None:
        if self.ambient_ch is None:
            return
        if self.ambient_ch.get_busy():
            self.ambient_ch.fadeout(1000)
            time.sleep(1.1)
        filename = path.name
        if not path.exists():
            log.warning("Ambient file not found: %s", path)
            return
        try:
            loops     = -1 if self.state.infinite_loop else 0
            new_sound = pygame.mixer.Sound(str(path))
            self.ambient_ch.play(new_sound, loops=loops)
            self.ambient_ch.set_volume(volume)
            self.ambient_sound   = new_sound
            self.current_ambient = path
        except Exception as e:
            log.error("Failed to load ambient %s: %s", filename, e)

    # ── Binaural thread management ────────────────────────────────────────────

    def _start_binaural_thread(self) -> None:
        # Stamp the wave first so tick() doesn't see a change and restart it.
        self.current_wave = self.state.binaural_wave
        self.binaural_stop.clear()
        self.binaural_thread = threading.Thread(
            target=self._binaural_loop,
            name="BinauralLoop",
            daemon=True,
        )
        self.binaural_thread.start()

    def _restart_binaural_thread(self) -> None:
        # ── KEY FIX ──────────────────────────────────────────────────────────
        # Stamp self.current_wave HERE, BEFORE spawning the new thread.
        # tick() checks  wave != self.current_wave  every 0.4 s.
        # If we only update self.current_wave inside the binaural loop body
        # (as the old code did), tick() sees a mismatch on every poll until
        # the new segment finishes synthesising (~0.2 s), causing ~600 restarts
        # per session.  Stamping it here makes tick() immediately happy.
        self.current_wave = self.state.binaural_wave
        # ─────────────────────────────────────────────────────────────────────

        self.binaural_stop.set()
        if self.binaural_ch is not None:
            self.binaural_ch.fadeout(300)
        if self.binaural_thread is not None:
            self.binaural_thread.join(timeout=2.0)
        self.binaural_stop.clear()
        self._start_binaural_thread()

    def _binaural_loop(self) -> None:
        """
        Uses pygame's loops=-1 for seamless repetition.  The segment already
        has fade-in/out baked in, so even on loop boundaries the waveform is
        smooth.  When wave or volume changes, we rebuild and restart via
        restart_binaural_thread() which is called from tick().
        """
        log.info("BinauralLoop started.")
        active_sound: Optional["pygame.mixer.Sound"] = None

        while not self.binaural_stop.is_set() and self.state.running:
            wave = self.state.binaural_wave
            vol  = 0.0 if self.state.silent else float(self.state.binaural_volume)

            if vol < 0.001:
                # Muted — silence the channel but stay in the loop
                if self.binaural_ch is not None and active_sound is not None:
                    self.binaural_ch.stop()
                    active_sound = None
                    self.current_bin_vol = 0.0
                # Wait without consuming the stop event so we don't exit
                if not self.binaural_stop.wait(timeout=0.5):
                    continue  # timeout — still muted, keep waiting
                break          # stop was set externally — clean exit

            wave_changed = (wave != self.current_wave)
            vol_changed  = abs(vol - self.current_bin_vol) > 0.01

            if active_sound is None or wave_changed:
                new_sound = make_binaural_sound(wave)
                if new_sound is None:
                    time.sleep(1.0)
                    continue
                if self.binaural_ch is not None:
                    self.binaural_ch.fadeout(200)
                    time.sleep(0.22)
                    self.binaural_ch.play(new_sound, loops=-1)
                    self.binaural_ch.set_volume(vol)
                active_sound      = new_sound
                self.current_wave    = wave
                self.current_bin_vol = vol

            elif vol_changed and self.binaural_ch is not None:
                self.binaural_ch.set_volume(vol)
                self.current_bin_vol = vol

            self.binaural_stop.wait(timeout=0.2)

        if self.binaural_ch is not None:
            self.binaural_ch.fadeout(400)
        log.info("BinauralLoop exited.")

    # ── Shutdown ──────────────────────────────────────────────────────────────

    def _shutdown(self) -> None:
        log.info("SonicModule shutting down.")
        self.binaural_stop.set()
        for ch in (self.music_ch, self.binaural_ch, self.ambient_ch):
            if ch is not None:
                try:
                    ch.fadeout(400)
                except Exception:
                    pass
        time.sleep(0.5)
        if self.binaural_thread is not None:
            self.binaural_thread.join(timeout=3.0)
        if self.mixer_ok:
            try:
                pygame.mixer.quit()
                pygame.quit()
            except Exception:
                pass
        log.info("SonicModule stopped cleanly.")
