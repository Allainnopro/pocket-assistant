from api_helpers import PASSWORD, api, bearer  # noqa: F401

from assistant.engine import telegram_bot as bot
from assistant.vault import save

TOKEN = "123456789:" + "Ab_-9" * 7


def post(api, path):
    return api.client.post(path, headers=bearer(PASSWORD))


def test_pair_needs_a_saved_token(api, vault):
    assert post(api, "/api/telegram/pair").status_code == 409


def test_pair_returns_a_code_and_unpair_clears(api, vault):
    save("telegram", TOKEN)
    body = post(api, "/api/telegram/pair").json()
    assert len(body["code"]) == 6 and body["expires_at"]
    api.store.set_state(bot.CHAT_KEY, "1001")
    api.store.set_state(bot.BLOCKED_KEY, "1")
    assert post(api, "/api/telegram/unpair").json() == {"ok": True}
    assert api.store.get_state(bot.CHAT_KEY) is None and api.store.get_state(bot.BLOCKED_KEY) is None


def test_settings_show_token_paired_and_blocked(api, vault):
    assert api.get("/api/settings")["connections"]["telegram"] == {"paired": False, "blocked": False,
                                                                   "token_saved": False}
    save("telegram", TOKEN)
    api.store.set_state(bot.CHAT_KEY, "1001")
    api.store.set_state(bot.BLOCKED_KEY, "1")
    assert api.get("/api/settings")["connections"]["telegram"] == {"paired": True, "blocked": True,
                                                                   "token_saved": True}
