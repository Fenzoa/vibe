"""Minimal Spotify Web API client (endpoints still open to development-mode
apps after the February 2026 changes: /me, /me/playlists, /me/player/*)."""
from __future__ import annotations

import logging
import threading
import time
from typing import Any, Optional

import requests

from .auth import Token, TokenStore, refresh

log = logging.getLogger("vibe.spotify.api")

API = "https://api.spotify.com/v1"
RETRY_DELAY_S = 1.0


class SpotifyError(Exception):
    def __init__(self, status: int, message: str, retry_after: float = 0.0) -> None:
        super().__init__(f"{status}: {message}")
        self.status = status
        self.message = message
        self.retry_after = retry_after


class NotConnected(SpotifyError):
    def __init__(self) -> None:
        super().__init__(401, "not connected")


class SpotifyClient:
    def __init__(self, client_id: str, store: TokenStore, http: Any = None) -> None:
        self.client_id = client_id
        self.store = store
        self.http = http or requests.Session()
        self._token: Optional[Token] = store.load()
        self._lock = threading.Lock()

    @property
    def connected(self) -> bool:
        return self._token is not None

    def set_token(self, token: Token) -> None:
        with self._lock:
            self._token = token
            self.store.save(token)

    def disconnect(self) -> None:
        with self._lock:
            self._token = None
            self.store.clear()

    # ── plumbing ─────────────────────────────────────────────────────────────

    def _access(self, force_refresh: bool = False) -> str:
        with self._lock:
            if self._token is None:
                raise NotConnected()
            if force_refresh or self._token.expiring():
                try:
                    self._token = refresh(self.client_id, self._token, self.http)
                except Exception as e:
                    log.warning("Spotify token refresh failed: %s", e)
                    if "invalid_grant" in str(e):
                        self._token = None
                        self.store.clear()
                        raise NotConnected() from e
                    raise SpotifyError(0, f"refresh failed: {e}") from e
                self.store.save(self._token)
            return self._token.access_token

    def _req(self, method: str, path: str, params: Optional[dict[str, Any]] = None,
             json: Optional[dict[str, Any]] = None, _retry: bool = True) -> Any:
        url = path if path.startswith("http") else API + path
        headers = {"Authorization": f"Bearer {self._access()}"}
        res = self.http.request(method, url, params=params, json=json, headers=headers, timeout=15)
        if res.status_code == 401 and _retry:
            self._access(force_refresh=True)
            return self._req(method, path, params, json, _retry=False)
        if res.status_code in (502, 503) and _retry:
            # Spotify's edge sometimes fails once (e.g. "Turnstile Unavailable").
            time.sleep(RETRY_DELAY_S)
            return self._req(method, path, params, json, _retry=False)
        if res.status_code == 429:
            raise SpotifyError(429, "rate limited", float(res.headers.get("Retry-After", 5)))
        if res.status_code in (200, 201, 202, 204):
            # Player commands sometimes answer 200 with a body that isn't
            # JSON. Only GET responses carry data we need.
            if method != "GET" or not res.content:
                return None
            try:
                return res.json()
            except ValueError as e:
                raise SpotifyError(res.status_code, f"unreadable response: {e}") from e
        try:
            err = res.json().get("error", {})
            msg = err.get("reason") or err.get("message") or res.text[:200]
        except ValueError:
            msg = res.text[:200]
        raise SpotifyError(res.status_code, msg)

    # ── endpoints ────────────────────────────────────────────────────────────

    def me(self) -> dict[str, Any]:
        return self._req("GET", "/me")

    def playlists(self, limit: int = 500) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        url: Optional[str] = "/me/playlists"
        params: Optional[dict[str, Any]] = {"limit": 50}
        while url and len(out) < limit:
            page = self._req("GET", url, params=params)
            for p in page.get("items", []):
                if not p:
                    continue
                count = (p.get("items") or p.get("tracks") or {}).get("total")
                images = p.get("images") or []
                out.append({
                    "uri": p["uri"],
                    "name": p.get("name") or "Untitled",
                    "owner": (p.get("owner") or {}).get("display_name"),
                    "count": count,
                    "image": images[-1]["url"] if images else None,
                })
            url, params = page.get("next"), None
        return out

    def devices(self) -> list[dict[str, Any]]:
        return (self._req("GET", "/me/player/devices") or {}).get("devices", [])

    def playback(self) -> Optional[dict[str, Any]]:
        return self._req("GET", "/me/player")

    def play(self, device_id: Optional[str] = None, context_uri: Optional[str] = None) -> None:
        body = {"context_uri": context_uri} if context_uri else None
        self._req("PUT", "/me/player/play", params=_dev(device_id), json=body)

    def pause(self, device_id: Optional[str] = None) -> None:
        self._req("PUT", "/me/player/pause", params=_dev(device_id))

    def next(self, device_id: Optional[str] = None) -> None:
        self._req("POST", "/me/player/next", params=_dev(device_id))

    def previous(self, device_id: Optional[str] = None) -> None:
        self._req("POST", "/me/player/previous", params=_dev(device_id))

    def volume(self, percent: int, device_id: Optional[str] = None) -> None:
        self._req("PUT", "/me/player/volume",
                  params={"volume_percent": max(0, min(100, int(percent))), **_dev(device_id)})

    def shuffle(self, on: bool, device_id: Optional[str] = None) -> None:
        self._req("PUT", "/me/player/shuffle",
                  params={"state": "true" if on else "false", **_dev(device_id)})


def _dev(device_id: Optional[str]) -> dict[str, str]:
    return {"device_id": device_id} if device_id else {}


def local_device(devices: list[dict[str, Any]], hostname: str) -> Optional[dict[str, Any]]:
    """This computer's Spotify desktop app (it registers under the hostname)."""
    host = hostname.lower()
    for d in devices:
        if (not d.get("is_restricted") and d.get("type") == "Computer"
                and (d.get("name") or "").lower() == host):
            return d
    return None


def pick_device(devices: list[dict[str, Any]], hostname: str) -> Optional[dict[str, Any]]:
    """Prefer this computer's Spotify app, then whatever is active."""
    usable = [d for d in devices if not d.get("is_restricted")]
    mine = local_device(usable, hostname)
    if mine is not None:
        return mine
    for d in usable:
        if d.get("is_active"):
            return d
    for d in usable:
        if d.get("type") == "Computer":
            return d
    return usable[0] if usable else None
