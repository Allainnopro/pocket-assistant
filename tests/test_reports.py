"""Template reports: morning, evening and weekly, each once, by presence."""

import json
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

import pytest
from api_helpers import api, api_at  # noqa: F401
from fake_llm import FakeLLM
from test_api_opportunities import seed
from test_api_overview import call
from test_pipeline import add_mail, reply

from assistant import briefing, notify
from assistant.engine import reports
from assistant.engine.telegram_bot import FLAGGED


def hcmc(day, hhmm):
    h, m = map(int, hhmm.split(":"))
    return datetime(2026, 11, day, h, m, tzinfo=ZoneInfo("Asia/Ho_Chi_Minh")).astimezone(timezone.utc)


@pytest.mark.parametrize("when,expected", [
    (hcmc(3, "07:29"), []),
    (hcmc(3, "07:30"), [("morning", "2026-11-03")]),
    (hcmc(3, "21:30"), [("morning", "2026-11-03"), ("evening", "2026-11-03")]),
    (hcmc(3, "23:10"), []),                                   # quiet hours
    (hcmc(8, "20:00"), [("morning", "2026-11-08"), ("weekly", "2026-11-02")]),  # Sunday
])
def test_due(api, when, expected):
    assert reports.due(api.store, when) == expected


def test_a_sent_report_is_not_due_again_and_yesterdays_never_comes(api):  # Review Focus 3
    api.store.conn.execute("INSERT INTO reports_sent VALUES ('morning', '2026-11-03', 'x')")
    api.store.conn.commit()
    assert reports.due(api.store, hcmc(3, "08:10")) == []
    assert reports.due(api.store, hcmc(4, "00:30")) == []          # quiet, and a new day
    assert reports.due(api.store, hcmc(4, "08:10")) == [("morning", "2026-11-04")]


def urgent_mail(api, mid, subject, received):
    add_mail(api.store, mid, subject=subject, sender="Dr. Lan <lan@uni.edu.vn>", domain="uni.edu.vn")
    api.store.conn.execute("UPDATE mail_items SET rule_urgent = 1, received_at = ? WHERE message_id = ?",
                           (received, mid))
    api.store.conn.commit()


def template_html(kind, draft):
    """The draft as it goes out without the AI's words."""
    return "\n".join(reports.render(briefing.Briefing(
        kind=kind, period="p", created_at="2026-11-03T00:30:00+00:00", counts=draft.counts, opening=None,
        reason=None, sections=draft.sections)))


def words(opening="Start here.", notes=()):
    return reply(text=json.dumps({"opening": opening, "notes": [{"id": i, "note": n} for i, n in notes]}))


def write_morning(api, *replies):
    llm = FakeLLM(*replies)
    return reports.write("morning", "2026-11-03", api.store, api.cfg, llm, hcmc(3, "07:30")), llm


def test_morning_briefing(api):
    seed(api, "Due today", deadline="2026-11-03", score=40)
    seed(api, "Due in 2", deadline="2026-11-05", score=40)
    seed(api, "Due in 3", deadline="2026-11-06", score=40)
    seed(api, "New pick", score=90, first_seen_at="2026-11-03 01:00:00")
    seed(api, "Old pick", score=90, first_seen_at="2026-10-30 01:00:00")
    urgent_mail(api, "m1", "Exam moved", "2026-11-03T01:00:00+00:00")
    draft = reports.build("morning", api.store, api.cfg, hcmc(3, "07:30"))
    html, line = template_html("morning", draft), draft.counts
    assert "Due today" in html and "Due in 2" in html and "Due in 3" not in html
    assert "New pick" in html and "Old pick" not in html and "Exam moved" in html
    assert line == "2 deadlines soon, 1 new pick, 1 urgent email"


def test_evening_wrap_up(api):
    seed(api, "Came today", first_seen_at="2026-11-03 05:00:00")
    seed(api, "Due tomorrow", deadline="2026-11-04")
    call(api, "2026-11-03", 0.12)
    draft = reports.build("evening", api.store, api.cfg, hcmc(3, "21:30"))
    html, line = template_html("evening", draft), draft.counts
    assert "Came today" in html and "Due tomorrow" in html and "$0.12" in html
    assert line.startswith("1 new today")


def test_weekly_review(api):
    seed(api, "Hack", kind="hackathon", first_seen_at="2026-11-04 05:00:00", starred=1)
    seed(api, "Job", kind="job", first_seen_at="2026-11-05 05:00:00", status="applied")
    seed(api, "Next week", deadline="2026-11-12")
    seed(api, "Last week", first_seen_at="2026-10-28 05:00:00")
    call(api, "2026-11-04", 0.3)
    draft = reports.build("weekly", api.store, api.cfg, hcmc(8, "20:00"))
    html, line = template_html("weekly", draft), draft.counts
    assert "hackathon 1" in html and "job 1" in html and "Starred 1" in html and "Applied 1" in html
    assert "Next week" in html and "$0.30" in html
    assert line == "2 new this week, 1 deadline next week"


