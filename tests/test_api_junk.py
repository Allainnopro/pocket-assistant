"""The junk in the Gmail inbox: listing it, and archiving what the owner ticked.

Run: pytest
"""

from dataclasses import replace

import pytest
from api_helpers import PASSWORD, api, bearer  # noqa: F401
from fake_imap import INBOX, FakeImap, FakeMessage
from test_api_emails import mail_at, mark

from assistant import gmail_imap
from assistant.config import load_config
from assistant.vault import save

FIRST = 0x1800000000000000  # ids as long as Gmail's: 16 characters
STARRED = INBOX + r' "\\Starred"'
TROUBLE = "Can't reach Gmail right now. Try again in a minute."
NOT_CONNECTED = "This engine isn't connected to Gmail."


@pytest.fixture
def server(api, tmp_path, monkeypatch):
    """The fake Gmail, wired into the API as the engine wires the real one."""
    fake = FakeImap(may_write=True)
    monkeypatch.setattr(gmail_imap.imaplib, "IMAP4_SSL", fake)
    save("gmail", "abcdefghijklmnop")
    (tmp_path / "gmail.toml").write_text('[gmail]\naddress = "me@gmail.com"\n', encoding="utf-8")
    cfg = load_config(tmp_path / "gmail.toml")
    api.app.state.ctx = replace(api.ctx, gmail=lambda: gmail_imap.open_mailbox(cfg),
                                label_writer=lambda: gmail_imap.open_label_writer(cfg))
    return fake


def junk(api, server, n, kind="promo", *, labels=INBOX, when="2026-11-02T01:00:00+00:00", status="extracted",
         **columns):
    """One sorted email, in the database and in the fake Gmail. Returns its id."""
    message_id = format(FIRST + n, "x")
    mail_at(api, message_id, when=when)
    mark(api, message_id, rule_kind=kind, rule_sure=1, status=status, **columns)
    server.messages.append(FakeMessage(uid=n + 1, msgid=FIRST + n, labels=labels))
    return message_id


def listed(api):
    return [e["message_id"] for e in api.get("/api/emails/junk")["items"]]


def archive(api, message_ids):
    return api.client.post("/api/emails/archive", json={"message_ids": message_ids}, headers=bearer(PASSWORD))


def stores(server):
    return [c for c in server.commands if c.startswith("UID STORE")]


def test_junk_is_what_is_in_the_inbox_now(api, server):
    older = junk(api, server, 0, "social", when="2026-11-01T01:00:00+00:00", status="no_items")
    newer = junk(api, server, 1, "promo")  # extracted
    dropped = junk(api, server, 12, "promo", when="2026-10-31T01:00:00+00:00", status="filtered")
    junk(api, server, 2, labels="Work")  # already archived
    junk(api, server, 3, labels=STARRED)
    junk(api, server, 4, rule_urgent=1)
    junk(api, server, 5, needs_action=1)
    junk(api, server, 6, injection_flag=1)
    junk(api, server, 7, status="new")
    junk(api, server, 8, when="2026-10-03T01:00:00+00:00")  # 31 days old
    for n, kind in enumerate(("study", "uni_mass", "accounts"), start=9):
        junk(api, server, n, kind)

    body = api.get("/api/emails/junk")
    assert [e["message_id"] for e in body["items"]] == [newer, older, dropped] and body["truncated"] is False
    assert not any(c.startswith("SELECT") for c in server.commands)


@pytest.mark.parametrize("status", ["expired", "refused", "invalid", "error"])
def test_mail_the_ai_never_read_is_not_junk(api, server, status):
    a = junk(api, server, 0, status=status)  # nobody knows whether it asks for something
    assert listed(api) == []
    server.commands.clear()
    assert archive(api, [a]).status_code == 409
    assert server.commands == [] and INBOX in server.messages[0].labels


def test_the_inbox_is_read_from_the_labels_not_from_the_search(api, server, monkeypatch):
    junk(api, server, 0, labels="Work")
    stale = server._search  # Gmail's index still says it is in the inbox
    monkeypatch.setattr(server, "_search", lambda args: stale((args[0], args[1].replace("in:inbox ", ""))
                                                             if args[0] == "X-GM-RAW" else args))
    assert listed(api) == []


def test_archiving_takes_only_the_ticked_ones_out_of_the_inbox(api, server):
    a, b, _ = (junk(api, server, n) for n in range(3))
    r = archive(api, [a, b, a])  # ticked twice counts once
    assert r.status_code == 200 and r.json() == {"archived": 2, "kept": 0}
    assert [INBOX in m.labels for m in server.messages] == [False, False, True]
    assert stores(server) == [r"UID STORE 1,2 -X-GM-LABELS (\Inbox)"]


