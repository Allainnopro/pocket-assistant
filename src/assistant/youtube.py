"""Find one YouTube video for a spoken-style query (Data API search.list).

Stdlib only; `fetch` is injectable so tests never touch the network. The key is in the
request URL, so no error text here ever includes that URL or the response body.
"""

from __future__ import annotations

import json
import re
import urllib.error
import urllib.request
from collections.abc import Callable
from typing import NamedTuple
from urllib.parse import quote, urlencode

API = "https://www.googleapis.com/youtube/v3/search"
TIMEOUT = 5.0
_ID = re.compile(r"[A-Za-z0-9_-]{11}")


class Video(NamedTuple):
    video_id: str
    title: str


class YouTubeError(Exception):
    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


def _urlopen(url: str, timeout: float) -> bytes:
    with urllib.request.urlopen(url, timeout=timeout) as r:  # noqa: S310 - fixed https API URL
        return r.read()


def watch_url(video_id: str) -> str:
    return f"https://www.youtube.com/watch?v={video_id}"


def search_url(query: str) -> str:
    return f"https://www.youtube.com/results?search_query={quote(query)}"


def find_video(query: str, key: str, fetch: Callable[[str, float], bytes] = _urlopen) -> Video | None:
    params = {"part": "snippet", "type": "video", "maxResults": 1, "q": query, "key": key}
    try:
        raw = fetch(f"{API}?{urlencode(params, quote_via=quote)}", TIMEOUT)
    except urllib.error.HTTPError as e:
        raise YouTubeError("quota or key refused" if e.code == 403 else f"http {e.code}") from None
    except Exception:  # network/timeout: the exception text can hold the URL, so drop it
        raise YouTubeError("network") from None
    try:
        items = json.loads(raw).get("items")
        if not items:
            return None
        item = items[0]
        video_id, title = item["id"]["videoId"], item["snippet"]["title"]
    except (ValueError, KeyError, TypeError, AttributeError):
        raise YouTubeError("bad response") from None
    return Video(video_id, title) if isinstance(video_id, str) and _ID.fullmatch(video_id) else None
