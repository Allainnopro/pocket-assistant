"""The bot's side of Telegram: pairing, the fixed commands, the polling loop. No network."""

from datetime import timedelta

import pytest
from api_helpers import api  # noqa: F401
from test_api_opportunities import seed
from test_pipeline import add_mail

from assistant.engine import telegram_bot as bot
from assistant.notify import TelegramError

OWNER, STRANGER = 1001, 2002


def update(text, chat=OWNER, uid=1, kind="private"):
    return {"update_id": uid, "message": {"message_id": uid, "chat": {"id": chat, "type": kind}, "text": text}}


class Replies(list):
    def __call__(self, chat_id, text, buttons=None):
        self.append((chat_id, text, buttons))


def run(api, text, chat=OWNER, kind="private"):
    replies = Replies()
    bot.handle(update(text, chat, kind=kind), api.store, api.ctx, replies, api.clock())
    return replies


def pair(api):
    code, _ = bot.new_code(api.store, api.clock())
    run(api, f"/start {code}")
    assert api.store.get_state(bot.CHAT_KEY) == str(OWNER)


def test_the_right_code_pairs_this_chat(api):
    code, expires = bot.new_code(api.store, api.clock())
    assert len(code) == 6 and code.isdigit() and expires > api.clock()
    replies = run(api, f"/start {code}")
    assert api.store.get_state(bot.CHAT_KEY) == str(OWNER)
    assert replies[0][0] == OWNER and "Paired" in replies[0][1] and replies[0][2] == bot.BUTTONS


def test_wrong_codes_get_one_generic_reply_and_five_kill_the_code(api):
    code, _ = bot.new_code(api.store, api.clock())
    wrong = "000000" if code != "000000" else "111111"
    for _ in range(5):
        assert run(api, f"/start {wrong}")[0][1] == bot.NOT_PAIRED
    assert run(api, f"/start {code}")[0][1] == bot.NOT_PAIRED  # dead now
    assert api.store.get_state(bot.CHAT_KEY) is None


def test_an_expired_code_does_not_pair(api):
    code, _ = bot.new_code(api.store, api.clock())
    api.clock.advance(timedelta(minutes=11))
    assert run(api, f"/start {code}")[0][1] == bot.NOT_PAIRED
    assert api.store.get_state(bot.CHAT_KEY) is None


def test_pairing_needs_a_private_chat_and_ignores_other_text(api):
    code, _ = bot.new_code(api.store, api.clock())
    assert run(api, f"/start {code}", kind="group") == []
    assert run(api, "/today") == []
    assert api.store.get_state(bot.CHAT_KEY) is None


def test_after_pairing_other_chats_get_nothing(api):  # Review Focus 1
    pair(api)
    code, _ = bot.new_code(api.store, api.clock())
    assert run(api, "/today", chat=STRANGER) == []
    assert run(api, f"/start {code}", chat=STRANGER) == []
    assert api.store.get_state(bot.CHAT_KEY) == str(OWNER)


def test_today_lists_escaped_top_picks(api):
    pair(api)
    seed(api, "Hack <Night> & Co", score=95, url="https://devpost.com/h")
    text = run(api, "/today")[0][1]
    assert "Hack &lt;Night&gt; &amp; Co" in text and "devpost.com" in text


def test_deadlines_lists_the_next_seven_days_soonest_first(api):
    pair(api)
    seed(api, "Later", deadline="2026-11-08")
    seed(api, "Sooner", deadline="2026-11-04")
    seed(api, "Too far", deadline="2026-11-12")
    text = run(api, "/deadlines")[0][1]
    assert text.index("Sooner") < text.index("Later") and "Too far" not in text


def test_urgent_shows_sender_and_subject_never_the_body(api):
    pair(api)
    add_mail(api.store, "m1", subject="Exam room moved <b>", body="secret body text",
             sender="Dr. Lan <lan@uni.edu.vn>", domain="uni.edu.vn")
    api.store.conn.execute("UPDATE mail_items SET rule_urgent = 1, received_at = '2026-11-02T08:00:00+00:00'")
    api.store.conn.commit()
    text = run(api, "/urgent")[0][1]
    assert "Dr. Lan" in text and "Exam room moved &lt;b&gt;" in text
    assert "secret body" not in text and "lan@uni.edu.vn" not in text


def test_status_and_free_text(api):
    pair(api)
    assert "Last sync" in run(api, "/status")[0][1]
    assert run(api, "/today@pocket_bot")[0][1] != bot.HINT  # commands may carry the bot's name


