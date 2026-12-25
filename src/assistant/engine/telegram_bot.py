"""The Telegram bot: pairing to the owner's one chat, four fixed commands, and the thread that
long-polls Telegram (the VM has no public address, so Telegram can't call it).

Pairing works like devices.py: Settings shows a 6-digit code (stored hashed, 10 minutes, 5
tries) and the owner sends `/start <code>` from a private chat. After that, updates from any
other chat are dropped without a reply. Commands are an exact-match table built by code from
the database; the bot never calls the AI and never shows an email's body.
"""

from __future__ import annotations

import hashlib
import hmac
import logging
import re
import secrets
import threading
from datetime import datetime, timedelta
from typing import Callable

from .. import notify
from ..costs import local_period
from ..notify import TelegramError, defang, esc, link, split
from ..store import Store
from .api_deps import ApiContext, sender_name, today_in_hcmc
from .api_emails import URGENT_SQL, urgent_since
from .api_opportunities import OPEN, ROW_COLUMNS
from .api_spotify import spotify_state
from .remote import queue_remote
from .logs import LOGGER_NAME

CODE_TTL = timedelta(minutes=10)
MAX_TRIES = 5
CHAT_KEY, OFFSET_KEY, BLOCKED_KEY = "telegram_chat_id", "telegram_offset", "telegram_blocked"
HASH_KEY, EXPIRES_KEY, TRIES_KEY = "telegram_code_hash", "telegram_code_expires_at", "telegram_code_tries"
BUTTONS = ["/today", "/deadlines", "/urgent", "/status"]
NOT_PAIRED = "That code didn't work. Make a new one in the dashboard: Settings → Telegram → Pair."
HINT = "Try /today, /deadlines, /urgent or /status, or tell me what to do on your laptop (remote mode)."
FLAGGED = "(flagged email: it tried to instruct the AI; see the dashboard)"
DEADLINE_DAYS = 7
MAX_URGENT = 20
POLL_TIMEOUT_S = 50
BACKOFF_START, BACKOFF_MAX = timedelta(seconds=5), timedelta(minutes=5)

log = logging.getLogger(LOGGER_NAME)
Reply = Callable[[int, str, "list[str] | None"], None]


def _hash(code: str) -> str:
    return hashlib.sha256(code.encode()).hexdigest()


def new_code(store: Store, now_utc: datetime) -> tuple[str, datetime]:
    """A new code replaces an unused one, and its tries start over."""
    code = f"{secrets.randbelow(1_000_000):06d}"
    expires = now_utc + CODE_TTL
    with store.transaction():
        for key, value in ((HASH_KEY, _hash(code)), (EXPIRES_KEY, expires.isoformat()), (TRIES_KEY, "0")):
            store.conn.execute("INSERT INTO state (key, value) VALUES (?, ?) "
                               "ON CONFLICT(key) DO UPDATE SET value = excluded.value", (key, value))
    return code, expires


def _redeem(store: Store, code: str, chat_id: int, now_utc: datetime) -> bool:
    """One try at the waiting code, counted in the same transaction as the check."""
    keys = (HASH_KEY, EXPIRES_KEY, TRIES_KEY)
    with store.transaction():
        state = dict(store.conn.execute("SELECT key, value FROM state WHERE key IN (?, ?, ?)", keys).fetchall())
        if HASH_KEY not in state or now_utc > datetime.fromisoformat(state[EXPIRES_KEY]):
            ok, clear = False, True
        elif hmac.compare_digest(_hash(code), state[HASH_KEY]):
            ok, clear = True, True
            store.conn.execute("INSERT INTO state (key, value) VALUES (?, ?) "
                               "ON CONFLICT(key) DO UPDATE SET value = excluded.value", (CHAT_KEY, str(chat_id)))
            store.conn.execute("DELETE FROM state WHERE key = ?", (BLOCKED_KEY,))
        else:
            tries = int(state[TRIES_KEY]) + 1
            ok, clear = False, tries >= MAX_TRIES
            if not clear:
                store.conn.execute("UPDATE state SET value = ? WHERE key = ?", (str(tries), TRIES_KEY))
        if clear:
            store.conn.execute("DELETE FROM state WHERE key IN (?, ?, ?)", keys)
    return ok


