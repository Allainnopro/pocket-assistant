"""Where the owner is, and delivery by it: the PC they're using, Telegram when away, both for urgent."""

from datetime import timedelta

from api_helpers import PASSWORD, api, bearer  # noqa: F401

from assistant.engine import presence


def active(api, name, minutes_ago=0, revoked=False, seen_seconds_ago=0):
    did, key = api.pair(name)
    when = (api.clock() - timedelta(minutes=minutes_ago)).isoformat(timespec="seconds")
    seen = (api.clock() - timedelta(seconds=seen_seconds_ago)).isoformat(timespec="seconds")
    api.store.conn.execute("UPDATE devices SET active_at = ?, seen_at = ?, revoked_at = ? WHERE id = ?",
                           (when, seen, "x" if revoked else None, did))
    api.store.conn.commit()
    return did, key


def post(api, key, idle):
    return api.client.post("/api/presence", json={"idle_seconds": idle}, headers=bearer(key))


def test_presence_stores_the_last_input_time_not_the_report_time(api):  # final review 1
    did, key = api.pair("laptop")
    r = post(api, key, 240)
    assert r.status_code == 200 and r.json() == {"device_id": did}
    row = api.store.conn.execute("SELECT active_at, seen_at FROM devices WHERE id = ?", (did,)).fetchone()
    assert row["active_at"] == (api.clock() - timedelta(seconds=240)).isoformat(timespec="seconds")
    assert row["seen_at"] == api.clock().isoformat(timespec="seconds")
    assert api.client.post("/api/presence", json={"idle_seconds": 1}, headers=bearer(PASSWORD)).status_code == 403


def test_away_is_noticed_five_minutes_after_the_last_input(api):  # Review Focus 2 with real reports
    did, key = api.pair("laptop")
    post(api, key, 290)  # still active by the app's own rule
    api.clock.advance(timedelta(seconds=20))
    assert presence.at_pc(api.store, api.clock()) is None  # 310 s since the last input


def test_the_machine_used_last_wins_not_the_one_that_reported_last(api):  # Review Focus 5
    _, laptop_key = api.pair("laptop")
    _, pc_key = api.pair("pc")
    post(api, laptop_key, 5)
    api.clock.advance(timedelta(seconds=30))
    post(api, pc_key, 120)  # reported later, but idle longer
    assert presence.at_pc(api.store, api.clock())["name"] == "laptop"


def test_a_machine_that_stopped_reporting_is_not_there(api):  # final review 4: lid closed, app gone
    active(api, "laptop", minutes_ago=1, seen_seconds_ago=100)
    assert presence.at_pc(api.store, api.clock()) is None


def test_at_pc_is_the_latest_active_device_within_five_minutes(api):
    assert presence.at_pc(api.store, api.clock()) is None
    active(api, "pc", minutes_ago=3)
    laptop, _ = active(api, "laptop", minutes_ago=1)
    active(api, "old", minutes_ago=0, revoked=True)
    assert presence.at_pc(api.store, api.clock())["id"] == laptop
    api.clock.advance(timedelta(minutes=5))
    assert presence.at_pc(api.store, api.clock()) is None  # Review Focus 2: away


def deliver(api, urgent, telegram_ok=True):
    sent = []
    q = api.bus.subscribe()
    went = presence.deliver(api.store, api.bus, pc_line="Deadline soon: X", telegram_html="<b>X</b>",
                            urgent=urgent, now=api.clock(), open="today",
                            telegram=lambda html: sent.append(html) or telegram_ok)
    events = []
    while not q.empty():
        events.append(q.get_nowait())
    return went, sent, events


def test_present_and_not_urgent_goes_to_the_pc_only(api):  # Review Focus 1
    laptop, _ = active(api, "laptop")
    went, sent, events = deliver(api, urgent=False)
    assert went == ["pc"] and sent == []
    assert events == [{"kind": "pc_alert", "device_id": laptop, "text": "Deadline soon: X", "open": "today"}]


def test_urgent_goes_to_both(api):
    active(api, "laptop")
    went, sent, _ = deliver(api, urgent=True)
    assert went == ["pc", "telegram"] and sent == ["<b>X</b>"]


def test_away_goes_to_telegram_only(api):
    active(api, "laptop", minutes_ago=6)
    went, sent, events = deliver(api, urgent=False)
    assert went == ["telegram"] and events == []


def test_a_failed_telegram_send_is_not_counted(api):
    went, _, _ = deliver(api, urgent=False, telegram_ok=False)
    assert went == []
