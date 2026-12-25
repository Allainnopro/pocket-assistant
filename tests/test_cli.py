"""CLI error-handling tests: expected failures exit cleanly, from one place.

Run: pytest
"""


import pytest
from fake_mailbox import FakeMailbox

from assistant import gmail_imap
from assistant.cli import build_query, main, sync_mail
from assistant.config import Config
from assistant.config import load_config
from assistant.errors import AssistantError, ConfigError


def test_library_code_raises_a_catchable_error(tmp_path):
    # A plain Exception subclass, so a scheduler's `except Exception` can catch it
    with pytest.raises(ConfigError) as info:
        load_config(tmp_path / "missing.toml")
    assert isinstance(info.value, Exception)
    assert isinstance(info.value, AssistantError)


def test_cli_turns_expected_failures_into_a_clean_exit(tmp_path):
    with pytest.raises(SystemExit) as info:
        main(["--config", str(tmp_path / "missing.toml"), "stats"])
    assert "Config file not found" in str(info.value.code)


def test_query_always_excludes_own_sent_mail_even_if_config_forgets():
    assert build_query("from:devpost.com newer_than:{days}d", 3) == (
        "from:devpost.com newer_than:3d -in:sent -in:drafts"
    )


def test_sync_skips_own_mail_and_marks_mail_to_me(tmp_path, monkeypatch):
    from test_parser import make_message

    incoming = make_message("Devpost <hello@devpost.com>", "Me.Name+devpost@gmail.com", "Hackathon", [], msg_id="in")
    mine = make_message("me.name@gmail.com", "l@uts.edu.au", "My reply", [], msg_id="mine")
    mine["labelIds"] = ["SENT"]
    no_labels = make_message("a@b.com", "list@b.com", "Newsletter", [], msg_id="nolabels")
    del no_labels["labelIds"]
    fake = FakeMailbox([incoming, mine, no_labels], address="me.name@gmail.com")
    monkeypatch.setattr(gmail_imap, "open_mailbox", lambda cfg: fake)

    cfg = Config("newer_than:{days}d", 50, ("me@uni.edu.vn",), tmp_path / "a.db", 4000)
    assert sync_mail(cfg, days=3) == (2, 1)  # your own reply is skipped, not stored

    assert fake.queries == ["newer_than:3d -in:sent -in:drafts"]
    from assistant.store import Store
    store = Store(cfg.db_path)
    assert store.has("in") and store.has("nolabels") and not store.has("mine")
    rows = dict(store.conn.execute("SELECT message_id, to_me FROM mail_items").fetchall())
    assert rows == {"in": 1, "nolabels": 0}


def test_link_audit_reads_raw_links_and_reports_names_only(tmp_path, monkeypatch):
    from test_parser import b64, make_message
    from assistant.cli import link_audit

    html = '<a href="https://www.linkedin.com/comm/jobs/view/42/?otpToken=SECRET&trk=x">AI Intern</a>'
    alert = make_message("j@linkedin.com", "me@gmail.com", "Jobs",
                         [{"mimeType": "text/html", "body": {"data": b64(html)}}], msg_id="a1")
    fake = FakeMailbox([alert], address="me@gmail.com")
    monkeypatch.setattr(gmail_imap, "open_mailbox", lambda cfg: fake)
    cfg = Config("newer_than:{days}d", 50, (), tmp_path / "a.db", 4000)

    report = link_audit(cfg, days=7)
    assert report[0]["host"] == "www.linkedin.com"
    assert set(report[0]["dropped_params"]) == {"otpToken", "trk"}
    assert "SECRET" not in repr(report)
    assert not (tmp_path / "a.db").exists()  # an audit stores nothing


def test_one_unparseable_email_does_not_stop_the_sync(tmp_path, monkeypatch):
    from test_parser import make_message
    from assistant import ingest

    good = make_message("Devpost <hello@devpost.com>", "me@gmail.com", "Hackathon", [], msg_id="good")
    bad = make_message("x@y.com", "me@gmail.com", "Boom", [], msg_id="bad")
    fake = FakeMailbox([bad, good], address="me@gmail.com")
    monkeypatch.setattr(gmail_imap, "open_mailbox", lambda cfg: fake)
    real = ingest.build_mail_item

    def explode_on_bad(raw, *args):
        if raw["id"] == "bad":
            raise ValueError("odd link")
        return real(raw, *args)

    monkeypatch.setattr(ingest, "build_mail_item", explode_on_bad)
    cfg = Config("newer_than:{days}d", 50, (), tmp_path / "a.db", 4000)
    assert sync_mail(cfg, days=3) == (1, 1)


