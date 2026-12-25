import io
import json
import urllib.error

import pytest

from assistant.notify import LIMIT, TelegramError, call, esc, link, send, split, utf16_len

TOKEN = "123456789:" + "A" * 35


class FakeOpener:
    """Records requests; answers each with the next reply (a dict, or an exception to raise)."""

    def __init__(self, *replies):
        self.replies, self.requests = list(replies), []

    def __call__(self, request, timeout):
        self.requests.append((request.full_url, json.loads(request.data), timeout))
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return io.BytesIO(json.dumps(reply).encode())


def http_error(code, body):
    return urllib.error.HTTPError(f"https://api.telegram.org/bot{TOKEN}/x", code, "err", {},
                                  io.BytesIO(json.dumps(body).encode()))


def test_call_posts_json_and_returns_the_result():
    opener = FakeOpener({"ok": True, "result": {"id": 1}})
    assert call(TOKEN, "getMe", {"a": 1}, opener=opener) == {"id": 1}
    assert opener.requests[0][:2] == (f"https://api.telegram.org/bot{TOKEN}/getMe", {"a": 1})


@pytest.mark.parametrize("error,kind", [
    (http_error(403, {"ok": False, "description": "Forbidden: bot was blocked by the user"}), "blocked"),
    (http_error(401, {"ok": False, "description": "Unauthorized"}), "bad_token"),
    (http_error(404, {"ok": False, "description": "Not Found"}), "bad_token"),
    (http_error(400, {"ok": False, "description": "Bad Request: can't parse entities"}), "bad_request"),
    (http_error(502, {"ok": False}), "network"),
    (urllib.error.URLError(f"no route to https://api.telegram.org/bot{TOKEN}/x"), "network"),
    (TimeoutError("timed out"), "network"),
])
def test_errors_get_a_kind_and_never_carry_the_token(error, kind):
    with pytest.raises(TelegramError) as raised:
        call(TOKEN, "sendMessage", {}, opener=FakeOpener(error))
    assert raised.value.kind == kind
    assert TOKEN not in str(raised.value) and "api.telegram.org/bot" not in str(raised.value)
    assert raised.value.__cause__ is None and raised.value.__suppress_context__


def test_rate_limit_carries_retry_after():
    body = {"ok": False, "description": "Too Many Requests", "parameters": {"retry_after": 7}}
    with pytest.raises(TelegramError) as raised:
        call(TOKEN, "sendMessage", {}, opener=FakeOpener(http_error(429, body)))
    assert (raised.value.kind, raised.value.retry_after) == ("rate_limited", 7)


def test_send_uses_html_without_previews_and_a_command_keyboard():
    opener = FakeOpener({"ok": True, "result": {}})
    send(TOKEN, 42, "<b>hi</b>", buttons=["/today", "/status"], opener=opener)
    body = opener.requests[0][1]
    assert body["chat_id"] == 42 and body["parse_mode"] == "HTML" and body["text"] == "<b>hi</b>"
    assert body["link_preview_options"] == {"is_disabled": True}
    assert body["reply_markup"]["keyboard"] == [[{"text": "/today"}, {"text": "/status"}]]


def test_send_falls_back_to_plain_text_once_on_bad_request():
    opener = FakeOpener(http_error(400, {"ok": False, "description": "can't parse"}), {"ok": True, "result": {}})
    send(TOKEN, 42, "<b>a &amp; b</b>", opener=opener)
    plain = opener.requests[1][1]
    assert plain["text"] == "a & b" and "parse_mode" not in plain


def test_send_waits_once_on_rate_limit(monkeypatch):
    waited = []
    monkeypatch.setattr("assistant.notify.time.sleep", waited.append)
    body = {"ok": False, "parameters": {"retry_after": 3}}
    opener = FakeOpener(http_error(429, body), {"ok": True, "result": {}})
    send(TOKEN, 42, "x", opener=opener)
    assert waited == [3] and len(opener.requests) == 2
    with pytest.raises(TelegramError):
        send(TOKEN, 42, "x", opener=FakeOpener(http_error(429, body), http_error(429, body)))


def test_esc_escapes_markup():
    assert esc('<a href="x">&') == "&lt;a href=&quot;x&quot;&gt;&amp;"


def test_link_shows_the_host_and_drops_unsafe_urls():
    assert link("https://devpost.com/x?a=1&b=2", "Hack <1>") == (
        '<a href="https://devpost.com/x?a=1&amp;b=2">Hack &lt;1&gt;</a> · devpost.com')
    assert link("https://пример.com/a", "t").endswith("· xn--e1afmkfd.com")
    for bad in ["javascript:alert(1)", "tg://resolve?domain=x", "data:text/html,x", "https:///nohost",
                "https://x.com/" + "a" * 500, 'https://x.com/"onmouseover']:
        assert link(bad, "t") == "t", bad


def test_split_counts_utf16_and_splits_only_between_items():
    item = "Cuộc thi 🚀 " * 40  # emoji are 2 UTF-16 units
    msgs = split([item] * 20, header="<b>Deadlines</b>")
    assert len(msgs) > 1 and msgs[0].startswith("<b>Deadlines</b>")
    assert all(utf16_len(m) <= LIMIT for m in msgs)
    assert sum(m.count("Cuộc thi 🚀 " * 40) for m in msgs) == 20


def test_split_caps_an_oversized_item():
    msgs = split(["x" * 10_000])
    assert len(msgs) == 1 and utf16_len(msgs[0]) <= LIMIT and msgs[0].endswith("…")


def test_split_with_its_own_separator():
    assert split(["a", "b"], "h", sep="\n") == ["h\na\nb"]