def test_an_id_that_is_not_junk_refuses_the_whole_request(api, server):
    promo, study = junk(api, server, 0), junk(api, server, 1, "study")
    r = archive(api, [promo, study])
    assert r.status_code == 409 and r.json()["detail"] == "The junk list changed. Open it again."
    assert server.commands == []


def test_an_email_starred_since_the_list_opened_is_kept(api, server):
    a, b = junk(api, server, 0), junk(api, server, 1)
    assert set(listed(api)) == {a, b}
    server.messages[1].labels = STARRED
    assert archive(api, [a, b]).json() == {"archived": 1, "kept": 1}
    assert INBOX in server.messages[1].labels
    server.commands.clear()
    assert archive(api, [b]).json() == {"archived": 0, "kept": 1}
    assert stores(server) == []  # nothing left to archive, nothing sent


def test_the_answer_counts_what_really_left(api, server):
    a, b = junk(api, server, 0), junk(api, server, 1)
    server.refuse_store = {2}
    assert archive(api, [a, b]).json() == {"archived": 1, "kept": 1}


def test_an_empty_read_back_is_not_reported_as_archived(api, server, monkeypatch):
    a, b = junk(api, server, 0), junk(api, server, 1)
    store = server._store

    def then_find_nothing(*args):
        server.search_hits = []
        return store(*args)

    monkeypatch.setattr(server, "_store", then_find_nothing)
    assert archive(api, [a, b]).json() == {"archived": 0, "kept": 2}


def test_two_hundred_emails_fit_in_one_request(api, server):
    for n in range(201):
        junk(api, server, n, when=f"2026-11-02T01:{n // 60:02}:{n % 60:02}+00:00")
    junk(api, server, 201, labels="Work")  # the newest of all, but archived: it takes no place
    body = api.get("/api/emails/junk")
    ids = [e["message_id"] for e in body["items"]]
    assert ids == [format(FIRST + n, "x") for n in range(200, 0, -1)] and body["truncated"] is True
    r = archive(api, ids)
    assert r.status_code == 200 and r.json() == {"archived": 200, "kept": 0}
    assert archive(api, ids + [format(FIRST, "x")]).status_code == 422
    assert archive(api, []).status_code == 422


@pytest.mark.parametrize("break_it", [
    lambda server: setattr(server, "greeting_error", OSError("secret server text")),
    lambda server: setattr(server, "refuse_login", True),
], ids=["unreachable", "password refused"])
def test_gmail_trouble_is_a_503_without_the_server_text(api, server, break_it):
    a = junk(api, server, 0)
    break_it(server)
    for r in (api.client.get("/api/emails/junk", headers=bearer(PASSWORD)), archive(api, [a])):
        assert r.status_code == 503 and r.json() == {"detail": TROUBLE}


def test_a_refusal_halfway_is_a_503_and_a_retry_tells_the_truth(api, server, monkeypatch):
    a, b = junk(api, server, 0), junk(api, server, 1)
    store = server._store

    def one_then_no(uids, change, labels):
        monkeypatch.setattr(server, "_store", store)  # only the first STORE fails
        store(uids.split(",")[0], change, labels)
        return "NO", [b"secret server text"]

    monkeypatch.setattr(server, "_store", one_then_no)
    r = archive(api, [a, b])
    assert r.status_code == 503 and r.json() == {"detail": TROUBLE}
    assert sorted(INBOX in m.labels for m in server.messages) == [False, True]
    assert archive(api, [a, b]).json() == {"archived": 2, "kept": 0}


def test_a_tripped_gate_is_not_passed_off_as_gmail_trouble(api, server, monkeypatch):
    a = junk(api, server, 0)
    monkeypatch.setattr(gmail_imap.LabelWriter, "archive", lambda box, uids: box.add_label(uids, "Other"))
    with pytest.raises(PermissionError):
        archive(api, [a])


def test_a_dev_engine_refuses_both(api):
    for r in (api.client.get("/api/emails/junk", headers=bearer(PASSWORD)), archive(api, ["a"])):
        assert r.status_code == 503 and r.json() == {"detail": NOT_CONNECTED}


def test_both_need_a_password(api, server):
    assert api.client.get("/api/emails/junk").status_code == 401
    assert api.client.post("/api/emails/archive", json={"message_ids": ["a"]}).status_code == 401
    assert server.commands == []