def _filter_setup(tmp_path):
    from assistant.models import MailItem
    from assistant.store import Store

    (tmp_path / "profile.toml").write_text('[filter]\ndrop_sender_domains = ["discord.com"]\n', encoding="utf-8")
    cfg = Config("q", 50, (), tmp_path / "a.db", 4000, tmp_path / "profile.toml")
    store = Store(cfg.db_path)
    for mid, subject, domain in (("otp", "Your verification code is 482913", "google.com"),
                                 ("chat", "New message in #general", "discord.com"),
                                 ("jam", "Build Your Game Challenge", "jetbrains.com")):
        store.add(MailItem(mid, "t", "2026-10-14T10:00:00+00:00", f"x@{domain}", domain, True, 1,
                           subject, "s", "body", "other", ["INBOX"]))
    store.commit()
    store.close()
    return cfg


def test_filter_dry_run_changes_nothing(tmp_path, capsys):
    from assistant.cli import run_filter
    from assistant.store import Store

    cfg = _filter_setup(tmp_path)
    assert run_filter(cfg, dry_run=True) == {"one-time-code": 1, "sender:discord.com": 1, "kept": 1}
    assert "would drop [one-time-code]" in capsys.readouterr().out
    assert len(Store(cfg.db_path).queue()) == 3


def test_filter_drops_noise_and_keeps_the_rest(tmp_path):
    from assistant.cli import run_filter
    from assistant.store import Store

    cfg = _filter_setup(tmp_path)
    run_filter(cfg)
    store = Store(cfg.db_path)
    assert [r["message_id"] for r in store.queue()] == ["jam"]
    rows = dict(store.conn.execute("SELECT message_id, status_detail FROM mail_items WHERE status = 'filtered'"))
    assert rows == {"otp": "one-time-code", "chat": "sender:discord.com"}


def _age_all_rows(cfg, days=8):
    from assistant.store import Store
    store = Store(cfg.db_path)
    store.conn.execute(f"UPDATE mail_items SET inserted_at = datetime('now', '-{days} days')")
    store.commit()
    store.close()


def test_expired_mail_is_reported_not_counted_as_kept(tmp_path, capsys):
    from assistant.cli import run_filter
    from assistant.store import Store

    cfg = _filter_setup(tmp_path)
    _age_all_rows(cfg)
    assert run_filter(cfg) == {}  # the sweep ran first: nothing left in the queue
    assert "will not be extracted" in capsys.readouterr().err
    assert {r["status"] for r in Store(cfg.db_path).conn.execute("SELECT status FROM mail_items")} == {"expired"}


def test_a_broken_profile_does_not_stop_the_privacy_sweep(tmp_path):
    from assistant.cli import run_filter
    from assistant.errors import ConfigError
    from assistant.store import Store

    cfg = _filter_setup(tmp_path)
    _age_all_rows(cfg)
    (tmp_path / "profile.toml").write_text("[boosts]\nAI = 20\n", encoding="utf-8")  # typo'd section
    with pytest.raises(ConfigError):
        run_filter(cfg)
    bodies = [r[0] for r in Store(cfg.db_path).conn.execute("SELECT body_text FROM mail_items")]
    assert bodies == ["", "", ""]


def test_sync_also_sweeps_old_bodies(tmp_path, monkeypatch):
    from test_parser import make_message
    from assistant.store import Store

    cfg = _filter_setup(tmp_path)
    _age_all_rows(cfg)
    fake = FakeMailbox([make_message("a@devpost.com", "me@gmail.com", "Hackathon", [], msg_id="new1")], address="me@gmail.com")
    monkeypatch.setattr(gmail_imap, "open_mailbox", lambda cfg: fake)
    sync_mail(cfg, days=3)
    rows = dict(Store(cfg.db_path).conn.execute("SELECT message_id, status FROM mail_items"))
    assert rows == {"otp": "expired", "chat": "expired", "jam": "expired", "new1": "new"}