def _opportunity(row) -> str:
    due = f" · due {row['deadline']}" if row["deadline"] else ""
    return f"• {link(row['url'] or '', row['title'])}{due} · {row['score']}"


def _today(store: Store, ctx: ApiContext, now_utc: datetime) -> list[str]:
    from .api_overview import today

    t = today(None, ctx, store)
    c = t.counts
    lines = [f"New today {c.new_today} · Deadlines this week {c.deadlines_this_week} · Starred {c.starred}"]
    if t.top_picks:
        lines.append("<b>Top picks</b>\n" + "\n".join(
            f"• {link(p.url or '', p.title)}" + (f" · due {p.deadline}" if p.deadline else "") for p in t.top_picks))
    if t.needs_action:
        lines.append(f"{len(t.needs_action)} email(s) ask for action: see /urgent or the dashboard.")
    return split(lines, "<b>Today</b>")


def _deadlines(store: Store, ctx: ApiContext, now_utc: datetime) -> list[str]:
    day = today_in_hcmc(ctx)
    rows = store.conn.execute(
        f"SELECT {ROW_COLUMNS} FROM opportunities WHERE {OPEN} AND deadline BETWEEN :today AND :last "
        "ORDER BY deadline, score DESC, id",
        {"today": day.isoformat(), "last": (day + timedelta(days=DEADLINE_DAYS - 1)).isoformat()}).fetchall()
    if not rows:
        return [f"No deadlines in the next {DEADLINE_DAYS} days."]
    return split([_opportunity(r) for r in rows], f"<b>Deadlines, next {DEADLINE_DAYS} days</b>")


def email_line(sender: str | None, subject: str) -> str:
    """Both are the sender's own words, so they can't become links."""
    who = f"<b>{esc(defang(sender))}</b>: " if sender is not None else ""
    return f"• {who}{esc(defang(subject))}"


def urgent_lines(rows) -> list[str]:
    """Sender name and subject only: never the body, never an address. A mail that tried to instruct
    the AI shows no words at all."""
    return [email_line(None, FLAGGED) if r["injection_flag"] else
            email_line(sender_name(r["sender"], r["sender_domain"]), r["subject"]) for r in rows]


def _urgent(store: Store, ctx: ApiContext, now_utc: datetime) -> list[str]:
    rows = store.conn.execute(
        f"SELECT m.sender, m.sender_domain, m.subject, m.injection_flag FROM mail_items m WHERE {URGENT_SQL} "
        f"ORDER BY m.received_at DESC LIMIT {MAX_URGENT}", {"urgent_since": urgent_since(ctx.clock)}).fetchall()
    if not rows:
        return ["No urgent emails."]
    return split(urgent_lines(rows), "<b>Urgent emails</b>")


def _status(store: Store, ctx: ApiContext, now_utc: datetime) -> list[str]:
    month, day = local_period(now_utc)
    month_usd, _ = store.llm_spent(month, day)
    problems = ", ".join(sorted(ctx.bus.problems())) or "none"
    last = store.get_state("last_ok_check_at") or "never"
    signed_in, renew_by, expired = spotify_state(store, now_utc)
    music = ("expired: sign in again" if expired else f"connected until {renew_by}") if signed_in else "not set up"
    return [f"<b>Status</b>\nLast sync: {esc(last)}\nProblems: {esc(problems)}\n"
            f"AI spend this month: ${month_usd:.2f} of ${ctx.cfg.llm.caps.monthly_soft_usd:.2f}\n"
            f"Spotify: {music}"]


COMMANDS = {"/today": _today, "/deadlines": _deadlines, "/urgent": _urgent, "/status": _status}


