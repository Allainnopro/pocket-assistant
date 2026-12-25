"""Briefings (M6 part 2c, M8 part b): a morning briefing, an evening wrap-up and a weekly review, delivered by
presence (the PC the owner is using, else Telegram). Code gathers the facts and writes every title, date, score,
link and count; the AI adds an opening and a note per opportunity, once. The briefing is saved, then sent. Each
goes once; a missed time is sent later the same day (week), never after.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from typing import Callable

from ..briefing import TITLES, Briefing, BriefingItem, BriefingSection, find, plain, save, write_words
from ..config import Config
from ..costs import TIMEZONE, local_period
from ..llm import LLM
from ..notify import defang, esc, split
from ..store import Store
from .api_deps import sender_name, utc_text
from .api_emails import URGENT_SQL
from .api_opportunities import OPEN, ROW_COLUMNS
from .events import EventBus
from .presence import deliver
from .telegram_alerts import QUIET_FROM, QUIET_UNTIL, telegram_sender
from .telegram_bot import FLAGGED, _opportunity, email_line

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
    return db.conn.execute(f"SELECT {ROW_COLUMNS}, eligibility, prize_or_pay FROM opportunities WHERE {where} "
                           f"ORDER BY {order} LIMIT {limit}", params).fetchall()


def _count(db: Store, where: str, params: dict) -> int:
    return db.conn.execute(f"SELECT COUNT(*) FROM opportunities WHERE {where}", params).fetchone()[0]


def _n(count: int, word: str) -> str:
    return f"{count} {word}{'' if count == 1 else 's'}"


def _sql_utc(moment: datetime) -> str:
    """As SQLite's datetime('now') writes first_seen_at: UTC, no zone."""
    return moment.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


@dataclass(frozen=True)
class Draft:
    """A briefing before the AI's words: what is shown, and what the AI is told."""
    counts: str
    sections: list[BriefingSection]
    facts: dict


# A part is one section and its facts. Flagged, dismissed, applied and closed rows are in the section only, so the
# AI never sees them.
Part = tuple[BriefingSection, list]


def _filled(values: dict) -> dict:
    return {key: value for key, value in values.items() if value not in (None, "")}


def _opportunities(title: str, rows, empty: str, day: date) -> Part:
    items = [BriefingItem(kind="opportunity", text=r["title"], id=r["id"], url=r["url"], due=r["deadline"],
                          score=r["score"]) for r in rows]
    facts = []
    for r in rows:
        if r["flagged"] or r["status"] != "active" or (r["deadline"] and r["deadline"] < day.isoformat()):
            continue
        place = ", ".join(x for x in (r["location"], r["mode"]) if x and x != "unknown")
        facts.append(_filled({
            "id": r["id"], "title": plain(r["title"]), "kind": plain(r["kind"]),
            "days_left": (date.fromisoformat(r["deadline"]) - day).days if r["deadline"] else None,
            "organizer": plain(r["organizer"]), "place": plain(place), "who_can_apply": plain(r["eligibility"]),
            "prize_or_pay": plain(r["prize_or_pay"]), "why_it_suits": plain(r["why"])}))
    return BriefingSection(title=title, items=items, empty=empty), facts


def _emails(title: str, rows, empty: str) -> Part:
    items, facts = [], []
    for r in rows:
        if r["injection_flag"]:
            items.append(BriefingItem(kind="email", text=FLAGGED))
            continue
        sender = sender_name(r["sender"], r["sender_domain"])
        items.append(BriefingItem(kind="email", text=r["subject"], sender=sender))
        facts.append(_filled({"sender": plain(sender), "subject": plain(r["subject"])}))
    return BriefingSection(title=title, items=items, empty=empty), facts


def _line(text: str) -> Part:
    return BriefingSection(title=None, items=[], empty=text), []


def _draft(kind: str, day: date, counts: str, parts: list[Part], *, urgent_mail: bool = False) -> Draft:
    soon = any(item.get("days_left") in (0, 1) for section, facts in parts for item in facts if isinstance(item, dict))
    return Draft(counts, [section for section, _ in parts], {
        "briefing": kind, "today": day.isoformat(), "urgent": urgent_mail or soon, "counts": counts,
        "sections": [{"title": section.title, "items": facts} for section, facts in parts if facts]})


def _morning(db: Store, cfg: Config, now: datetime, day: date) -> Draft:
    params = {"today": day.isoformat(), "for_you": cfg.dashboard.for_you_min_score}
    # since the last one was written, not sent: what arrived in between is not in it
    last = db.conn.execute("SELECT MAX(COALESCE(b.created_at, s.sent_at)) FROM reports_sent s "
                           "LEFT JOIN briefings b USING (kind, period) WHERE s.kind = 'morning'").fetchone()[0]
    since = _sql_utc(datetime.fromisoformat(last)) if last else utc_text(day - timedelta(days=1))
    soon = _rows(db, f"{OPEN} AND deadline BETWEEN :today AND :last",
                 {**params, "last": (day + timedelta(days=SOON_DAYS)).isoformat()})
    picks = _rows(db, f"{OPEN} AND score >= :for_you AND first_seen_at >= :since", {**params, "since": since},
                  "score DESC, id")
    mail = db.conn.execute(
        f"SELECT m.sender, m.sender_domain, m.subject, m.injection_flag FROM mail_items m WHERE {URGENT_SQL} "
        f"ORDER BY m.received_at DESC LIMIT {TOP}",
        {"urgent_since": (now - timedelta(days=1)).isoformat()}).fetchall()
    counts = f"{_n(len(soon), 'deadline')} soon, {_n(len(picks), 'new pick')}, {_n(len(mail), 'urgent email')}"
    return _draft("morning", day, counts, [
        _opportunities("Deadlines (today to +2 days)", soon, "None.", day),
        _opportunities("New picks", picks, "Nothing new.", day),
        _emails("Urgent emails", mail, "None.")],
        urgent_mail=any(not r["injection_flag"] for r in mail))


