"""YouTube lookup: fake fetch only, no network."""

import io
import json
import urllib.error
from urllib.parse import parse_qs, urlparse

import pytest

from assistant.youtube import Video, YouTubeError, find_video, search_url, watch_url

KEY = "AIza" + "Sy9_-" * 7


def reply(*items):
    return json.dumps({"items": list(items)}).encode()


def item(vid="dQw4w9WgXcQ", title="Song"):
    return {"id": {"videoId": vid}, "snippet": {"title": title}}


def test_request_url_and_video():
    seen = []

    def fetch(url, timeout):
        seen.append((url, timeout))
        return reply(item())

    assert find_video("Để Ai Cần B-Ray", KEY, fetch) == Video("dQw4w9WgXcQ", "Song")
    url, timeout = seen[0]
    assert timeout == 5
    q = parse_qs(urlparse(url).query)
    assert q == {"part": ["snippet"], "type": ["video"], "maxResults": ["1"], "q": ["Để Ai Cần B-Ray"], "key": [KEY]}
    assert "q=%C4%90%E1%BB%83%20Ai%20C%E1%BA%A7n%20B-Ray" in url


def test_empty_and_bad_id_give_none():
    assert find_video("x", KEY, lambda u, t: reply()) is None
    assert find_video("x", KEY, lambda u, t: reply(item(vid="short"))) is None
    assert find_video("x", KEY, lambda u, t: reply(item(vid="abcdefghi!k"))) is None


def test_errors_never_carry_the_key():
    def quota(url, t):
        raise urllib.error.HTTPError(url, 403, "Forbidden", {}, io.BytesIO(b""))

    def down(url, t):
        raise OSError(f"failed {url}")

    for fetch, reason in [(quota, "quota or key refused"), (down, "network"), (lambda u, t: b"not json", "bad response"),
                          (lambda u, t: b'{"items":[{}]}', "bad response")]:
        with pytest.raises(YouTubeError) as e:
            find_video("x", KEY, fetch)
        assert e.value.reason == reason
        assert KEY not in str(e.value) and KEY not in repr(e.value)


def test_urls():
    assert watch_url("dQw4w9WgXcQ") == "https://www.youtube.com/watch?v=dQw4w9WgXcQ"
    assert search_url("Để Ai Cần") == "https://www.youtube.com/results?search_query=%C4%90%E1%BB%83%20Ai%20C%E1%BA%A7n"