def handle(update: dict, store: Store, ctx: ApiContext, reply: Reply, now_utc: datetime) -> None:
    message = update.get("message") or {}
    chat = message.get("chat") or {}
    chat_id, text = chat.get("id"), (message.get("text") or "").strip()
    if not isinstance(chat_id, int):
        return
    paired = store.get_state(CHAT_KEY)
    if paired is None:
        if chat.get("type") != "private" or not text.startswith("/start"):
            return
        found = re.fullmatch(r"/start(?:@\w+)?\s+(\d{6})", text)
        if found and _redeem(store, found[1], chat_id, now_utc):
            reply(chat_id, "Paired. I'll send urgent emails and deadlines here. " + HINT, BUTTONS)
        else:
            reply(chat_id, NOT_PAIRED, None)
        return
    if str(chat_id) != paired:
        return  # Review Focus 1: no reply, no state change
    command = text.split()[0].split("@")[0].lower() if text else ""
    if command in COMMANDS:
        parts = COMMANDS[command](store, ctx, now_utc)
    elif text and not text.startswith("/"):
        parts = [esc(queue_remote(store, ctx, text))]  # remote mode: the laptop runs it, if switched on there
    else:
        parts = [HINT]
    for part in parts:
        reply(chat_id, part, BUTTONS)


class TelegramBot(threading.Thread):
    """Long-polls Telegram and answers. Its own database connection; stops with the engine."""

    def __init__(self, ctx: ApiContext, token: str, *, call=notify.call, store: Store | None = None) -> None:
        super().__init__(name="telegram", daemon=True)
        self.ctx, self.token, self.call = ctx, token, call
        self.store = store
        self.backoff = BACKOFF_START

    def _reply(self, chat_id: int, text: str, buttons: list[str] | None) -> None:
        notify.send(self.token, chat_id, text, buttons=buttons, api=self.call)
        if self.store.get_state(BLOCKED_KEY):  # a reply got through: they pressed Start again
            self.store.set_state(BLOCKED_KEY, None)

    def poll_once(self) -> float:
        """One getUpdates round. Returns how long to wait before the next (0: at once)."""
        offset = self.store.get_state(OFFSET_KEY)
        params = {"timeout": POLL_TIMEOUT_S, "allowed_updates": ["message"]}
        if offset is not None:
            params["offset"] = int(offset) + 1
        try:
            updates = self.call(self.token, "getUpdates", params, timeout=POLL_TIMEOUT_S + 10)
            for upd in updates:
                try:
                    handle(upd, self.store, self.ctx, self._reply, self.ctx.clock())
                except TelegramError as err:
                    if err.kind == "blocked":
                        self.store.set_state(BLOCKED_KEY, "1")
                    elif err.kind != "bad_request":
                        raise  # network trouble: this update is handled again (at least once)
                except Exception as exc:  # a bug or a strange update must not stop the bot, or come back
                    log.error(f"telegram update skipped: {type(exc).__name__}")
                self.store.set_state(OFFSET_KEY, str(upd["update_id"]))
        except TelegramError as err:
            wait = self.backoff
            self.backoff = min(self.backoff * 2, BACKOFF_MAX)
            problem = "bad_token" if err.kind == "bad_token" else "unreachable"
            self.ctx.bus.report("telegram", problem)
            return (BACKOFF_MAX if problem == "bad_token" else wait).total_seconds()
        self.backoff = BACKOFF_START
        self.ctx.bus.report("telegram", None)
        return 0

    def run(self) -> None:
        own = self.store is None
        if own:
            self.store = Store(self.ctx.cfg.db_path, any_thread=True)
        try:
            try:
                self.call(self.token, "setMyCommands", {"commands": [
                    {"command": c[1:], "description": d} for c, d in zip(BUTTONS, (
                        "Counts and top picks", "Deadlines in the next 7 days", "Urgent emails", "Engine status"))]})
            except TelegramError:
                pass  # the menu is a nicety; the poll loop reports real trouble
            while not self.ctx.stop.is_set():
                try:
                    wait = self.poll_once()
                except Exception as exc:  # a locked database, a bug: report it, wait, try again
                    log.error(f"telegram bot error: {type(exc).__name__}")
                    self.ctx.bus.report("telegram", "bot_error")
                    wait = BACKOFF_MAX.total_seconds()
                self.ctx.stop.wait(wait)
        finally:
            if own:
                self.store.close()

