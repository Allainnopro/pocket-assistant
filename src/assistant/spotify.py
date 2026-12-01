"""Spotify on the engine: a one-time sign-in (Authorization Code with PKCE, no client secret), then
finding a track or playlist and starting it on the owner's computer. Stdlib only.

The sign-in lands on a loopback address that doesn't load (the VM has no browser); the owner
pastes that address into a hidden prompt. Tokens never leave this module: errors carry only a
kind, never Spotify's text, a URL or a token.
"""

from __future__ import annotations

import base64
import hashlib
import json
import re
import secrets
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from typing import Callable, Literal
from urllib.parse import parse_qs, quote, urlencode, urlsplit

from .errors import SecretError
from .textnorm import fold

AUTHORIZE = "https://accounts.spotify.com/authorize"
TOKEN = "https://accounts.spotify.com/api/token"
API = "https://api.spotify.com/v1"
REDIRECT = "http://127.0.0.1:8888/callback"  # Spotify allows plain http only for a loopback IP
SCOPES = "user-modify-playback-state user-read-playback-state playlist-read-private user-read-private"
SIGN_IN_LASTS = timedelta(days=182)  # the refresh token's 6 months; refreshing doesn't extend it
URI = re.compile(r"spotify:(track|playlist):[A-Za-z0-9]{22}")
DEVICE_POLLS = 10  # once a second: the app may still be starting
PLAY_DEADLINE_S = 12  # the whole of play(), well inside the bar's 20 s, so music never starts after it gave up
MAX_PLAYLISTS = 200
SEARCH_LIMIT = 10  # Spotify's maximum for development-mode apps; ranks better than asking for 1
# Words that mark another version of a song: skipped unless the owner's own words ask for them
VERSION_WORDS = re.compile(
    r"\b(karaoke|covers?|nightcore|sped[ -]?up|slowed|reverb|remix(?:ed)?|live|instrumental|acoustic|tribute|"
    r"8d|mashup|backing|lo-?fi|made (?:popular|famous)|originally perf\w*|in the style of)\b", re.IGNORECASE)
TIMEOUT_S = 10

Kind = Literal["not_signed_in", "expired", "network", "refused", "no_device", "not_found", "rate_limited"]


class SpotifyError(Exception):
    def __init__(self, kind: Kind) -> None:
        super().__init__(f"Spotify: {kind}")
        self.kind = kind


def valid_uri(uri: str) -> bool:
    return isinstance(uri, str) and URI.fullmatch(uri) is not None


def _request(method: str, url: str, *, form: dict | None = None, body: dict | None = None,
             token: str | None = None, opener=urllib.request.urlopen, timeout: float = TIMEOUT_S) -> dict | None:
    headers = {}
    data = None
    if form is not None:
        data, headers["Content-Type"] = urlencode(form).encode(), "application/x-www-form-urlencoded"
    elif body is not None:
        data, headers["Content-Type"] = json.dumps(body).encode(), "application/json"
    if token:
        headers["Authorization"] = f"Bearer {token}"
    request = urllib.request.Request(url, data=data, headers=headers, method=method)
    error: SpotifyError
    try:
        with opener(request, timeout=timeout) as response:  # noqa: S310 - fixed https Spotify URLs
            raw = response.read()
            return json.loads(raw) if raw else None
    except urllib.error.HTTPError as e:
        try:
            reason = json.loads(e.read()).get("error")
        except (ValueError, AttributeError):
            reason = None
        if e.code == 400 and reason == "invalid_grant":
            error = SpotifyError("expired")
        else:
            error = SpotifyError({401: "refused", 403: "refused", 404: "no_device", 429: "rate_limited"}.get(
                e.code, "network"))
            error.status = e.code
    except Exception:  # timeouts, bad JSON: the text can hold the URL, so drop it
        error = SpotifyError("network")
    raise error from None


def login_link(client_id: str) -> tuple[str, str, str]:
    """(the link to open, the PKCE verifier, the state): keep the last two for finish_login."""
    verifier = secrets.token_urlsafe(48)[:64]
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    state = secrets.token_urlsafe(16)
    query = urlencode({"client_id": client_id, "response_type": "code", "redirect_uri": REDIRECT,
                       "code_challenge_method": "S256", "code_challenge": challenge, "state": state,
                       "scope": SCOPES}, quote_via=quote)
    return f"{AUTHORIZE}?{query}", verifier, state


