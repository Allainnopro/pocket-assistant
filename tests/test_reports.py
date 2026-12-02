"""Template reports: morning, evening and weekly, each once, by presence."""

from datetime import datetime, timezone
from zoneinfo import ZoneInfo

import pytest
from api_helpers import api, api_at  # noqa: F401
from test_api_opportunities import seed
from test_api_overview import call
from test_pipeline import add_mail

from assistant.engine import reports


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


def test_morning_briefing(api):
    seed(api, "Due today", deadline="2026-11-03", score=40)
    seed(api, "Due in 2", deadline="2026-11-05", score=40)
    seed(api, "Due in 3", deadline="2026-11-06", score=40)
    seed(api, "New pick", score=90, first_seen_at="2026-11-03 01:00:00")
    seed(api, "Old pick", score=90, first_seen_at="2026-10-30 01:00:00")
    urgent_mail(api, "m1", "Exam moved", "2026-11-03T01:00:00+00:00")
    line, parts = reports.build("morning", api.store, api.cfg, hcmc(3, "07:30"))
    html = "\n".join(parts)
    assert "Due today" in html and "Due in 2" in html and "Due in 3" not in html
    assert "New pick" in html and "Old pick" not in html and "Exam moved" in html
    assert line == "Morning briefing: 2 deadlines soon, 1 new pick, 1 urgent email" and len(line) <= 160


def test_evening_wrap_up(api):
    seed(api, "Came today", first_seen_at="2026-11-03 05:00:00")
    seed(api, "Due tomorrow", deadline="2026-11-04")
    call(api, "2026-11-03", 0.12)
    line, parts = reports.build("evening", api.store, api.cfg, hcmc(3, "21:30"))
    html = "\n".join(parts)
    assert "Came today" in html and "Due tomorrow" in html and "$0.12" in html
    assert line.startswith("Evening wrap-up: 1 new today")


def test_weekly_review(api):
    seed(api, "Hack", kind="hackathon", first_seen_at="2026-11-04 05:00:00", starred=1)
    seed(api, "Job", kind="job", first_seen_at="2026-11-05 05:00:00", status="applied")
    seed(api, "Next week", deadline="2026-11-12")
    seed(api, "Last week", first_seen_at="2026-10-28 05:00:00")
    call(api, "2026-11-04", 0.3)
    line, parts = reports.build("weekly", api.store, api.cfg, hcmc(8, "20:00"))
    html = "\n".join(parts)
    assert "hackathon 1" in html and "job 1" in html and "Starred 1" in html and "Applied 1" in html
    assert "Next week" in html and "$0.30" in html
    assert line == "Weekly review: 2 new this week, 1 deadline next week"


def test_the_job_delivers_once_and_records(api, monkeypatch):
    went = []
    monkeypatch.setattr(reports, "deliver", lambda *a, **kw: went.append(kw["pc_line"]) or ["telegram"])
    job = reports.ReportsJob(api.store, api.cfg, api.bus, telegram_factory=lambda: (lambda html: True))
    job(hcmc(3, "07:31"))
    job(hcmc(3, "07:36"))
    assert len(went) == 1 and went[0].startswith("Morning briefing")


def test_nowhere_to_send_keeps_it_for_later(api, monkeypatch):
    monkeypatch.setattr(reports, "deliver", lambda *a, **kw: [])
    reports.ReportsJob(api.store, api.cfg, api.bus, telegram_factory=lambda: None)(hcmc(3, "07:31"))
    assert reports.due(api.store, hcmc(3, "07:36")) == [("morning", "2026-11-03")]
