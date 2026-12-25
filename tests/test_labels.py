"""The labelling job: every sorted email from the last 30 days gets its Jarvis/ label in Gmail.

Run: pytest
"""

from datetime import datetime, timedelta, timezone

import pytest
from fake_imap import FakeImap, FakeMessage
from test_pipeline import add_mail

from assistant import gmail_imap
from assistant.config import load_config
from assistant.engine.labels import LabelJob
from assistant.store import Store
from assistant.vault import save

NOW = datetime(2026, 10, 25, 3, tzinfo=timezone.utc)
ID_1 = 1760000000000
ID_2 = ID_1 + 1


@pytest.fixture
def server(monkeypatch):
    fake = FakeImap(may_write=True, messages=[FakeMessage(uid=5, msgid=ID_1, labels="Work"),
                                              FakeMessage(uid=6, msgid=ID_2)])
    monkeypatch.setattr(gmail_imap.imaplib, "IMAP4_SSL", fake)
    save("gmail", "abcdefghijklmnop")
    return fake


@pytest.fixture
def store(tmp_path):
    store = Store(tmp_path / "a.db")
    yield store
    store.close()


@pytest.fixture
def lines():
    return []


@pytest.fixture
def job(tmp_path, store, server, lines):
    (tmp_path / "config.toml").write_text('[gmail]\naddress = "me@gmail.com"\n', encoding="utf-8")
    cfg = load_config(tmp_path / "config.toml")
    return LabelJob(store, lambda: gmail_imap.open_label_writer(cfg), lines.append)


def mail(store, msgid, kind, *, status="extracted", label=None, age=timedelta(days=1)):
    message_id = format(msgid, "x")
    add_mail(store, message_id)
    store.conn.execute("UPDATE mail_items SET rule_kind = ?, rule_sure = 1, status = ?, gmail_label = ?, "
                       "received_at = ? WHERE message_id = ?",
                       (kind, status, label, (NOW - age).isoformat(), message_id))
    store.commit()


def written(store, msgid):
    return store.conn.execute("SELECT gmail_label FROM mail_items WHERE message_id = ?",
                              (format(msgid, "x"),)).fetchone()[0]


def sign_ins(server):
    return server.commands.count("LOGIN")


def test_a_sorted_email_gets_its_label_once(store, server, job):
    mail(store, ID_1, "study")
    job(NOW)
    assert server.messages[0].labels == "Work Jarvis/Study"
    assert written(store, ID_1) == "Jarvis/Study" and not store.conn.in_transaction
    job(NOW)
    assert sign_ins(server) == 1


def test_a_new_kind_swaps_the_label(store, server, job):
    server.messages[0].labels = "Work Jarvis/Promos"
    mail(store, ID_1, "jobs", label="Jarvis/Promos")
    job(NOW)
    assert server.messages[0].labels == "Work Jarvis/Jobs" and written(store, ID_1) == "Jarvis/Jobs"


def test_a_kind_that_became_unsorted_loses_its_label(store, server, job):
    server.messages[0].labels = 'Work "Jarvis/Uni admin"'
    mail(store, ID_1, "unsorted", label="Jarvis/Uni admin")
    job(NOW)
    assert server.messages[0].labels == "Work" and written(store, ID_1) is None
    job(NOW)
    assert sign_ins(server) == 1


def test_a_jarvis_label_the_owner_made_is_left_alone(store, server, job):
    server.messages[0].labels = "Jarvis/Mine"
    mail(store, ID_1, "study")
    job(NOW)
    assert server.messages[0].labels == "Jarvis/Mine Jarvis/Study"


def test_waiting_unsorted_and_old_mail_is_left_alone(store, server, job):
    mail(store, ID_1, "study", status="new")
    mail(store, ID_2, "unsorted")
    mail(store, ID_2 + 1, "study", age=timedelta(days=31))
    job(NOW)
    assert sign_ins(server) == 0


def test_nothing_is_tried_while_the_mail_check_has_a_problem(store, server, job):
    mail(store, ID_1, "study")
    store.set_state("last_check_error", "auth_lost")
    job(NOW)
    assert sign_ins(server) == 0


def test_a_dropped_connection_is_finished_next_time(store, server, job):
    mail(store, ID_1, "study", age=timedelta(days=2))
    mail(store, ID_2, "jobs")
    server.fail_on_store = 2
    job(NOW)
    assert sorted([written(store, ID_1) is None, written(store, ID_2) is None]) == [False, True]
    job(NOW)
    assert (written(store, ID_1), written(store, ID_2)) == ("Jarvis/Study", "Jarvis/Jobs")
    assert server.messages[0].labels == "Work Jarvis/Study" and "Jarvis/Jobs" in server.messages[1].labels
    assert server.stores == 3  # the finished group isn't written again


def test_a_label_removed_by_hand_is_not_put_back(store, server, job):
    mail(store, ID_1, "study")
    job(NOW)
    server.messages[0].labels = "Work"
    job(NOW)
    assert sign_ins(server) == 1 and server.messages[0].labels == "Work"


def assert_only_counts(lines):
    for private in ("3 new jobs", "Job Alerts", "example.com", format(ID_1, "x")[:-1]):
        assert private not in " ".join(lines)


def test_an_email_gone_from_gmail_is_not_looked_for_again(store, server, job, lines):
    mail(store, ID_2 + 1, "study")
    job(NOW)
    assert written(store, ID_2 + 1) == "Jarvis/Study" and server.stores == 0
    assert lines == ["labels: 0 email(s) now Jarvis/Study, 1 not in Gmail"]
    assert_only_counts(lines)
    job(NOW)
    assert sign_ins(server) == 1


def test_an_empty_search_records_nothing(store, server, job, lines):
    mail(store, ID_1, "study")
    mail(store, ID_2, "jobs")
    server.search_hits = []
    job(NOW)
    assert (written(store, ID_1), written(store, ID_2)) == (None, None) and server.stores == 0
    assert lines == ["labels: Gmail's search found no mail at all; trying again later"]
    assert_only_counts(lines)
    server.search_hits = None
    job(NOW)
    assert (written(store, ID_1), written(store, ID_2)) == ("Jarvis/Study", "Jarvis/Jobs")


def test_a_brand_new_email_the_search_misses_is_tried_again(store, server, job):
    mail(store, ID_2 + 1, "study", age=timedelta(minutes=59))
    job(NOW)
    assert written(store, ID_2 + 1) is None
    server.messages.append(FakeMessage(uid=7, msgid=ID_2 + 1))
    job(NOW)
    assert written(store, ID_2 + 1) == "Jarvis/Study" and "Jarvis/Study" in server.messages[2].labels


def test_a_tripped_gate_is_not_hidden(store):
    def writer():
        raise PermissionError("the gate")

    mail(store, ID_1, "study")
    with pytest.raises(PermissionError):
        LabelJob(store, writer, lambda line: None)(NOW)