def finish_login(client_id: str, pasted: str, verifier: str, state: str, *, opener=urllib.request.urlopen) -> str:
    """The pasted address of the page Spotify sent the browser to -> the refresh token."""
    query = parse_qs(urlsplit(pasted.strip()).query)
    if query.get("state") != [state] or "error" in query or len(query.get("code", [])) != 1:
        raise SpotifyError("refused")
    reply = _request("POST", TOKEN, opener=opener, form={
        "grant_type": "authorization_code", "code": query["code"][0], "client_id": client_id,
        "redirect_uri": REDIRECT, "code_verifier": verifier})
    if not reply or not reply.get("refresh_token"):
        raise SpotifyError("refused")
    return reply["refresh_token"]


class Spotify:
    def __init__(self, client_id: str, load_refresh: Callable[[], str], save_refresh: Callable[[str], object], *,
                 opener=urllib.request.urlopen, clock: Callable[[], datetime] = lambda: datetime.now(timezone.utc),
                 sleep: Callable[[float], None] = time.sleep, monotonic: Callable[[], float] = time.monotonic) -> None:
        self.client_id, self.load_refresh, self.save_refresh = client_id, load_refresh, save_refresh
        self.opener, self.clock, self.sleep, self.monotonic = opener, clock, sleep, monotonic
        self._deadline: float | None = None  # set during play(): every request fits in what's left
        self._access: tuple[str, datetime] | None = None

    def _timeout(self) -> float:
        if self._deadline is None:
            return TIMEOUT_S
        left = self._deadline - self.monotonic()
        if left <= 0:
            raise SpotifyError("no_device")
        return min(TIMEOUT_S, left)

    def _token(self) -> str:
        if self._access and self.clock() < self._access[1]:
            return self._access[0]
        try:
            refresh = self.load_refresh()
        except SecretError:
            raise SpotifyError("not_signed_in") from None
        reply = _request("POST", TOKEN, opener=self.opener, timeout=self._timeout(), form={
            "grant_type": "refresh_token", "refresh_token": refresh, "client_id": self.client_id}) or {}
        if "access_token" not in reply:
            raise SpotifyError("refused")
        if reply.get("refresh_token"):  # Spotify may hand out a new one; keep using the old one if not
            self.save_refresh(reply["refresh_token"])
        lasts = timedelta(seconds=int(reply.get("expires_in", 3600)) - 60)
        self._access = (reply["access_token"], self.clock() + lasts)
        return self._access[0]

    def _api(self, method: str, path: str, params: dict | None = None, body: dict | None = None) -> dict | None:
        url = API + path + (f"?{urlencode(params, quote_via=quote)}" if params else "")
        for attempt in (1, 2):
            try:
                token = self._token()
                return _request(method, url, body=body, token=token, opener=self.opener, timeout=self._timeout())
            except SpotifyError as err:
                if attempt == 1 and getattr(err, "status", None) == 401:
                    self._access = None  # revoked early: one fresh token, then give up
                    continue
                raise
        return None

    def find(self, query: str) -> tuple[str, str] | None:
        """(uri, display name) of the best match, or None. "playlist" in the words means a playlist,
        the owner's own first."""
        words = query.split()
        if any(fold(w) == "playlist" for w in words):
            name = " ".join(w for w in words if fold(w) not in ("playlist", "my"))
            return self._own_playlist(name) or self._search(name, "playlist")
        return self._search(query, "track")

    def _search(self, query: str, kind: str) -> tuple[str, str] | None:
        if not query.strip():
            return None
        if kind == "track":
            return self._track(query)
        found = (self._api("GET", "/search", {"q": query, "type": kind, "limit": 1}) or {}).get(kind + "s") or {}
        for item in found.get("items") or []:
            if item and valid_uri(item.get("uri", "")):
                return item["uri"], item.get("name", "")
        return None

    def _tracks(self, q: str) -> list[dict]:
        found = (self._api("GET", "/search", {"q": q, "type": "track", "limit": SEARCH_LIMIT}) or {}).get("tracks") or {}
        return [t for t in found.get("items") or [] if t and valid_uri(t.get("uri", ""))]

    def _track(self, query: str) -> tuple[str, str] | None:
        """The original song, not a karaoke, cover, sped-up or nightcore version, unless the words ask for one.
        "Title by Artist" searches with Spotify's field filters first; a title that only contains "by"
        ("Stand by Me") finds no such artist and falls back to the plain words."""
        title, artist = query, None
        split = re.fullmatch(r"(.+?)\s+by\s+(.+)", query.strip(), re.IGNORECASE)
        if split:
            title, artist = split[1].strip(), split[2].strip()
            best = _best_track(self._tracks(f"track:{title} artist:{artist}"), query, title, artist)
            if best:
                return best
        tracks = self._tracks(query)
        asked = {w.lower() for w in VERSION_WORDS.findall(query)}
        if asked and not any(asked <= _versions(t) for t in tracks):
            # no such version on Spotify: the plain title finds the original, which beats some other version
            plain = " ".join(w for w in VERSION_WORDS.sub(" ", query).split() if fold(w) not in FILLER)
            seen = {t["uri"] for t in tracks}
            tracks += [t for t in self._tracks(plain) if t["uri"] not in seen] if plain else []
        return _best_track(tracks, query, query if artist is None else title, None, allow_any_artist=True)

    def _own_playlist(self, name: str) -> tuple[str, str] | None:
        wanted = fold(name)
        if not wanted:
            return None
        for offset in range(0, MAX_PLAYLISTS, 50):
            page = self._api("GET", "/me/playlists", {"limit": 50, "offset": offset}) or {}
            for item in page.get("items") or []:
                if item and wanted in fold(item.get("name", "")) and valid_uri(item.get("uri", "")):
                    return item["uri"], item["name"]
            if not page.get("next"):
                break
        return None

    def play(self, uri: str, device_name: str) -> str:
        """Start `uri` on the computer called `device_name` (or the only open computer). Returns the
        device's name. Waits up to DEVICE_POLLS seconds for the Spotify app to appear."""
        if not valid_uri(uri):
            raise SpotifyError("refused")
        self._deadline = self.monotonic() + PLAY_DEADLINE_S
        try:
            device = self._wait_for(device_name)
            body = {"context_uri": uri} if uri.startswith("spotify:playlist:") else {"uris": [uri]}
            self._api("PUT", "/me/player/play", {"device_id": device["id"]}, body)
            return device["name"]
        finally:
            self._deadline = None

    def _wait_for(self, device_name: str) -> dict:
        """The device named like this computer. Only when it never shows up, the only open computer:
        another computer already in the list must not win while this one's app is still starting."""
        computers: list[dict] = []
        for poll in range(DEVICE_POLLS):
            found = (self._api("GET", "/me/player/devices") or {}).get("devices") or []
            named = [d for d in found if d.get("id") and d.get("name", "").casefold() == device_name.casefold()]
            if named:
                return named[0]
            computers = [d for d in found if d.get("id") and d.get("type", "").casefold() == "computer"]
            if poll == DEVICE_POLLS - 1 or self.monotonic() + 1 >= self._deadline:
                break
            self.sleep(1)
        if len(computers) == 1:
            return computers[0]
        raise SpotifyError("no_device")


