"""Spotify login with Authorization Code + PKCE (no client secret).

Flow: open the browser at Spotify's consent page, catch the redirect on
http://127.0.0.1:8888/callback with a one-shot local server, swap the code
for tokens. Tokens are stored in a 0600 file in Vibe's config folder.
"""
from __future__ import annotations

import base64
import hashlib
import json
import logging
import os
import secrets
import threading
import time
import urllib.parse
import webbrowser
from dataclasses import asdict, dataclass
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import Any, Callable, Optional

import requests

from ... import config

log = logging.getLogger("vibe.spotify.auth")

AUTH_URL = "https://accounts.spotify.com/authorize"
TOKEN_URL = "https://accounts.spotify.com/api/token"
REDIRECT_HOST = "127.0.0.1"
REDIRECT_PORT = 8888
REDIRECT_URI = f"http://{REDIRECT_HOST}:{REDIRECT_PORT}/callback"
SCOPES = " ".join([
    "playlist-read-private",
    "playlist-read-collaborative",
    "user-read-playback-state",
    "user-modify-playback-state",
    "user-read-currently-playing",
])
LOGIN_TIMEOUT_S = 300


class AuthError(Exception):
    pass


# ── tokens ──────────────────────────────────────────────────────────────────

@dataclass
class Token:
    access_token: str
    refresh_token: str
    expires_at: float

    @classmethod
    def from_response(cls, data: dict[str, Any], old_refresh: str = "") -> "Token":
        return cls(
            access_token=data["access_token"],
            # Spotify may or may not rotate the refresh token.
            refresh_token=data.get("refresh_token") or old_refresh,
            expires_at=time.time() + int(data.get("expires_in", 3600)),
        )

    def expiring(self, margin: float = 60) -> bool:
        return time.time() > self.expires_at - margin


class TokenStore:
    def __init__(self, path: Optional[Path] = None) -> None:
        self._path = path

    @property
    def path(self) -> Path:
        return self._path or (config.CONFIG_DIR / "spotify_token.json")

    def load(self) -> Optional[Token]:
        try:
            return Token(**json.loads(self.path.read_text()))
        except FileNotFoundError:
            return None
        except (OSError, ValueError, TypeError) as e:
            log.warning("Ignoring unreadable Spotify token: %s", e)
            return None

    def save(self, token: Token) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as f:
            json.dump(asdict(token), f)
        os.replace(tmp, self.path)

    def clear(self) -> None:
        self.path.unlink(missing_ok=True)


# ── PKCE ────────────────────────────────────────────────────────────────────

def make_pkce() -> tuple[str, str]:
    verifier = secrets.token_urlsafe(64)[:128]
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    challenge = base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")
    return verifier, challenge


def authorize_url(client_id: str, challenge: str, state: str) -> str:
    return AUTH_URL + "?" + urllib.parse.urlencode({
        "response_type": "code",
        "client_id": client_id,
        "scope": SCOPES,
        "redirect_uri": REDIRECT_URI,
        "state": state,
        "code_challenge_method": "S256",
        "code_challenge": challenge,
    })


def _token_request(http: Any, data: dict[str, str]) -> dict[str, Any]:
    res = http.post(TOKEN_URL, data=data, timeout=15)
    if res.status_code != 200:
        try:
            detail = res.json().get("error_description") or res.json().get("error")
        except ValueError:
            detail = res.text[:200]
        raise AuthError(f"token request failed ({res.status_code}): {detail}")
    return res.json()


def exchange_code(client_id: str, code: str, verifier: str, http: Any = None) -> Token:
    data = _token_request(http or requests, {
        "grant_type": "authorization_code",
        "code": code,
        "redirect_uri": REDIRECT_URI,
        "client_id": client_id,
        "code_verifier": verifier,
    })
    return Token.from_response(data)


def refresh(client_id: str, token: Token, http: Any = None) -> Token:
    data = _token_request(http or requests, {
        "grant_type": "refresh_token",
        "refresh_token": token.refresh_token,
        "client_id": client_id,
    })
    return Token.from_response(data, old_refresh=token.refresh_token)


# ── login ───────────────────────────────────────────────────────────────────

_PAGE = """<!DOCTYPE html><meta charset="utf-8"><title>Vibe</title>
<body style="background:#0c0c0d;color:#e9e6df;font:16px/1.5 sans-serif;display:grid;place-items:center;height:100vh;margin:0">
<p>{msg}</p></body>"""


def wait_for_code(expected_state: str, timeout: float = LOGIN_TIMEOUT_S) -> str:
    """Run a one-shot server on the redirect URI and return the auth code."""
    result: dict[str, str] = {}
    done = threading.Event()

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:  # noqa: N802
            url = urllib.parse.urlparse(self.path)
            if url.path != "/callback":
                self.send_error(404)
                return
            q = dict(urllib.parse.parse_qsl(url.query))
            if q.get("state") != expected_state:
                result["error"] = "state mismatch"
                msg = "Login failed: unexpected response. Try again from Vibe."
            elif "error" in q:
                result["error"] = q["error"]
                msg = "Spotify login was cancelled. You can close this tab."
            else:
                result["code"] = q.get("code", "")
                msg = "Spotify is connected to Vibe. You can close this tab."
            body = _PAGE.format(msg=msg).encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            done.set()

        def log_message(self, *_args: Any) -> None:
            pass

    try:
        server = HTTPServer((REDIRECT_HOST, REDIRECT_PORT), Handler)
    except OSError as e:
        raise AuthError(f"port {REDIRECT_PORT} is busy: {e}") from e
    server.timeout = 0.5
    deadline = time.monotonic() + timeout
    try:
        while not done.is_set() and time.monotonic() < deadline:
            server.handle_request()
    finally:
        server.server_close()
    if "error" in result:
        raise AuthError(result["error"])
    if not result.get("code"):
        raise AuthError("login timed out")
    return result["code"]


def login(client_id: str, open_browser: Callable[[str], Any] = webbrowser.open,
          http: Any = None, timeout: float = LOGIN_TIMEOUT_S) -> Token:
    verifier, challenge = make_pkce()
    state = secrets.token_urlsafe(16)
    url = authorize_url(client_id, challenge, state)
    waiter: dict[str, Any] = {}

    def wait() -> None:
        try:
            waiter["code"] = wait_for_code(state, timeout)
        except Exception as e:  # surfaced below
            waiter["error"] = e

    t = threading.Thread(target=wait, name="SpotifyLogin", daemon=True)
    t.start()
    time.sleep(0.2)  # let the server bind before the browser can redirect
    log.info("Opening Spotify login in the browser.")
    open_browser(url)
    t.join()
    if "error" in waiter:
        raise waiter["error"]
    return exchange_code(client_id, waiter["code"], verifier, http)