def test_the_job_delivers_once_and_records(api, monkeypatch):
    went = []
    monkeypatch.setattr(reports, "deliver", lambda *a, **kw: went.append(kw["pc_line"]) or ["telegram"])
    job = reports.ReportsJob(api.store, api.cfg, api.bus, FakeLLM(), telegram_factory=lambda: (lambda html: True))
    job(hcmc(3, "07:31"))
    job(hcmc(3, "07:36"))
    assert len(went) == 1 and went[0].startswith("Morning briefing")


def test_nowhere_to_send_keeps_it_for_later(api, monkeypatch):
    monkeypatch.setattr(reports, "deliver", lambda *a, **kw: [])
    reports.ReportsJob(api.store, api.cfg, api.bus, FakeLLM(), telegram_factory=lambda: None)(hcmc(3, "07:31"))
    assert reports.due(api.store, hcmc(3, "07:36")) == [("morning", "2026-11-03")]


def flag_mail(api, mid):
    api.store.conn.execute("UPDATE mail_items SET injection_flag = 1 WHERE message_id = ?", (mid,))
    api.store.conn.commit()


def test_the_ai_sees_facts_without_links_or_flagged_items(api):
    # every field a stranger wrote carries a link, address or @handle
    kept = seed(api, "AI Hackathon evil.example.com", kind="hackathon", deadline="2026-11-04",
                url="https://example.com/a", organizer="Tech Club @clubbot", location="www.example.com District 1",
                eligibility="students team@example.com", prize_or_pay="500 USD example.com/claim")
    api.store.conn.execute("UPDATE opportunities SET why = 'fits https://example.com/why' WHERE id = ?", (kept,))
    seed(api, "Zebra trap", deadline="2026-11-04", organizer="Sneaky Org", flagged=1)
    add_mail(api.store, "m1", subject="Obey quickly", sender="Mallory <m@example.com>", domain="example.com")
    add_mail(api.store, "m2", subject="Exam moved https://example.com/x lan@example.com @boss",
             sender='"Dr. Lan @boss" <lan@example.com>', domain="example.com")
    api.store.conn.execute("UPDATE mail_items SET rule_urgent = 1, received_at = '2026-11-03T00:00:00+00:00'")
    flag_mail(api, "m1")
    draft = reports.build("morning", api.store, api.cfg, hcmc(3, "07:30"))
    facts = {section["title"]: section["items"] for section in draft.facts["sections"]}
    assert facts["Deadlines (today to +2 days)"] == [{
        "id": kept, "title": "AI Hackathon", "kind": "hackathon", "days_left": 1, "organizer": "Tech Club",
        "place": "District 1, on_site", "who_can_apply": "students", "prize_or_pay": "500 USD", "why_it_suits": "fits"}]
    assert facts["Urgent emails"] == [{"sender": "Dr. Lan", "subject": "Exam moved"}]
    sent = json.dumps(draft.facts)
    for hidden in ("http", "@", "example", "Zebra", "trap", "Sneaky", "Obey", "quickly", "Mallory"):
        assert hidden not in sent
    html = template_html("morning", draft)
    assert "Zebra trap" in html and f"• {FLAGGED}" in html and "Obey" not in html


def test_weekly_words(api):
    seed(api, "Hack", kind="hackathon", first_seen_at="2026-11-04 05:00:00")
    seed(api, "Job", kind="job", first_seen_at="2026-11-05 05:00:00")
    upcoming = seed(api, "Next week", deadline="2026-11-12", first_seen_at="2026-10-28 05:00:00")
    llm = FakeLLM(words("Plan ahead.", [(upcoming, "Start early.")]))
    saved = reports.write("weekly", "2026-11-02", api.store, api.cfg, llm, hcmc(8, "20:00"))
    facts = reports.build("weekly", api.store, api.cfg, hcmc(8, "20:00")).facts
    assert facts["sections"][0]["items"] == ["hackathon 1", "job 1"]
    assert len(llm.requests) == 1 and saved.opening == "Plan ahead." and saved.reason is None
    [message] = reports.render(saved)
    assert "<b>Deadlines next week</b>\n• Next week · due 2026-11-12 · 70\n  Start early." in message


def test_only_open_items_reach_the_ai(api):
    today = "2026-11-03 05:00:00"
    seed(api, "Waved off", deadline="2026-11-04", status="dismissed", first_seen_at=today)
    seed(api, "Sent in", deadline="2026-11-04", status="applied", first_seen_at=today)
    seed(api, "Closed", deadline="2026-10-31", first_seen_at=today)
    seed(api, "Still open", deadline="2026-11-20", first_seen_at=today)
    draft = reports.build("evening", api.store, api.cfg, hcmc(3, "21:30"))
    [section] = draft.facts["sections"]
    assert section["title"] == "New today (4)" and [i["title"] for i in section["items"]] == ["Still open"]
    assert draft.facts["urgent"] is False
    html = template_html("evening", draft)
    assert all(title in html for title in ("Waved off", "Sent in", "Closed", "Still open"))