def test_a_locked_database_gives_a_clean_message(tmp_path, monkeypatch):
    import sqlite3
    from assistant import cli

    (tmp_path / "config.toml").write_text("", encoding="utf-8")

    def locked(*args, **kwargs):
        raise sqlite3.OperationalError("database is locked")

    monkeypatch.setattr(cli, "Store", locked)
    with pytest.raises(SystemExit) as info:
        main(["--config", str(tmp_path / "config.toml"), "stats"])
    assert "busy" in str(info.value.code)


# --- Step 5: [llm] config and `assistant costs` -------------------------------------

def test_llm_settings_default_to_the_approved_plan(tmp_path):
    (tmp_path / "config.toml").write_text("", encoding="utf-8")
    llm = load_config(tmp_path / "config.toml").llm
    assert (llm.extract_model, llm.digest_model, llm.digest_effort) == ("claude-haiku-5-5", "claude-opus-5-5", "low")
    assert (llm.caps.monthly_soft_usd, llm.caps.daily_usd) == (10.0, 1.5)


@pytest.mark.parametrize("section, message", [
    ('digest_effort = "lowest"', "digest_effort must be one of"),
    ('daily_cap = 1.0', "unknown key"),
    ('monthly_soft_cap_usd = "5"', "number of dollars"),
    ('monthly_soft_cap_usd = 0', "number of dollars"),
    ('digest_model = "gpt-5"', "Claude model id"),
    ('digest_model = "claude-sonnet-4-6"', "has no price"),         # would be priced at $10/$50
    ('extract_model = "claude-sonnet-5-5"', "extract_model must be one of"),  # 400s with thinking off
    ('extract_model = "claude-haiku-4-5"', "extract_model must be one of"),   # has no effort setting
    ('daily_cap_usd = 0.3', "below one digest's worst case"),        # Opus digest reserves $0.43
    ('monthly_soft_cap_usd = 0.4', "below one digest's worst case"),
])
def test_llm_settings_mistakes_fail_loudly(tmp_path, section, message):
    (tmp_path / "config.toml").write_text(f"[llm]\n{section}\n", encoding="utf-8")
    with pytest.raises(ConfigError, match=message):
        load_config(tmp_path / "config.toml")


def test_the_cap_error_names_a_figure_that_works(tmp_path):
    # One Opus digest's worst case is $0.672: the message rounds UP, so following it works
    (tmp_path / "config.toml").write_text("[llm]\ndaily_cap_usd = 0.67\n", encoding="utf-8")
    with pytest.raises(ConfigError, match=r"worst case \(\$0\.68 with claude-opus-5-5\)"):
        load_config(tmp_path / "config.toml")
    (tmp_path / "config.toml").write_text("[llm]\ndaily_cap_usd = 0.68\n", encoding="utf-8")
    assert load_config(tmp_path / "config.toml").llm.caps.daily_usd == 0.68


def test_a_dated_model_id_is_accepted(tmp_path):
    (tmp_path / "config.toml").write_text('[llm]\ndigest_model = "claude-opus-4-8-20260801"\n', encoding="utf-8")
    assert load_config(tmp_path / "config.toml").llm.digest_model == "claude-opus-4-8-20260801"


def test_costs_command_shows_spend_tokens_and_estimates(tmp_path, capsys):
    import re
    from datetime import datetime, timezone

    from assistant.cli import show_costs
    from assistant.costs import Usage
    from assistant.store import Store

    (tmp_path / "config.toml").write_text("", encoding="utf-8")
    cfg = load_config(tmp_path / "config.toml")
    now = datetime(2026, 10, 15, 3, tzinfo=timezone.utc)
    store = Store(cfg.db_path)

    def call(purpose, model, estimate):
        return store.llm_call(now_utc=now, purpose=purpose, model=model, estimate_usd=estimate, caps=cfg.llm.caps)

    with call("extract", "claude-haiku-5-5", 0.001) as c:     # $0.00034
        c.settle("ok", [("claude-haiku-5-5", Usage(1_900, 300))])
    with call("digest", "claude-opus-5-5", 0.432) as c:       # $0.05
        c.settle("ok", [("claude-opus-5-5", Usage(4_000, 1_700, thinking_tokens=1_000))])
    with pytest.raises(TimeoutError):
        with call("digest", "claude-opus-5-5", 0.432):        # no usage: the $0.432 estimate stays
            raise TimeoutError
    store.close()
    show_costs(cfg, now_utc=now)
    out = capsys.readouterr().out
    assert "this month: $0.4823 of $10.00 soft cap (5%)" in out
    assert re.search(r"digest +claude-opus-5-5 +ok +1 +\$0\.0500 +4,000 +1,700 +1,000 ", out)
    assert re.search(r"extract +claude-haiku-5-5 +ok +1 +\$0\.0003 +1,900 +300 +0 ", out)
    assert re.search(r"digest +claude-opus-5-5 +unknown +1 +\$0\.4320 ", out)
    assert "count at their worst-case estimate" in out


