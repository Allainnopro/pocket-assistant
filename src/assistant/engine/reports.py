"""Template reports (M6 part 2c): a morning briefing, an evening wrap-up and a weekly review, built by code from
the database and delivered by presence (the PC the owner is using, else Telegram). Each goes once; a missed time
is sent later the same day (week), never after. AI-written wording is M8.
"""

from __future__ import annotations

from datetime import date, datetime, time, timedelta, timezone
from typing import Callable

from ..config import Config
from ..costs import TIMEZONE, local_period
from ..notify import esc, split
from ..store import Store
from .api_deps import utc_text
from .api_emails import URGENT_SQL
from .api_opportunities import OPEN, ROW_COLUMNS
from .events import EventBus
from .presence import deliver
from .telegram_alerts import QUIET_FROM, QUIET_UNTIL, telegram_sender
from .telegram_bot import _opportunity, urgent_lines

REPORT_EVERY = timedelta(minutes=5)
DAILY = {"morning": time(7, 30), "evening": time(21, 30)}
WEEKLY_DAY, WEEKLY_AT = 6, time(20, 0)  # Sunday
SOON_DAYS = 2
TOP = 5


def due(db: Store, now: datetime) -> list[tuple[str, str]]:
    """(kind, period) of the reports whose time has come and that weren't sent yet; none in quiet hours."""
    local = now.astimezone(TIMEZONE)
    if local.hour >= QUIET_FROM or local.hour < QUIET_UNTIL:
        return []
    wanted = [(kind, local.date().isoformat()) for kind, at in DAILY.items() if local.time() >= at]
    if local.weekday() == WEEKLY_DAY and local.time() >= WEEKLY_AT:
        wanted.append(("weekly", (local.date() - timedelta(days=local.weekday())).isoformat()))
    sent = {(r["kind"], r["period"]) for r in db.conn.execute("SELECT kind, period FROM reports_sent").fetchall()}
    return [w for w in wanted if w not in sent]


def _rows(db: Store, where: str, params: dict, order: str = "deadline, score DESC, id", limit: int = TOP):
    return db.conn.execute(f"SELECT {ROW_COLUMNS} FROM opportunities WHERE {where} ORDER BY {order} LIMIT {limit}",
                           params).fetchall()


def _count(db: Store, where: str, params: dict) -> int:
    return db.conn.execute(f"SELECT COUNT(*) FROM opportunities WHERE {where}", params).fetchone()[0]


def _n(count: int, word: str) -> str:
    return f"{count} {word}{'' if count == 1 else 's'}"


def _section(title: str, lines: list[str], empty: str) -> str:
    return f"<b>{esc(title)}</b>\n" + ("\n".join(lines) if lines else esc(empty))


def _sql_utc(moment: datetime) -> str:
    """As SQLite's datetime('now') writes first_seen_at: UTC, no zone."""
    return moment.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


def _morning(db: Store, cfg: Config, now: datetime, day: date) -> tuple[str, list[str]]:
    params = {"today": day.isoformat(), "for_you": cfg.dashboard.for_you_min_score}
    last = db.conn.execute("SELECT MAX(sent_at) FROM reports_sent WHERE kind = 'morning'").fetchone()[0]
    since = _sql_utc(datetime.fromisoformat(last)) if last else utc_text(day - timedelta(days=1))
    soon = _rows(db, f"{OPEN} AND deadline BETWEEN :today AND :last",
                 {**params, "last": (day + timedelta(days=SOON_DAYS)).isoformat()})
    picks = _rows(db, f"{OPEN} AND score >= :for_you AND first_seen_at >= :since", {**params, "since": since},
                  "score DESC, id")
    mail = db.conn.execute(
        f"SELECT m.sender, m.sender_domain, m.subject, m.injection_flag FROM mail_items m WHERE {URGENT_SQL} "
        f"ORDER BY m.received_at DESC LIMIT {TOP}",
        {"urgent_since": (now - timedelta(days=1)).isoformat()}).fetchall()
    line = (f"Morning briefing: {_n(len(soon), 'deadline')} soon, {_n(len(picks), 'new pick')}, "
            f"{_n(len(mail), 'urgent email')}")
    body = [_section("Deadlines (today to +2 days)", [_opportunity(r) for r in soon], "None."),
            _section("New picks", [_opportunity(r) for r in picks], "Nothing new."),
            _section("Urgent emails", urgent_lines(mail), "None.")]
    return line, split(body, "<b>Morning briefing</b>")


