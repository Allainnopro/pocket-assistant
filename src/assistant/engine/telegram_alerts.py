"""Alerts on Telegram: urgent emails at once (sender and subject only), and deadlines of starred
or well-scored opportunities when they are 0 to 2 days away, held during quiet hours.

An alert is recorded in `telegram_alerts` only after Telegram accepts its message, so a failed
send is retried by the next run, and a sent one never goes again.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Callable

from .. import notify
from ..config import Config
from ..costs import TIMEZONE
from ..errors import SecretError
from ..notify import LIMIT, TelegramError, utf16_len
from ..store import Store
from ..vault import load
from .api_emails import URGENT_SQL, urgent_since
from .api_opportunities import OPEN, ROW_COLUMNS
from .events import EventBus
from .telegram_bot import BLOCKED_KEY, CHAT_KEY, _opportunity, urgent_lines

ALERT_EVERY = timedelta(minutes=5)
DEADLINE_DAYS = 2  # today and the next two days
QUIET_FROM, QUIET_UNTIL = 23, 7  # local hours: deadlines wait, urgent emails don't


def pending(store: Store, cfg: Config, now_utc: datetime) -> tuple[list, list]:
    """(urgent emails, due deadlines) not alerted yet."""
    emails = store.conn.execute(
        f"""SELECT m.message_id, m.sender, m.sender_domain, m.subject, m.injection_flag FROM mail_items m
            WHERE {URGENT_SQL}
            AND NOT EXISTS (SELECT 1 FROM telegram_alerts a WHERE a.kind = 'email' AND a.ref = m.message_id)
            ORDER BY m.received_at""", {"urgent_since": urgent_since(lambda: now_utc)}).fetchall()
    local = now_utc.astimezone(TIMEZONE)
    if local.hour >= QUIET_FROM or local.hour < QUIET_UNTIL:
        return emails, []
    day = local.date()
    deadlines = store.conn.execute(
        f"""SELECT {ROW_COLUMNS} FROM opportunities WHERE {OPEN} AND deadline BETWEEN :today AND :last
            AND (starred = 1 OR score >= :for_you)
            AND NOT EXISTS (SELECT 1 FROM telegram_alerts a
                            WHERE a.kind = 'deadline' AND a.ref = CAST(opportunities.id AS TEXT) || '|' || deadline)
            ORDER BY deadline, score DESC, id""",
        {"today": day.isoformat(), "last": (day + timedelta(days=DEADLINE_DAYS)).isoformat(),
         "for_you": cfg.dashboard.for_you_min_score}).fetchall()
    return emails, deadlines


def _chunks(header: str, lines: list[str], refs: list[str]):
    """(message, refs in it): messages under LIMIT, split between lines, so each is recorded on its own."""
    text, held = header, []
    for line, ref in zip(lines, refs):
        if held and utf16_len(f"{text}\n{line}") > LIMIT:
            yield text, held
            text, held = header, []
        text, held = f"{text}\n{line}", held + [ref]
    if held:
        yield text, held


class AlertJob:
    def __init__(self, store: Store, cfg: Config, bus: EventBus, say: Callable[[str], None], *,
                 token_loader: Callable[[], str | None] = lambda: load("telegram"), sender=notify.send) -> None:
        self.store, self.cfg, self.bus, self.say = store, cfg, bus, say
        self.token_loader, self.sender = token_loader, sender

    def __call__(self, now: datetime) -> None:
        chat = self.store.get_state(CHAT_KEY)
        if chat is None or self.store.get_state(BLOCKED_KEY):
            return
        try:
            token = self.token_loader()
        except SecretError:
            return
        if not token:
            return
        emails, deadlines = pending(self.store, self.cfg, now)
        batches = [("email", "<b>Urgent email</b>", urgent_lines(emails), [r["message_id"] for r in emails]),
                   ("deadline", "<b>Deadline soon</b>", [_opportunity(r) for r in deadlines],
                    [f"{r['id']}|{r['deadline']}" for r in deadlines])]
        for kind, header, lines, refs in batches:
            for text, held in _chunks(header, lines, refs):
                try:
                    self.sender(token, int(chat), text)
                except TelegramError as err:
                    if err.kind == "blocked":
                        self.store.set_state(BLOCKED_KEY, "1")
                        return
                    if err.kind != "bad_request":  # bad_request already fell back to plain text: don't loop
                        self.bus.report("telegram", "unreachable")
                        return
                with self.store.transaction():
                    self.store.conn.executemany(
                        "INSERT OR IGNORE INTO telegram_alerts (kind, ref, sent_at) VALUES (?, ?, ?)",
                        [(kind, ref, now.isoformat()) for ref in held])