def _evening(db: Store, now: datetime, day: date) -> Draft:
    today = {"start": utc_text(day), "end": utc_text(day + timedelta(days=1)), "today": day.isoformat()}
    came_where = "first_seen_at >= :start AND first_seen_at < :end"
    new_today = _count(db, came_where, today)
    came = _rows(db, came_where, today, "score DESC, id")
    tomorrow = _rows(db, f"{OPEN} AND deadline = :tomorrow", {**today, "tomorrow": (day + timedelta(days=1)).isoformat()})
    _, spent = db.llm_spent(*local_period(now))
    counts = f"{new_today} new today, {_n(len(tomorrow), 'deadline')} tomorrow"
    return _draft("evening", day, counts, [
        _opportunities(f"New today ({new_today})", came, "Nothing new.", day),
        _opportunities("Deadlines tomorrow", tomorrow, "None.", day),
        _line(f"AI spend today: ${spent:.2f}")])


def _weekly(db: Store, cfg: Config, now: datetime, day: date) -> Draft:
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
    counts = f"{total} new this week, {_n(len(upcoming), 'deadline')} next week"
    lines = [f"{r['kind']} {r['n']}" for r in by_kind]
    by_kind_part = (BriefingSection(title=f"New this week ({total})", empty="Nothing new.",
                                    items=[BriefingItem(kind="line", text=t) for t in lines]), lines)
    return _draft("weekly", day, counts, [
        by_kind_part,
        _line(f"Starred {starred} · Applied {applied}"),
        _opportunities("Deadlines next week", upcoming, "None.", day),
        _line(f"AI spend this week: ${week_spent:.2f} (month ${month_spent:.2f} of ${cfg.llm.caps.monthly_soft_usd:.2f})")])


def build(kind: str, db: Store, cfg: Config, now: datetime) -> Draft:
    day = now.astimezone(TIMEZONE).date()
    if kind == "morning":
        return _morning(db, cfg, now, day)
    if kind == "evening":
        return _evening(db, now, day)
    return _weekly(db, cfg, now, day)


def write(kind: str, period: str, db: Store, cfg: Config, llm: LLM, now: datetime) -> Briefing:
    """Gather the facts, ask for the words once, and save the briefing."""
    draft = build(kind, db, cfg, now)
    opening, reason, notes = None, "nothing to write about", {}
    if draft.facts["sections"]:
        words, reason = write_words(db, llm, draft.facts, cfg, now)
        if words is not None:
            told = {i["id"] for s in draft.facts["sections"] for i in s["items"] if isinstance(i, dict) and "id" in i}
            opening, notes = words.opening, {n.id: n.note for n in words.notes if n.note and n.id in told}
    for section in draft.sections:
        for item in section.items:
            item.note = notes.pop(item.id, None)  # an item listed twice has its note once
    briefing = Briefing(kind=kind, period=period, created_at=now.astimezone(timezone.utc).isoformat(timespec="seconds"),
                        counts=draft.counts, opening=opening, reason=reason, sections=draft.sections)
    save(db, briefing)
    return briefing


def _item_text(item: BriefingItem) -> str:
    if item.kind == "email":
        return email_line(item.sender, item.text)
    if item.kind == "line":
        return esc(item.text)
    line = _opportunity({"url": item.url, "title": item.text, "deadline": item.due, "score": item.score})
    return f"{line}\n  {esc(defang(item.note))}" if item.note else line


def render(briefing: Briefing) -> list[str]:
    """The Telegram messages."""
    header = f"<b>{TITLES[briefing.kind]}</b>"
    if briefing.opening:
        header += "\n" + esc(defang(briefing.opening))
    blocks = []
    for section in briefing.sections:
        lines = [_item_text(item) for item in section.items] or [esc(section.empty)]
        if section.title is not None:
            lines[0] = f"<b>{esc(section.title)}</b>\n{lines[0]}"  # never a title alone at the end of a message
        lines[0] = "\n" + lines[0]
        blocks += lines
    return [message.lstrip("\n") for message in split(blocks, header, sep="\n")]


class ReportsJob:
    def __init__(self, store: Store, cfg: Config, bus: EventBus, llm: LLM, *,
                 telegram_factory: Callable[[], Callable[[str], bool] | None] | None = None) -> None:
        self.store, self.cfg, self.bus, self.llm = store, cfg, bus, llm
        self.telegram_factory = telegram_factory or (lambda: telegram_sender(store, bus))

    def __call__(self, now: datetime) -> None:
        for kind, period in due(self.store, now):
            saved = find(self.store, "kind = :kind AND period = :period", {"kind": kind, "period": period})
            briefing = saved[0] if saved else write(kind, period, self.store, self.cfg, self.llm, now)
            messages = render(briefing)
            telegram = self.telegram_factory()
            send_all = None if telegram is None else (lambda _html, t=telegram, m=messages: all(t(x) for x in m))
            went = deliver(self.store, self.bus, pc_line=f"{TITLES[kind]}: {briefing.counts}", telegram_html="",
                           urgent=False, now=now, open="today", telegram=send_all)
            if went:  # nowhere to send (away, no Telegram): try again at the next check today
                self.store.conn.execute("INSERT OR IGNORE INTO reports_sent (kind, period, sent_at) VALUES (?, ?, ?)",
                                        (kind, period, now.isoformat(timespec="seconds")))
                self.store.conn.commit()
