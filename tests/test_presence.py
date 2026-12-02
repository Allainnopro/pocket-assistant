"""Where the owner is, and delivery by it: the PC they're using, Telegram when away, both for urgent."""

from datetime import timedelta

from api_helpers import PASSWORD, api, bearer  # noqa: F401

from assistant.engine import presence


def active(api, name, minutes_ago=0, revoked=False):
    did, key = api.pair(name)
    when = (api.clock() - timedelta(minutes=minutes_ago)).isoformat(timespec="seconds")
    api.store.conn.execute("UPDATE devices SET active_at = ?, revoked_at = ? WHERE id = ?",
                           (when, "x" if revoked else None, did))
    api.store.conn.commit()
    return did, key


def test_presence_endpoint_notes_activity(api):
    did, key = api.pair("laptop")
    r = api.client.post("/api/presence", json={"active": True}, headers=bearer(key))
    assert r.status_code == 200 and r.json() == {"device_id": did}
    first = api.store.conn.execute("SELECT active_at FROM devices WHERE id = ?", (did,)).fetchone()[0]
    assert first
    api.clock.advance(timedelta(minutes=1))
    api.client.post("/api/presence", json={"active": False}, headers=bearer(key))
    assert api.store.conn.execute("SELECT active_at FROM devices WHERE id = ?", (did,)).fetchone()[0] == first
    assert api.client.post("/api/presence", json={"active": True}, headers=bearer(PASSWORD)).status_code == 403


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
