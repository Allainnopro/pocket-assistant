"""Alerts to Telegram: urgent emails at once, deadlines outside quiet hours, each only once."""

from datetime import datetime, timezone

from api_helpers import api, api_at  # noqa: F401
from test_api_opportunities import seed
from test_pipeline import add_mail

from assistant.engine.telegram_alerts import AlertJob, pending
from assistant.engine.telegram_bot import BLOCKED_KEY, CHAT_KEY
from assistant.notify import TelegramError


class Sent(list):
    def __init__(self, fail=None):
        super().__init__()
        self.fail = fail

    def __call__(self, token, chat_id, text, **_):
        if self.fail:
            raise TelegramError(self.fail)
        self.append((chat_id, text))


def job(api, sender, paired=True, token="123:x"):
    if paired:
        api.store.set_state(CHAT_KEY, "1001")
    return AlertJob(api.store, api.cfg, api.bus, lambda _: None, token_loader=lambda: token, sender=sender)


def urgent(api, mid, subject="Exam moved", received="2026-11-03T01:00:00+00:00"):
    add_mail(api.store, mid, subject=subject, sender="Dr. Lan <lan@uni.edu.vn>", domain="uni.edu.vn")
    api.store.conn.execute("UPDATE mail_items SET rule_urgent = 1, received_at = ? WHERE message_id = ?",
                           (received, mid))
    api.store.conn.commit()


def test_an_urgent_email_alerts_once_with_sender_and_subject(api):
    urgent(api, "m1", subject="Room <b>B2</b>")
    sent = Sent()
    run = job(api, sent)
    run(api.clock())
    run(api.clock())
    assert len(sent) == 1 and sent[0][0] == 1001
    assert "Dr. Lan" in sent[0][1] and "Room &lt;b&gt;B2&lt;/b&gt;" in sent[0][1]


def test_several_urgent_emails_go_in_one_message(api):
    urgent(api, "m1")
    urgent(api, "m2", subject="Fee due")
    sent = Sent()
    job(api, sent)(api.clock())
    assert len(sent) == 1 and "Fee due" in sent[0][1]


def test_non_urgent_mail_never_alerts(api):
    add_mail(api.store, "m1")
    sent = Sent()
    job(api, sent)(api.clock())
    assert sent == []


def test_deadlines_within_two_days_for_starred_or_high_score(api):
    seed(api, "Today high", deadline="2026-11-03", score=90)
    seed(api, "Plus two starred", deadline="2026-11-05", score=10, starred=1)
    seed(api, "Plus three", deadline="2026-11-06", score=90)
    seed(api, "Low unstarred", deadline="2026-11-04", score=10)
    seed(api, "Dismissed", deadline="2026-11-04", score=90, status="dismissed")
    _, deadlines = pending(api.store, api.cfg, api.clock())
    assert sorted(r["title"] for r in deadlines) == ["Plus two starred", "Today high"]


def test_quiet_hours_hold_deadlines_but_not_emails(api_at):
    api = api_at(datetime(2026, 11, 3, 16, 30, tzinfo=timezone.utc))  # 23:30 in HCMC
    seed(api, "Due", deadline="2026-11-04", score=90)
    urgent(api, "m1", received="2026-11-03T16:00:00+00:00")
    sent = Sent()
    run = job(api, sent)
    run(api.clock())
    assert len(sent) == 1 and "Exam moved" in sent[0][1] and "Due" not in sent[0][1]
    run(datetime(2026, 11, 4, 0, 0, tzinfo=timezone.utc))  # 07:00 in HCMC
    assert len(sent) == 2 and "Due" in sent[1][1]


def test_telegram_down_records_nothing_and_the_next_run_sends_once(api):  # Review Focus 4
    urgent(api, "m1")
    run = job(api, Sent(fail="network"))
    run(api.clock())
    sent = Sent()
    run.sender = sent
    run(api.clock())
    run(api.clock())
    assert len(sent) == 1


def test_blocked_is_remembered_and_stops_alerts(api):
    urgent(api, "m1")
    job(api, Sent(fail="blocked"))(api.clock())
    assert api.store.get_state(BLOCKED_KEY) == "1"
    sent = Sent()
    job(api, sent)(api.clock())
    assert sent == []


def test_not_paired_or_no_token_sends_nothing(api):
    urgent(api, "m1")
    sent = Sent()
    job(api, sent, paired=False)(api.clock())
    job(api, sent, token=None)(api.clock())
    assert sent == []



def at_laptop(api):
    did, _ = api.pair("laptop")
    now = api.clock().isoformat(timespec="seconds")
    api.store.conn.execute("UPDATE devices SET active_at = ?, seen_at = ? WHERE id = ?", (now, now, did))
    api.store.conn.commit()
    return did


def test_at_the_pc_a_deadline_pops_up_there_and_not_on_telegram(api):  # 2c Review Focus 1
    laptop = at_laptop(api)
    seed(api, "Due", deadline="2026-11-04", score=90)
    sent, q = Sent(), api.bus.subscribe()
    job(api, sent)(api.clock())
    assert sent == []
    event = q.get_nowait()
    assert event["kind"] == "pc_alert" and event["device_id"] == laptop and "Due" in event["text"]
    job(api, sent)(api.clock())
    assert q.empty()  # recorded: not again


def test_at_the_pc_an_urgent_email_goes_to_both(api):
    at_laptop(api)
    urgent(api, "m1")
    sent, q = Sent(), api.bus.subscribe()
    job(api, sent)(api.clock())
    assert len(sent) == 1 and q.get_nowait()["text"].startswith("Urgent email")


def test_at_the_pc_alerts_work_without_telegram(api):
    at_laptop(api)
    urgent(api, "m1")
    q = api.bus.subscribe()
    job(api, Sent(), paired=False)(api.clock())
    assert q.get_nowait()["kind"] == "pc_alert"


def test_many_deadlines_at_the_pc_make_one_line_and_are_all_recorded(api, monkeypatch):
    import assistant.engine.telegram_alerts as alerts
    monkeypatch.setattr(alerts, "LIMIT", 120)  # force several chunks
    at_laptop(api)
    for n in range(6):
        seed(api, f"Due {n} " + "x" * 30, deadline="2026-11-04", score=90)
    q = api.bus.subscribe()
    job(api, Sent())(api.clock())
    events = []
    while not q.empty():
        events.append(q.get_nowait())
    assert len(events) == 1 and events[0]["text"] and "(+5 more)" in events[0]["text"]
    assert api.store.conn.execute("SELECT COUNT(*) FROM telegram_alerts WHERE kind = 'deadline'").fetchone()[0] == 6