def test_the_gmail_address_is_read_and_lower_cased(tmp_path):
    (tmp_path / "config.toml").write_text("", encoding="utf-8")
    assert load_config(tmp_path / "config.toml").gmail_address == ""
    (tmp_path / "config.toml").write_text('[gmail]\naddress = "Me.Name@Gmail.com"\n', encoding="utf-8")
    assert load_config(tmp_path / "config.toml").gmail_address == "me.name@gmail.com"


@pytest.mark.parametrize("value", ['"me"', "5"])
def test_an_address_without_at_is_refused(tmp_path, value):
    (tmp_path / "config.toml").write_text(f"[gmail]\naddress = {value}\n", encoding="utf-8")
    with pytest.raises(ConfigError, match="address"):
        load_config(tmp_path / "config.toml")


# --- signing in over IMAP ------------------------------------------------------------------------

@pytest.fixture
def imap_cfg(tmp_path, monkeypatch):
    from fake_imap import FakeImap, FakeMessage

    from assistant import gmail_imap

    (tmp_path / "config.toml").write_text('[gmail]\naddress = "me@gmail.com"\n', encoding="utf-8")
    server = FakeImap(messages=[FakeMessage(uid=5, msgid=1760000000000)])
    monkeypatch.setattr(gmail_imap.imaplib, "IMAP4_SSL", server)
    return tmp_path / "config.toml", server


def test_auth_signs_in_and_opens_no_browser(imap_cfg, capsys):
    from assistant.vault import save

    config, server = imap_cfg
    save("gmail", "abcdefghijklmnop")
    main(["--config", str(config), "auth"])
    assert "Signed in to Gmail as me@gmail.com" in capsys.readouterr().out
    assert server.logged_out


def test_a_good_sign_in_removes_the_old_google_token(imap_cfg, vault, capsys):
    from assistant.vault import KEYRING_SERVICE, save

    config, _ = imap_cfg
    old = (KEYRING_SERVICE, "gmail-oauth-token")
    vault[old] = '{"refresh_token": "old"}'
    save("gmail", "abcdefghijklmnop")
    main(["--config", str(config), "auth"])
    assert "Removed the old Google sign-in." in capsys.readouterr().out
    assert old not in vault and vault[(KEYRING_SERVICE, "gmail-app-password")] == "abcdefghijklmnop"
    main(["--config", str(config), "auth"])  # nothing left to remove: nothing to say
    assert "Removed" not in capsys.readouterr().out


def test_a_refused_sign_in_keeps_the_old_google_token(imap_cfg, vault):
    from assistant.vault import KEYRING_SERVICE, save

    config, server = imap_cfg
    server.refuse_login = True
    vault[(KEYRING_SERVICE, "gmail-oauth-token")] = '{"refresh_token": "old"}'
    save("gmail", "abcdefghijklmnop")
    with pytest.raises(SystemExit):
        main(["--config", str(config), "auth"])
    assert (KEYRING_SERVICE, "gmail-oauth-token") in vault


def test_auth_without_a_password_says_what_to_run(imap_cfg):
    config, _ = imap_cfg
    with pytest.raises(SystemExit) as info:
        main(["--config", str(config), "auth"])
    assert "set-key gmail" in str(info.value.code)