FILLER = {"by", "the", "a", "version", "song"}  # words that never name the song


def _versions(t: dict) -> set[str]:
    """The version words in a track's title, album and artists."""
    artists = " ".join(a.get("name", "") for a in t.get("artists") or [])
    text = f"{t.get('name', '')} {(t.get('album') or {}).get('name', '')} {artists}"
    return {w.lower() for w in VERSION_WORDS.findall(text)}


def _tokens(text: str) -> list[str]:
    return re.findall(r"\w+", fold(text))


def _best_track(tracks: list[dict], query: str, title: str, artist: str | None, *,
                allow_any_artist: bool = False) -> tuple[str, str] | None:
    """Spotify's order, re-ranked: the named artist; every word of the song in its title or artists (so a
    nightcore of another song can't win); an artist the owner's words name ("Skyfall Adele"); no unasked-for
    version words, then the asked-for ones; the exact title; an album or single over a compilation. With an artist named, other artists don't count."""
    asked = {w.lower() for w in VERSION_WORDS.findall(query)}

    def artists(t: dict) -> list[str]:
        return [a.get("name", "") for a in t.get("artists") or []]

    wanted = set(_tokens(VERSION_WORDS.sub(" ", query))) - FILLER
    query_words = f" {' '.join(_tokens(query))} "

    def rank(pair: tuple[int, dict]) -> tuple:
        index, t = pair
        present = _versions(t)
        have = {w.removesuffix("s") for w in _tokens(f"{t.get('name', '')} {' '.join(artists(t))}")}
        has_all = {w.removesuffix("s") for w in wanted} <= have  # "starship" finds "Starships"
        artist_said = any(_tokens(a) and f" {' '.join(_tokens(a))} " in query_words for a in artists(t))
        return (artist is not None and any(fold(artist) == fold(a) for a in artists(t)),
                has_all, artist_said, not present - asked, asked <= present, fold(t.get("name", "")) == fold(title),
                (t.get("album") or {}).get("album_type") != "compilation", -index)

    candidates = list(enumerate(tracks))
    if artist is not None and not allow_any_artist:
        candidates = [(i, t) for i, t in candidates if any(fold(artist) == fold(a) for a in artists(t))]
    if not candidates:
        return None
    best = max(candidates, key=rank)[1]
    names = artists(best)
    return best["uri"], f"{best.get('name', '')} by {names[0]}" if names else best.get("name", "")
