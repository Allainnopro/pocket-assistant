"""Remote mode on the engine: picking the machine, queuing a Telegram command, expiring it."""

import json
from dataclasses import replace
from datetime import timedelta

import pytest
from api_helpers import PASSWORD, api, bearer  # noqa: F401
from test_api_commands import message, use_llm

from assistant.engine import remote

NOTEPAD = message(tool="open_app", args={"name": "notepad"}, say="Opening Notepad.")
CLOSE = message(tool="close_app", args={"name": "notepad"}, say="Closing Notepad.")


@pytest.fixture
def told(monkeypatch):
    sent = []
    monkeypatch.setattr(remote, "tell", lambda db, text: sent.append(text))
    return sent


def device(api, name, on=True, seen="2026-11-03 02:00:00"):
    did, _ = api.pair(name)
    api.store.conn.execute("UPDATE devices SET remote_on = ?, last_seen_at = ? WHERE id = ?", (int(on), seen, did))
    api.store.conn.commit()
    return did


def events(api):
    q = api.bus.subscribe()
    return q


def test_no_machine_in_remote_mode_is_refused_without_an_ai_call(api):
    device(api, "laptop", on=False)
    fake = use_llm(api, NOTEPAD)
    assert "No machine is in remote mode" in remote.queue_remote(api.store, api.app.state.ctx, "open notepad")
    assert fake.requests == []


def test_the_latest_seen_machine_is_the_target(api):
    device(api, "pc", seen="2026-11-03 01:00:00")
    laptop = device(api, "laptop", seen="2026-11-03 02:30:00")
    target, text, _ = remote.pick_target(api.store, "open notepad")
    assert (target["id"], text) == (laptop, "open notepad")


def test_on_a_name_picks_that_machine_and_leaves_other_words(api):
    pc = device(api, "PC", seen="2026-11-03 01:00:00")
    device(api, "laptop", seen="2026-11-03 02:30:00")
    target, text, _ = remote.pick_target(api.store, "open notepad on pc")
    assert (target["id"], text) == (pc, "open notepad")
    target, text, _ = remote.pick_target(api.store, "play skyfall on spotify")
    assert text == "play skyfall on spotify"


def test_a_named_machine_without_remote_mode_is_refused(api):
    device(api, "pc", on=False)
    device(api, "laptop")
    target, _, reason = remote.pick_target(api.store, "open notepad on pc")
    assert target is None and "pc isn't in remote mode" in reason


def test_a_harmless_command_is_queued_for_its_target_only(api):  # Review Focus 1
    device(api, "pc", seen="2026-11-03 01:00:00")
    laptop = device(api, "laptop", seen="2026-11-03 02:30:00")
    use_llm(api, NOTEPAD)
    q = events(api)
    reply = remote.queue_remote(api.store, api.app.state.ctx, "open notepad")
    assert reply == "Sent to laptop: Opening Notepad."
    row = api.store.conn.execute("SELECT * FROM commands").fetchone()
    assert (row["device_id"], row["status"], row["source"], row["tool"]) == (laptop, "proposed", "telegram", "open_app")
    event = q.get_nowait()
    assert event == {"kind": "remote_command", "id": row["id"], "device_id": laptop, "tool": "open_app",
                     "args": {"name": "notepad"}, "say": "Opening Notepad."}


def test_a_change_command_never_reaches_a_laptop(api):  # Review Focus 2
    device(api, "laptop")
    use_llm(api, CLOSE)
    q = events(api)
    assert remote.queue_remote(api.store, api.app.state.ctx, "close notepad") == "That needs a confirm at the laptop."
    assert q.empty()
    assert api.store.conn.execute("SELECT status FROM commands").fetchone()[0] == "refused"


def test_no_tool_fits_answers_the_ais_line(api):
    device(api, "laptop")
    use_llm(api, message(say="I can't do that."))
    assert remote.queue_remote(api.store, api.app.state.ctx, "make tea") == "I can't do that."


def test_a_telegram_outcome_goes_to_the_chat_and_a_bar_one_does_not(api, told):
    did, key = api.pair("laptop")
    api.store.set_state("telegram_chat_id", "1001")
    tg = api.store.add_command(device_id=did, text="open notepad", tool="open_app", args={}, tier="harmless",
                               status="proposed", source="telegram")
    bar = api.store.add_command(device_id=did, text="open notepad", tool="open_app", args={}, tier="harmless",
                                status="proposed")
    for cid, status, detail in ((tg, "ok", "Opened Notepad <x>"), (bar, "ok", "Opened Notepad")):
        r = api.client.post(f"/api/commands/{cid}/outcome", json={"status": status, "detail": detail},
                            headers=bearer(key))
        assert r.status_code == 200
    assert told == ["Opened Notepad &lt;x&gt;"]


def test_an_unanswered_command_expires_once_and_a_late_outcome_is_refused(api, told):  # Review Focus 3
    did, key = api.pair("laptop")
    old = api.store.add_command(device_id=did, text="open notepad", tool="open_app", args={}, tier="harmless",
                                status="proposed", source="telegram")
    fresh = api.store.add_command(device_id=did, text="open paint", tool="open_app", args={}, tier="harmless",
                                  status="proposed", source="telegram")
    bar = api.store.add_command(device_id=did, text="open x", tool="open_app", args={}, tier="harmless",
                                status="proposed")
    now = api.clock()
    for cid, age in ((old, 61), (fresh, 30), (bar, 600)):
        api.store.conn.execute("UPDATE commands SET created_at = ? WHERE id = ?",
                               ((now - timedelta(seconds=age)).strftime("%Y-%m-%d %H:%M:%S"), cid))
    api.store.conn.commit()
    remote.expire(api.store, now)
    remote.expire(api.store, now)
    statuses = dict(api.store.conn.execute("SELECT id, status FROM commands").fetchall())
    assert statuses == {old: "failed", fresh: "proposed", bar: "proposed"}
    assert len(told) == 1 and "laptop" in told[0] and "open notepad" in told[0]
    r = api.client.post(f"/api/commands/{old}/outcome", json={"status": "ok", "detail": "late"}, headers=bearer(key))
    assert r.status_code == 409