def test_set_key_gmail_tests_the_sign_in(imap_cfg, capsys, monkeypatch):
    import io

    config, server = imap_cfg
    monkeypatch.setattr("sys.stdin", io.StringIO("abcd efgh ijkl mnop\n"))
    main(["--config", str(config), "set-key", "gmail", "--stdin"])
    out = capsys.readouterr().out
    assert "Saved" in out and "Signed in to Gmail as me@gmail.com" in out
    assert server.credentials == ("me@gmail.com", "abcdefghijklmnop")


def test_set_key_gmail_says_when_gmail_refuses(imap_cfg, capsys, monkeypatch):
    import io

    config, server = imap_cfg
    server.refuse_login = True
    monkeypatch.setattr("sys.stdin", io.StringIO("abcdefghijklmnop\n"))
    with pytest.raises(SystemExit) as info:
        main(["--config", str(config), "set-key", "gmail", "--stdin"])
    assert "refused" in str(info.value.code) and "abcdefghijklmnop" not in str(info.value.code)
    assert "Saved" not in capsys.readouterr().out


def test_set_key_anthropic_contacts_no_mailbox(imap_cfg, monkeypatch):
    import io

    config, server = imap_cfg
    monkeypatch.setattr("sys.stdin", io.StringIO("sk-ant-api03-" + "Zx9_-" * 18 + "wxyz\n"))
    main(["--config", str(config), "set-key", "anthropic", "--stdin"])
    assert server.commands == []


# --- review fixes: the address, messages instead of tracebacks, a refused password ----------------

@pytest.mark.parametrize("value", ['"my name@gmail.com"', '"me@gmail.com\\r\\nA1 DELETE x"', '"tôi@gmail.com"',
                                   '"me\\u200b@gmail.com"', '"me@"'])
def test_an_address_gmail_would_misread_is_refused(tmp_path, value):
    (tmp_path / "config.toml").write_text(f"[gmail]\naddress = {value}\n", encoding="utf-8")
    with pytest.raises(ConfigError, match="address"):
        load_config(tmp_path / "config.toml")


def test_an_ordinary_address_is_kept(tmp_path):
    (tmp_path / "config.toml").write_text('[gmail]\naddress = " Phuc.Nguyen+uni@Gmail.com "\n', encoding="utf-8")
    assert load_config(tmp_path / "config.toml").gmail_address == "phuc.nguyen+uni@gmail.com"


def gmail_trouble(kind):
    import imaplib
    import ssl

    return {"offline": OSError("no route to host"),
            "untrusted": ssl.SSLCertVerificationError(1, "certificate verify failed"),
            "odd": imaplib.IMAP4.error("b'* BAD what'")}[kind]


@pytest.mark.parametrize("kind, says", [("offline", "Can't reach Gmail"), ("untrusted", "certificate"),
                                        ("odd", "Can't reach Gmail")])
def test_auth_says_what_went_wrong_without_a_traceback(imap_cfg, kind, says):
    from assistant.vault import save

    config, server = imap_cfg
    save("gmail", "abcdefghijklmnop")
    server.greeting_error = gmail_trouble(kind)
    with pytest.raises(SystemExit) as info:
        main(["--config", str(config), "auth"])
    assert says in str(info.value.code)


def test_auth_says_when_gmail_is_limiting_the_account(imap_cfg):
    import imaplib

    from assistant.vault import save

    config, server = imap_cfg
    save("gmail", "abcdefghijklmnop")
    server.login_error = imaplib.IMAP4.error("b'[THROTTLED] slow down'")
    with pytest.raises(SystemExit) as info:
        main(["--config", str(config), "auth"])
    assert "limiting" in str(info.value.code)


def test_sync_says_when_gmail_cant_be_reached(imap_cfg):
    from assistant.vault import save

    config, server = imap_cfg
    save("gmail", "abcdefghijklmnop")
    server.greeting_error = gmail_trouble("offline")
    with pytest.raises(SystemExit) as info:
        main(["--config", str(config), "sync", "--days", "1"])
    assert "Can't reach Gmail" in str(info.value.code)