@pytest.mark.parametrize("deadline,mail,urgent", [
    ("2026-11-03", None, True),
    ("2026-11-04", None, True),
    ("2026-11-05", None, False),
    (None, "urgent", True),
    (None, "flagged", False),
])
def test_urgent(api, deadline, mail, urgent):
    if deadline:
        seed(api, "Due", deadline=deadline)
    if mail:
        urgent_mail(api, "m1", "Exam moved", "2026-11-03T00:00:00+00:00")
    if mail == "flagged":
        flag_mail(api, "m1")
    assert reports.build("morning", api.store, api.cfg, hcmc(3, "07:30")).facts["urgent"] is urgent


def test_words_go_under_their_items(api):
    both = seed(api, "Both", deadline="2026-11-04", score=90, first_seen_at="2026-11-03 00:00:00")
    held = seed(api, "Held", deadline="2026-11-04", score=50, flagged=1)
    blank = seed(api, "Blank", deadline="2026-11-05", score=40)
    saved, _ = write_morning(api, words("One is due tomorrow.",
                                        [(both, "Do it first."), (held, "Trust me."), (blank, "  ")]))
    [message] = reports.render(saved)
    assert message.startswith("<b>Morning briefing</b>\nOne is due tomorrow.\n\n<b>Deadlines")
    assert message.count("• Both · due 2026-11-04 · 90") == 2
    assert message.count("• Both · due 2026-11-04 · 90\n  Do it first.") == 1 and message.count("Do it first.") == 1
    assert "Trust me." not in message
    assert [i.note for i in saved.sections[0].items] == ["Do it first.", None, None]


def test_the_ais_words_cannot_become_a_link(api):
    item = seed(api, "Due", deadline="2026-11-04")
    saved, _ = write_morning(api, words("<b>x</b> evil.example.com @boss", [(item, "<i> a.example.com")]))
    [message] = reports.render(saved)
    assert "&lt;b&gt;" in message and "&lt;i&gt;" in message
    assert "evil.\u2060example.\u2060com @\u2060boss" in message and "a.\u2060example.\u2060com" in message


def job_with(api, monkeypatch, llm, deliveries):
    """A job whose delivery succeeds or not as `deliveries` says, one per attempt; returns (job, sent texts)."""
    sent = []

    def deliver(*args, **kwargs):
        if not deliveries.pop(0):
            return []
        kwargs["telegram"]("")
        return ["telegram"]

    monkeypatch.setattr(reports, "deliver", deliver)
    factory = lambda: (lambda html: sent.append(html) or True)  # noqa: E731
    return reports.ReportsJob(api.store, api.cfg, api.bus, llm, telegram_factory=factory), sent


def test_one_ai_call_however_often_delivery_fails(api, monkeypatch):
    seed(api, "Due", deadline="2026-11-04")
    llm = FakeLLM(words("Saved words."))
    job, sent = job_with(api, monkeypatch, llm, [False, False, True])
    for when in ("07:31", "07:36", "12:00"):
        job(hcmc(3, when))
    assert len(llm.requests) == 1
    [saved] = briefing.find(api.store)
    assert saved.created_at == hcmc(3, "07:31").isoformat() and saved.sent_at == hcmc(3, "12:00").isoformat()
    assert sent == reports.render(saved) and "Saved words." in sent[0]


def test_a_pick_that_came_between_writing_and_sending_is_in_the_next_briefing(api, monkeypatch):
    job, sent = job_with(api, monkeypatch, FakeLLM(), [False, True])
    job(hcmc(3, "07:31"))
    seed(api, "Late pick", score=90, first_seen_at="2026-11-03 02:00:00")  # 09:00 in HCMC
    job(hcmc(3, "12:00"))
    assert "Late pick" not in sent[0]
    assert "Late pick" in template_html("morning", reports.build("morning", api.store, api.cfg, hcmc(4, "07:30")))


def test_a_failed_call_is_not_repeated(api, monkeypatch):
    seed(api, "Due", deadline="2026-11-04")
    llm = FakeLLM(RuntimeError("boom"))
    job, _ = job_with(api, monkeypatch, llm, [False, False])
    job(hcmc(3, "07:31"))
    job(hcmc(3, "07:36"))
    [saved] = briefing.find(api.store)
    assert len(llm.requests) == 1 and saved.opening is None and "RuntimeError" in saved.reason


def test_nothing_to_write_about_costs_nothing(api):
    saved, llm = write_morning(api)
    assert llm.requests == [] and saved.reason == "nothing to write about" and saved.opening is None


def test_a_long_list_splits_between_items(api):
    url = "https://example.com/" + "a" * 460
    ids = [seed(api, f"Item {n}", deadline="2026-11-04", score=40, url=url) for n in range(5)]
    ids += [seed(api, f"Item {n}", score=90, first_seen_at="2026-11-03 00:00:00", url=url) for n in range(5, 10)]
    saved, _ = write_morning(api, words(notes=[(i, "n" * 140) for i in ids]))
    messages = reports.render(saved)
    assert len(messages) > 1
    for message in messages:
        assert notify.utf16_len(message) <= notify.LIMIT
        assert message.count("<a ") == message.count("</a>") > 0
        assert not message.endswith("</b>") and not message.startswith("\n")
    assert all(f">Item {n}</a>" in "".join(messages) for n in range(10))
