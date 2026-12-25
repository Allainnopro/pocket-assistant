"""Telegram, the phone side: a small Bot API client (stdlib only) and a renderer that makes
message text safe.

Not `telegram.py`: that would read as the python-telegram-bot library, which this replaces
for four calls. The bot token sits in every request URL, so no URL, and no exception text
that could hold one, ever leaves this module.
"""

from __future__ import annotations

import html
import json
import re
import time
import urllib.error
import urllib.request
from typing import Literal
from urllib.parse import urlsplit

API = "https://api.telegram.org/bot{token}/{method}"
LIMIT = 3800  # UTF-16 units per message; Telegram's limit is 4,096
MAX_URL = 500
MAX_WAIT_S = 30

Kind = Literal["network", "blocked", "bad_request", "rate_limited", "bad_token"]


class TelegramError(Exception):
    def __init__(self, kind: Kind, retry_after: int | None = None) -> None:
        super().__init__(f"Telegram: {kind}")
        self.kind, self.retry_after = kind, retry_after


def _kind(code: int) -> Kind:
    return {403: "blocked", 401: "bad_token", 404: "bad_token", 400: "bad_request", 429: "rate_limited"}.get(
        code, "network")


def call(token: str, method: str, params: dict, *, timeout: float = 15, opener=urllib.request.urlopen) -> dict:
    """POST one Bot API method; returns its `result`. Raises TelegramError (never with the URL)."""
    request = urllib.request.Request(API.format(token=token, method=method), data=json.dumps(params).encode(),
                                     headers={"Content-Type": "application/json"})
    error = None
    try:
        with opener(request, timeout=timeout) as response:  # noqa: S310 - fixed https API URL
            return json.loads(response.read())["result"]
    except urllib.error.HTTPError as e:
        try:
            retry = json.loads(e.read()).get("parameters", {}).get("retry_after")
        except (ValueError, AttributeError):
            retry = None
        error = TelegramError(_kind(e.code), retry if isinstance(retry, int) else None)
    except Exception:  # URLError, timeouts, bad JSON: their text can hold the URL, so drop it
        error = TelegramError("network")
    raise error from None


def _plain(html_text: str) -> str:
    return html.unescape(re.sub(r"<[^>]+>", "", html_text))


def send(token: str, chat_id: int, html_text: str, *, buttons: list[str] | None = None,
         opener=urllib.request.urlopen, api=None) -> None:
    """Send one message. HTML that Telegram can't parse goes again as plain text; a rate limit
    is waited out once. Other errors raise, so the caller can retry later.
    `api` replaces `call` (the bot passes its own, a fake in tests)."""
    api = api or (lambda token_, method, params: call(token_, method, params, opener=opener))
    params: dict = {"chat_id": chat_id, "text": html_text, "parse_mode": "HTML",
                    "link_preview_options": {"is_disabled": True}}  # an email's sender would choose the preview
    if buttons:
        params["reply_markup"] = {"keyboard": [[{"text": b} for b in buttons]], "resize_keyboard": True,
                                  "is_persistent": True}
    for attempt in (1, 2):
        try:
            api(token, "sendMessage", params)
            return
        except TelegramError as err:
            if attempt == 2:
                raise
            if err.kind == "bad_request" and "parse_mode" in params:
                params = {k: v for k, v in params.items() if k != "parse_mode"} | {"text": _plain(html_text)}
            elif err.kind == "rate_limited":
                time.sleep(min(err.retry_after or 1, MAX_WAIT_S))
            else:
                raise


def esc(text: str) -> str:
    return html.escape(text, quote=True)


def defang(text: str) -> str:
    """Telegram links bare domains, emails and @handles in any message text, so a word joiner
    (U+2060, invisible) goes after their dots and @: for text an email's sender chose."""
    from .extraction import LINK_LIKE

    return LINK_LIKE.sub(lambda m: m[0].replace(".", ".⁠").replace("@", "@⁠"), text)


def _host(url: str) -> str | None:
    """The punycode host of a safe http(s) link, or None."""
    if len(url) > MAX_URL or re.search(r'[\s"<>]', url):
        return None
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        return None
    try:
        return parts.hostname.encode("idna").decode("ascii")
    except UnicodeError:
        return None


def link(url: str, label: str) -> str:
    """A link with its real host beside it (lookalike letters show as xn--), or just the label."""
    host = _host(url)
    if host is None:
        return esc(label)
    return f'<a href="{esc(url)}">{esc(label)}</a> · {host}'


def utf16_len(text: str) -> int:
    return len(text.encode("utf-16-le")) // 2


def _cap(item: str) -> str:
    if utf16_len(item) <= LIMIT:
        return item
    while utf16_len(item) > LIMIT - 1:
        item = item[: len(item) - max(1, (utf16_len(item) - LIMIT) // 2)]
    return item + "…"


def split(items: list[str], header: str = "", sep: str = "\n\n") -> list[str]:
    """Join items into messages under LIMIT, breaking only between items."""
    messages, current = [], header
    for item in map(_cap, items):
        joined = f"{current}{sep}{item}" if current else item
        if utf16_len(joined) <= LIMIT:
            current = joined
        else:
            messages.append(current)
            current = item
    if current:
        messages.append(current)
    return messages