class FakeApi:
    def __init__(self, *batches):
        self.batches, self.sent, self.offsets = list(batches), [], []

    def __call__(self, token, method, params, **_):
        if method == "getUpdates":
            self.offsets.append(params.get("offset"))
            batch = self.batches.pop(0)
            if isinstance(batch, Exception):
                raise batch
            return batch
        if method == "sendMessage":
            self.sent.append(params)
        return True


def test_polling_stores_the_offset_so_nothing_replays(api):  # Review Focus 5
    pair(api)
    fake = FakeApi([update("/status", uid=5)], [])
    poller = bot.TelegramBot(api.ctx, "123:x", call=fake, store=api.store)
    poller.poll_once()
    assert api.store.get_state(bot.OFFSET_KEY) == "5" and len(fake.sent) == 1
    poller.poll_once()
    assert fake.offsets == [None, 6] and len(fake.sent) == 1


@pytest.mark.parametrize("kind,problem", [("network", "unreachable"), ("bad_token", "bad_token")])
def test_polling_errors_back_off_and_show_as_a_problem(api, kind, problem):
    poller = bot.TelegramBot(api.ctx, "123:x", call=FakeApi(TelegramError(kind)), store=api.store)
    delay = poller.poll_once()
    assert delay >= 5 and api.bus.problems()["telegram"]["problem"] == problem


def test_a_blocked_bot_is_remembered(api):
    pair(api)
    fake = FakeApi([update("/status", uid=1)])

    def blocked(token, method, params, **kw):
        if method == "sendMessage":
            raise TelegramError("blocked")
        return fake(token, method, params, **kw)

    bot.TelegramBot(api.ctx, "123:x", call=blocked, store=api.store).poll_once()
    assert api.store.get_state(bot.BLOCKED_KEY) == "1"


def test_a_failing_update_is_skipped_not_fatal(api, monkeypatch):  # final review 1
    pair(api)
    calls = []

    def broken(update, *a, **kw):
        calls.append(update["update_id"])
        raise ValueError("bug")

    monkeypatch.setattr(bot, "handle", broken)
    poller = bot.TelegramBot(api.ctx, "123:x", call=FakeApi([update("/x", uid=8)]), store=api.store)
    assert poller.poll_once() == 0
    assert api.store.get_state(bot.OFFSET_KEY) == "8" and calls == [8]


def test_the_loop_survives_an_unexpected_error_and_reports_it(api, monkeypatch):  # final review 1
    def boom():
        api.ctx.stop.set()  # one round only
        raise RuntimeError("database is locked")

    poller = bot.TelegramBot(api.ctx, "123:x", call=FakeApi(), store=api.store)
    monkeypatch.setattr(poller, "poll_once", boom)
    poller.run()  # returns instead of raising
    assert api.bus.problems()["telegram"]["problem"] == "bot_error"


def test_email_domains_and_handles_cannot_become_links(api):  # final review 2
    pair(api)
    add_mail(api.store, "m1", subject="Verify now: paypa1-login.com or DM @support_uni",
             sender="Help @desk <a@b.com>", domain="b.com")
    api.store.conn.execute("UPDATE mail_items SET rule_urgent = 1, received_at = '2026-11-02T08:00:00+00:00'")
    api.store.conn.commit()
    text = run(api, "/urgent")[0][1]
    assert "paypa1-login.com" not in text and "@support_uni" not in text
    assert "paypa1-login.⁠com" in text and "@⁠support_uni" in text


def test_flagged_mail_never_shows_its_subject(api):  # final review 3
    pair(api)
    add_mail(api.store, "m1", subject="URGENT claim your prize", sender="X <x@y.com>", domain="y.com")
    api.store.conn.execute("UPDATE mail_items SET ai_urgent = 1, injection_flag = 1, "
                           "received_at = '2026-11-02T08:00:00+00:00'")
    api.store.conn.commit()
    text = run(api, "/urgent")[0][1]
    assert "claim your prize" not in text and bot.FLAGGED in text


def test_status_shows_spotify(api):
    pair(api)
    assert "Spotify: not set up" in run(api, "/status")[0][1]



def test_free_text_becomes_a_remote_command(api, monkeypatch):
    pair(api)
    asked = []
    monkeypatch.setattr(bot, "queue_remote", lambda db, ctx, text: asked.append(text) or "Sent to laptop: ok")
    assert run(api, "play skyfall on spotify")[0][1] == "Sent to laptop: ok"
    assert run(api, "open notepad", chat=STRANGER) == []
    assert asked == ["play skyfall on spotify"]
    assert "Last sync" in run(api, "/status")[0][1] and asked == ["play skyfall on spotify"]


def test_an_unknown_slash_command_gets_the_hint(api):
    pair(api)
    assert run(api, "/help")[0][1] == bot.HINT
