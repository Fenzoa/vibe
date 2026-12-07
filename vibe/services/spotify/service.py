"""Plays the mood's Spotify playlist on this computer's Spotify app.

- Mood with a playlist assigned -> start that playlist (shuffle optional),
  and keep Spotify's volume in step with the Music fader.
- Mood without a playlist (or Spotify off) -> pause what Vibe started and let
  the local music folders play instead.
- Mute pauses Spotify; unmute resumes it. Skip goes to the next track.
- Never fights the user: pausing in Spotify itself is left alone.
"""
from __future__ import annotations

import logging
import queue
import socket
import threading
import time
from typing import Any, Callable, Optional

import requests

from . import auth, mpris
from .auth import TokenStore
from .webapi import NotConnected, SpotifyClient, SpotifyError, local_device, pick_device

log = logging.getLogger("vibe.spotify")

DEVICE_WAIT_S = 25
NOW_PLAYING_EVERY_S = 2.0
WEBAPI_NOW_PLAYING_EVERY_S = 6.0


class SpotifyService:
    def __init__(self, state: Any,
                 client_factory: Optional[Callable[[str], SpotifyClient]] = None,
                 mpris_mod: Any = mpris, login: Callable[..., Any] = auth.login,
                 hostname: Optional[str] = None) -> None:
        self.state = state
        self.commands: "queue.Queue[tuple[str, tuple[Any, ...]]]" = queue.Queue()
        self._factory = client_factory or (lambda cid: SpotifyClient(cid, TokenStore()))
        self._mpris = mpris_mod
        self._login = login
        self._host = hostname or socket.gethostname()
        self.client: Optional[SpotifyClient] = None
        self._client_id: Optional[str] = None
        self.device_id: Optional[str] = None
        self.driven: Optional[tuple[str, str]] = None   # (mood, playlist uri) Vibe started
        self.last_volume: Optional[int] = None
        self.paused_by_mute = False
        self.resume_after_mute = False
        self.backoff_until = 0.0
        self._last_np = 0.0
        self._login_thread: Optional[threading.Thread] = None

    # ── called from the API thread ───────────────────────────────────────────

    def request(self, cmd: str, *args: Any) -> None:
        self.commands.put((cmd, args))

    def list_devices(self) -> list[dict[str, Any]]:
        client = self._ensure_client()
        if client is None or not client.connected:
            raise NotConnected()
        return [{"name": d.get("name"), "type": d.get("type"), "active": bool(d.get("is_active"))}
                for d in client.devices() if d.get("name")]

    def list_playlists(self) -> list[dict[str, Any]]:
        client = self._ensure_client()
        if client is None or not client.connected:
            raise NotConnected()
        return client.playlists()

    # ── loop ─────────────────────────────────────────────────────────────────

    def run(self) -> None:
        log.info("Spotify service started.")
        try:
            while self.state.running:
                try:
                    cmd, args = self.commands.get(timeout=1.0)
                    self._handle(cmd, *args)
                except queue.Empty:
                    pass
                self.safe_tick()
        finally:
            self._on_exit()
            log.info("Spotify service stopped.")

    def safe_tick(self) -> None:
        try:
            self.tick()
        except NotConnected:
            self._status("not connected")
            self._set_active(False)
        except SpotifyError as e:
            self._on_api_error(e)
        except requests.RequestException as e:
            log.warning("Spotify unreachable: %s", e)
            self._status("offline")
            self.backoff_until = time.time() + 15

    def _on_api_error(self, e: SpotifyError) -> None:
        if e.status == 429:
            self.backoff_until = time.time() + max(5.0, e.retry_after)
            log.warning("Spotify rate limit; waiting %.0fs.", e.retry_after)
        elif e.status == 404:  # no active device
            self.device_id = None
            self.driven = None
            self._status("Spotify app not open")
            self.backoff_until = time.time() + 10
        elif e.status == 403:
            log.warning("Spotify refused: %s", e.message)
            self._status(f"refused: {e.message}")
            self.backoff_until = time.time() + 30
        else:
            log.warning("Spotify error: %s", e)
            self._status(f"error: {e.message}")
            self.backoff_until = time.time() + 10

    # ── commands ─────────────────────────────────────────────────────────────

    def _handle(self, cmd: str, *args: Any) -> None:
        if cmd == "login":
            self._start_login()
        elif cmd == "logout":
            if self.client:
                self._pause_quietly()
                self.client.disconnect()
            with self.state.lock:
                self.state.spotify_user = None
            self.driven = None
            self._set_active(False)
            self._status("not connected")
        elif cmd == "control" and self.client and self.client.connected:
            action = args[0] if args else ""
            try:
                if action == "next":
                    self.client.next(self.device_id)
                elif action == "previous":
                    self.client.previous(self.device_id)
                elif action == "pause":
                    self.client.pause(self.device_id)
                elif action == "play":
                    self.client.play(self.device_id)
                self._last_np = 0
            except SpotifyError as e:
                self._on_api_error(e)
        elif cmd == "restart":
            self.driven = None

    def _start_login(self) -> None:
        if self._login_thread and self._login_thread.is_alive():
            return
        client = self._ensure_client()
        if client is None:
            self._status("not set up")
            return
        self._status("waiting for login in browser")

        def work() -> None:
            try:
                token = self._login(client.client_id)
                client.set_token(token)
                with self.state.lock:
                    self.state.spotify_user = None
                self.driven = None
                self.backoff_until = 0
                self._status("connected")
                log.info("Spotify connected.")
            except Exception as e:
                log.warning("Spotify login failed: %s", e)
                self._status(f"login failed: {e}")

        self._login_thread = threading.Thread(target=work, name="SpotifyLogin", daemon=True)
        self._login_thread.start()

    # ── tick ─────────────────────────────────────────────────────────────────

    def _ensure_client(self) -> Optional[SpotifyClient]:
        cid = (self.state.spotify_client_id or "").strip()
        if not cid:
            self.client, self._client_id = None, None
            return None
        if self.client is None or cid != self._client_id:
            self.client, self._client_id = self._factory(cid), cid
        return self.client

    def tick(self) -> None:
        client = self._ensure_client()
        if client is None:
            self._status("not set up")
            self._set_active(False)
            return
        if self._login_thread and self._login_thread.is_alive():
            return
        if not client.connected:
            self._status("not connected")
            self._set_active(False)
            return
        if time.time() < self.backoff_until:
            return

        if self.state.spotify_user is None:
            me = client.me()
            with self.state.lock:
                self.state.spotify_user = me.get("display_name") or me.get("id")

        mood = self._mood()
        mapping = self.state.mood_playlists.get(mood) if self.state.spotify_enabled else None

        if not mapping or not mapping.get("uri"):
            if self.driven is not None:
                self._pause_quietly()
                self.driven = None
            self._set_active(False)
            self._status("connected")
            return

        if self.driven != (mood, mapping["uri"]):
            self._start_playlist(mood, mapping)
            return

        self._sync_mute_and_volume()
        if self.state.skip_requested:
            with self.state.lock:
                self.state.skip_requested = False
            client.next(self.device_id)
            self._last_np = 0
        self._update_now_playing()

    def _start_playlist(self, mood: str, mapping: dict[str, str]) -> None:
        assert self.client is not None
        device = self._find_device()
        if device is None:
            if not self._preferred():
                self._status("Spotify app not open")
            self._set_active(False)
            self.backoff_until = time.time() + 10
            return
        self.device_id = device["id"]
        log.info("Spotify: %s -> %s on %s", mood, mapping.get("name"), device.get("name"))
        self.client.play(self.device_id, context_uri=mapping["uri"])
        # From here the playlist is playing: record that first so a failure
        # in a follow-up call can never make the next tick start it again.
        self.driven = (mood, mapping["uri"])
        self.last_volume = None
        self.paused_by_mute = False
        try:
            self.client.shuffle(bool(self.state.spotify_shuffle), self.device_id)
        except SpotifyError as e:
            log.debug("Shuffle not set: %s", e)
        self._set_active(True)
        self._status("playing")
        self._sync_mute_and_volume()
        self._last_np = 0

    def _preferred(self) -> str:
        return (self.state.spotify_device or "").strip()

    def _player(self) -> str:
        return self._mpris.player_for_device(self._preferred())

    def _find_device(self) -> Optional[dict[str, Any]]:
        """The device chosen in settings (e.g. spotatui), or else this
        computer's Spotify app, opening it if needed. Another device on the
        account is used only when the local app can't be started: stale
        entries (e.g. a client that isn't running) fail to play."""
        assert self.client is not None
        devices = self.client.devices()
        preferred = self._preferred()
        if preferred:
            for d in devices:
                if (d.get("name") or "").lower() == preferred.lower() and not d.get("is_restricted"):
                    return d
            # A chosen client like spotatui runs in a terminal; Vibe doesn't
            # start it, and doesn't silently play somewhere else instead.
            self._status(f"{preferred} is not running")
            return None
        device = local_device(devices, self._host)
        if device is not None:
            return device
        launched = self._mpris.running() or self._mpris.launch()
        if launched:
            self._status("starting Spotify")
            deadline = time.monotonic() + DEVICE_WAIT_S
            while time.monotonic() < deadline and self.state.running:
                if self.state.wait(1.5):
                    return None
                devices = self.client.devices()
                device = local_device(devices, self._host)
                if device is not None:
                    return device
        return pick_device(devices, self._host)

    def _sync_mute_and_volume(self) -> None:
        assert self.client is not None
        if self.state.silent:
            if not self.paused_by_mute:
                try:
                    self.client.pause(self.device_id)
                    self.resume_after_mute = True
                except SpotifyError as e:
                    # 403: nothing is playing, so there is nothing to pause or
                    # to resume later. (Asking again every 30 s only fills the log.)
                    if e.status != 403:
                        raise
                    self.resume_after_mute = False
                self.paused_by_mute = True
            return
        if self.paused_by_mute:
            self.paused_by_mute = False
            if self.resume_after_mute:
                self.client.play(self.device_id)
            self.resume_after_mute = False
        pct = int(round(float(self.state.music_volume) * 100))
        if pct != self.last_volume:
            try:
                self.client.volume(pct, self.device_id)
            except SpotifyError as e:
                if e.status != 403:  # some devices don't allow remote volume
                    raise
            self.last_volume = pct

    def _update_now_playing(self) -> None:
        now = time.time()
        np = self._mpris.now_playing(self._player())
        if np is None and now - self._last_np >= WEBAPI_NOW_PLAYING_EVERY_S and self.client:
            self._last_np = now
            pb = self.client.playback()
            item = (pb or {}).get("item") or {}
            if item:
                images = (item.get("album") or {}).get("images") or []
                np = {
                    "title": item.get("name", ""),
                    "artist": ", ".join(a.get("name", "") for a in item.get("artists", [])),
                    "album": (item.get("album") or {}).get("name", ""),
                    "art": images[-1]["url"] if images else None,
                    "playing": bool(pb.get("is_playing")),
                    "source": "spotify",
                    "length": (item.get("duration_ms") or 0) / 1000 or None,
                    "position": (pb.get("progress_ms") or 0) / 1000,
                    "at": now,
                }
        if np is not None:
            with self.state.lock:
                self.state.now_playing = np
                self.state.current_track = f'{np["title"]} — {np["artist"]}' if np["artist"] else np["title"]

    # ── helpers ──────────────────────────────────────────────────────────────

    def _mood(self) -> str:
        v = self.state.current_vibe
        return v.value if hasattr(v, "value") else str(v)

    def _status(self, text: str) -> None:
        if self.state.spotify_status != text:
            with self.state.lock:
                self.state.spotify_status = text

    def _set_active(self, active: bool) -> None:
        if self.state.spotify_active != active:
            with self.state.lock:
                self.state.spotify_active = active
                if not active:
                    self.state.now_playing = None

    def _pause_quietly(self) -> None:
        if self.client is None or not self.client.connected:
            return
        try:
            self.client.pause(self.device_id)
        except Exception as e:
            log.debug("Pause on handover failed: %s", e)

    def _on_exit(self) -> None:
        if self.driven is not None:
            self._pause_quietly()
        self._set_active(False)