def test_a_refused_password_doesnt_replace_the_saved_one(imap_cfg, vault, monkeypatch):
    import io

    from assistant.vault import KEYRING_SERVICE, save

    config, server = imap_cfg
    save("gmail", "abcdefghijklmnop")
    server.refuse_login = True
    monkeypatch.setattr("sys.stdin", io.StringIO("zyxwvutsrqponmlk\n"))
    with pytest.raises(SystemExit) as info:
        main(["--config", str(config), "set-key", "gmail", "--stdin"])
    assert "wasn't saved" in str(info.value.code)
    assert vault[(KEYRING_SERVICE, "gmail-app-password")] == "abcdefghijklmnop"


def test_set_key_gmail_saves_an_untested_password_when_gmail_cant_be_reached(imap_cfg, vault, capsys, monkeypatch):
    import io

    from assistant.vault import KEYRING_SERVICE

    config, server = imap_cfg
    server.greeting_error = gmail_trouble("offline")
    monkeypatch.setattr("sys.stdin", io.StringIO("zyxwvutsrqponmlk\n"))
    main(["--config", str(config), "set-key", "gmail", "--stdin"])
    assert "not tested" in capsys.readouterr().out
    assert vault[(KEYRING_SERVICE, "gmail-app-password")] == "zyxwvutsrqponmlk"


def test_set_key_gmail_before_the_address_is_set_saves_and_says_what_to_set(tmp_path, vault, monkeypatch):
    import io

    from assistant.vault import KEYRING_SERVICE

    (tmp_path / "config.toml").write_text("", encoding="utf-8")
    monkeypatch.setattr("sys.stdin", io.StringIO("zyxwvutsrqponmlk\n"))
    with pytest.raises(SystemExit) as info:
        main(["--config", str(tmp_path / "config.toml"), "set-key", "gmail", "--stdin"])
    assert "[gmail] address" in str(info.value.code)
    assert vault[(KEYRING_SERVICE, "gmail-app-password")] == "zyxwvutsrqponmlk"


def test_a_keyring_error_removing_the_old_token_is_only_a_note(imap_cfg, capsys, monkeypatch):
    import keyring.errors

    from assistant import vault

    def fails():
        raise keyring.errors.PasswordDeleteError("locked")

    config, _ = imap_cfg
    vault.save("gmail", "abcdefghijklmnop")
    monkeypatch.setattr(vault, "remove_old_google_token", fails)
    main(["--config", str(config), "auth"])
    out = capsys.readouterr().out
    assert "Signed in to Gmail" in out and "Couldn't remove the old Google sign-in" in out



@pytest.mark.parametrize("flags, expected", [
    ([], {"dev": False}),
    (["--dev"], {"dev": True}),
])
def test_engine_options_reach_the_engine(tmp_path, monkeypatch, flags, expected):
    calls = []
    (tmp_path / "config.toml").write_text("", encoding="utf-8")
    monkeypatch.setattr("assistant.engine.runtime.run_engine", lambda cfg, **kwargs: calls.append(kwargs))
    main(["--config", str(tmp_path / "config.toml"), "engine", *flags])
    assert calls == [expected]


def test_spotify_login_without_a_client_id_says_where_to_set_it(tmp_path):
    (tmp_path / "config.toml").write_text("", encoding="utf-8")
    with pytest.raises(SystemExit) as stopped:
        main(["--config", str(tmp_path / "config.toml"), "spotify", "login"])
    assert "[spotify] client_id" in str(stopped.value)


def test_spotify_login_saves_the_refresh_token(tmp_path, vault, monkeypatch, capsys):
    from assistant import cli, spotify

    (tmp_path / "config.toml").write_text('[spotify]\nclient_id = "0123456789abcdef0123456789abcdef"\n',
                                          encoding="utf-8")
    monkeypatch.setattr(spotify, "login_link", lambda cid: ("https://accounts.spotify.com/authorize?x", "v", "S"))
    monkeypatch.setattr(spotify, "finish_login", lambda cid, pasted, v, s: "AQ" + "r" * 120)
    monkeypatch.setattr(cli, "_ask_hidden", lambda prompt: "http://127.0.0.1:8888/callback?code=c&state=S")
    main(["--config", str(tmp_path / "config.toml"), "spotify", "login"])
    assert vault[("pocket-assistant", "spotify-refresh-token")] == "AQ" + "r" * 120
    assert "https://accounts.spotify.com/authorize?x" in capsys.readouterr().out