def _evening(db: Store, now: datetime, day: date) -> tuple[str, list[str]]:
    today = {"start": utc_text(day), "end": utc_text(day + timedelta(days=1)), "today": day.isoformat()}
    came_where = "first_seen_at >= :start AND first_seen_at < :end"
    new_today = _count(db, came_where, today)
    came = _rows(db, came_where, today, "score DESC, id")
    tomorrow = _rows(db, f"{OPEN} AND deadline = :tomorrow", {**today, "tomorrow": (day + timedelta(days=1)).isoformat()})
    _, spent = db.llm_spent(*local_period(now))
    line = f"Evening wrap-up: {new_today} new today, {_n(len(tomorrow), 'deadline')} tomorrow"
    body = [_section(f"New today ({new_today})", [_opportunity(r) for r in came], "Nothing new."),
            _section("Deadlines tomorrow", [_opportunity(r) for r in tomorrow], "None."),
            f"AI spend today: ${spent:.2f}"]
    return line, split(body, "<b>Evening wrap-up</b>")


def _weekly(db: Store, cfg: Config, now: datetime, day: date) -> tuple[str, list[str]]:
    monday = day - timedelta(days=day.weekday())
    week = {"start": utc_text(monday), "end": utc_text(monday + timedelta(days=7))}
    by_kind = db.conn.execute("SELECT kind, COUNT(*) AS n FROM opportunities WHERE first_seen_at >= :start AND "
                              "first_seen_at < :end GROUP BY kind ORDER BY n DESC, kind", week).fetchall()
    total = sum(r["n"] for r in by_kind)
    first = monday + timedelta(days=7)
    upcoming = _rows(db, f"{OPEN} AND deadline BETWEEN :first AND :last",
                     {"today": day.isoformat(), "first": first.isoformat(), "last": (first + timedelta(days=6)).isoformat()})
    starred, applied = _count(db, "starred = 1", {}), _count(db, "status = 'applied'", {})
    week_spent = float(db.conn.execute("SELECT COALESCE(SUM(cost_usd), 0) FROM llm_calls WHERE day_local >= ?",
                                       (monday.isoformat(),)).fetchone()[0])
    month_spent, _ = db.llm_spent(*local_period(now))
    line = f"Weekly review: {total} new this week, {_n(len(upcoming), 'deadline')} next week"
    body = [_section(f"New this week ({total})", [esc(f"{r['kind']} {r['n']}") for r in by_kind], "Nothing new."),
            f"Starred {starred} · Applied {applied}",
            _section("Deadlines next week", [_opportunity(r) for r in upcoming], "None."),
            f"AI spend this week: ${week_spent:.2f} (month ${month_spent:.2f} of ${cfg.llm.caps.monthly_soft_usd:.2f})"]
    return line, split(body, "<b>Weekly review</b>")


def build(kind: str, db: Store, cfg: Config, now: datetime) -> tuple[str, list[str]]:
    """(the one line for the PC, the Telegram messages)."""
    day = now.astimezone(TIMEZONE).date()
    if kind == "morning":
        return _morning(db, cfg, now, day)
    if kind == "evening":
        return _evening(db, now, day)
    return _weekly(db, cfg, now, day)


class ReportsJob:
    def __init__(self, store: Store, cfg: Config, bus: EventBus, *,
                 telegram_factory: Callable[[], Callable[[str], bool] | None] | None = None) -> None:
        self.store, self.cfg, self.bus = store, cfg, bus
        self.telegram_factory = telegram_factory or (lambda: telegram_sender(store, bus))

    def __call__(self, now: datetime) -> None:
        for kind, period in due(self.store, now):
            line, messages = build(kind, self.store, self.cfg, now)
            telegram = self.telegram_factory()
            send_all = None if telegram is None else (lambda _html, t=telegram, m=messages: all(t(x) for x in m))
            went = deliver(self.store, self.bus, pc_line=line, telegram_html="", urgent=False, now=now,
                           open="today", telegram=send_all)
            if went:  # nowhere to send (away, no Telegram): try again at the next check today
                self.store.conn.execute("INSERT OR IGNORE INTO reports_sent (kind, period, sent_at) VALUES (?, ?, ?)",
                                        (kind, period, now.isoformat(timespec="seconds")))
                self.store.conn.commit()
