import json
from dataclasses import replace

import pytest
from api_helpers import PASSWORD, api, bearer  # noqa: F401
from fake_llm import FakeLLM, fixture

from assistant.engine import api_commands
from assistant.errors import SecretError
from assistant.llm import LlmUnreachable
from assistant.youtube import Video, YouTubeError, search_url, watch_url


def message(**reply) -> dict:
    out = fixture("synthetic_ok.json")
    out["content"] = [{"type": "text", "text": json.dumps({"tool": None, "args": {}, "say": "ok", **reply})}]
    return out


def use_llm(api, *replies) -> FakeLLM:
    fake = FakeLLM(*replies)
    api.app.state.ctx = replace(api.ctx, llm=fake)
    return fake


def post(api, text="open notepad", secret=PASSWORD):
    return api.client.post("/api/commands", json={"text": text}, headers=bearer(secret))


NOTEPAD = message(tool="open_app", args={"name": "notepad"}, say="Opening Notepad.")


def test_proposal_is_stored_as_proposed(api):
    use_llm(api, NOTEPAD)
    r = post(api)
    assert r.status_code == 200
    body = r.json()
    assert (body["tool"], body["args"], body["tier"], body["say"]) == (
        "open_app", {"name": "notepad"}, "harmless", "Opening Notepad.")
    row = api.store.recent_commands(10)[0]
    assert (row["id"], row["text"], row["tool"], row["tier"], row["status"]) == (
        body["id"], "open notepad", "open_app", "harmless", "proposed")
    assert json.loads(row["args"]) == {"name": "notepad"}


def test_refusal_is_status_none(api):
    use_llm(api, message(say="I can't do that."))
    body = post(api, "make me a sandwich").json()
    assert body["tool"] is None and body["say"] == "I can't do that."
    assert api.store.recent_commands(10)[0]["status"] == "none"


def test_invalid_reply_is_offline_error_and_logged_invalid(api):
    use_llm(api, message(tool="format_disk", args={}))
    assert post(api).json()["offline"] == "error"
    assert api.store.conn.execute("SELECT outcome FROM llm_calls WHERE purpose='command'").fetchone()[0] == "invalid"
    assert api.store.recent_commands(10) == []


def test_cap_reached_is_offline_capped_without_a_call(api):
    from assistant.costs import Caps
    api.store.reserve_llm_call(now_utc=api.clock(), purpose="extract", model="claude-haiku-5-5",
                               estimate_usd=api.cfg.llm.caps.daily_usd - 0.001, caps=Caps(100, 100))
    fake = use_llm(api, NOTEPAD)
    assert post(api).json()["offline"] == "capped"
    assert fake.requests == []


def test_llm_unreachable_is_offline_error(api):
    use_llm(api, LlmUnreachable("down", kind="APIConnectionError"))
    assert post(api).json()["offline"] == "error"


def test_no_llm_is_offline_error(api):
    assert post(api).json()["offline"] == "error"


def test_the_model_sees_only_the_text(api):
    fake = use_llm(api, NOTEPAD)
    post(api, "open notepad")
    assert fake.requests[0].purpose == "command"
    assert fake.requests[0].messages == [{"role": "user", "content": "open notepad"}]


YT = message(tool="play", args={"query": "Để Ai Cần"}, say="Playing it.")


def youtube(monkeypatch, result, key="AIza" + "x" * 35):
    def load(kind):
        if key is None:
            raise SecretError("none")
        return key
    monkeypatch.setattr(api_commands, "load", load)

    def find(query, k):
        if isinstance(result, Exception):
            raise result
        return result
    monkeypatch.setattr(api_commands, "find_video", find)


def test_youtube_found_adds_watch_url(api, monkeypatch):
    youtube(monkeypatch, Video("abcdefghijk", "t"))
    use_llm(api, YT)
    body = post(api).json()
    assert body["args"] == {"query": "Để Ai Cần", "platform": "youtube", "url": watch_url("abcdefghijk")}
    assert json.loads(api.store.recent_commands(1)[0]["args"])["url"] == watch_url("abcdefghijk")


@pytest.mark.parametrize("result,key,reason", [
    (YouTubeError("quota or key refused"), "AIza" + "x" * 35, "quota or key refused"),
    (None, "AIza" + "x" * 35, "no match"),
    (None, None, "key"),
])
def test_youtube_problem_falls_back_to_search_url(api, monkeypatch, result, key, reason):
    youtube(monkeypatch, result, key)
    use_llm(api, YT)
    body = post(api).json()
    assert body["args"]["url"] == search_url("Để Ai Cần")
    assert reason in body["say"]


def test_spotify_and_search_skip_the_youtube_lookup(api, monkeypatch):
    youtube(monkeypatch, AssertionError("no lookup expected"))
    use_llm(api, message(tool="play", args={"query": "Skyfall", "platform": "spotify"}, say="ok"),
            message(tool="search", args={"query": "x", "platform": "youtube"}, say="ok"))
    assert post(api).json()["args"] == {"query": "Skyfall", "platform": "spotify"}
    assert post(api).json()["args"] == {"query": "x", "platform": "youtube"}


def test_play_on_maps_is_refused_not_offline(api):
    use_llm(api, message(tool="play", args={"query": "hits", "platform": "maps"}, say="Playing."))
    body = post(api, "play hits on maps").json()
    assert body["tool"] is None and "youtube, spotify" in body["say"]
    assert api.store.recent_commands(1)[0]["status"] == "none"


class FakeSpotify:
    def __init__(self, found=None, error=None):
        self.found, self.error, self.queries = found, error, []

    def find(self, query):
        self.queries.append(query)
        if self.error:
            raise self.error
        return self.found


SPOTIFY_PLAY = message(tool="play", args={"query": "Skyfall Adele", "platform": "spotify"}, say="Playing.")
TRACK = "spotify:track:" + "A" * 22


def use_spotify(api, fake):
    api.app.state.ctx = replace(api.app.state.ctx, spotify=fake)


def test_spotify_play_gets_the_found_uri_and_name(api):
    use_llm(api, SPOTIFY_PLAY)
    use_spotify(api, FakeSpotify((TRACK, "Skyfall by Adele")))
    body = post(api).json()
    assert body["args"] == {"query": "Skyfall Adele", "platform": "spotify", "uri": TRACK, "name": "Skyfall by Adele"}


@pytest.mark.parametrize("fake,reason", [
    (None, "isn't set up"),
    (FakeSpotify(None), "nothing found"),
    (FakeSpotify(error=__import__("assistant.spotify", fromlist=["SpotifyError"]).SpotifyError("expired")),
     "sign in to Spotify again"),
])
def test_spotify_problems_fall_back_to_the_search(api, fake, reason):
    use_llm(api, SPOTIFY_PLAY)
    use_spotify(api, fake)
    body = post(api).json()
    assert "uri" not in body["args"] and reason in body["say"]


def test_outcome_updates_status(api):
    use_llm(api, NOTEPAD)
    cid = post(api).json()["id"]
    r = api.client.post(f"/api/commands/{cid}/outcome", json={"status": "ok", "detail": "opened"},
                        headers=bearer(PASSWORD))
    assert r.status_code == 200
    row = api.store.recent_commands(1)[0]
    assert (row["status"], row["detail"]) == ("ok", "opened")


def test_outcome_twice_does_not_overwrite(api):
    use_llm(api, NOTEPAD)
    cid = post(api).json()["id"]
    url, h = f"/api/commands/{cid}/outcome", bearer(PASSWORD)
    assert api.client.post(url, json={"status": "ok", "detail": "first"}, headers=h).status_code == 200
    assert api.client.post(url, json={"status": "failed", "detail": "second"}, headers=h).status_code == 409
    assert api.store.recent_commands(1)[0]["detail"] == "first"


def test_outcome_rejects_other_statuses_and_unknown_ids(api):
    use_llm(api, NOTEPAD)
    cid = post(api).json()["id"]
    h = bearer(PASSWORD)
    assert api.client.post(f"/api/commands/{cid}/outcome", json={"status": "proposed", "detail": ""}, headers=h).status_code == 422
    assert api.client.post("/api/commands/999/outcome", json={"status": "ok", "detail": ""}, headers=h).status_code == 404


def test_auth_is_required(api):
    assert api.client.post("/api/commands", json={"text": "x"}).status_code == 401
    assert api.client.post("/api/commands/1/outcome", json={"status": "ok", "detail": ""}).status_code == 401
    assert api.client.get("/api/commands").status_code == 401


def test_a_paired_device_may_command_and_is_recorded(api):
    device_id, key = api.pair()
    use_llm(api, NOTEPAD)
    assert post(api, secret=key).status_code == 200
    assert api.store.recent_commands(1)[0]["device_id"] == device_id


def test_text_length_limits(api):
    use_llm(api, NOTEPAD)
    assert post(api, "x" * 501).status_code == 422
    assert post(api, "").status_code == 422


def test_history_is_newest_first(api):
    use_llm(api, NOTEPAD, NOTEPAD, NOTEPAD)
    for text in ("one", "two", "three"):
        post(api, text)
    assert [c["text"] for c in api.get("/api/commands")] == ["three", "two", "one"]
    assert [c["text"] for c in api.get("/api/commands", limit=2)] == ["three", "two"]



CLAUDE = message(tool="claude_code", args={"project": "Pocket-Assistant", "prompt": "Add a dark mode toggle."},
                 say="Starting Claude Code.")


def test_projects_reach_the_ai_and_a_known_one_is_proposed(api):
    fake = use_llm(api, CLAUDE)
    r = api.client.post("/api/commands", json={"text": "claude: dark mode", "projects": ["pocket-assistant"]},
                        headers=bearer(PASSWORD))
    body = r.json()
    assert "pocket-assistant" in fake.requests[0].system
    assert (body["tool"], body["tier"], body["args"]["project"]) == ("claude_code", "change", "pocket-assistant")


def test_a_project_not_in_the_list_is_refused(api):  # Review Focus 2
    use_llm(api, CLAUDE)
    body = api.client.post("/api/commands", json={"text": "claude: dark mode", "projects": ["thesis"]},
                           headers=bearer(PASSWORD)).json()
    assert body["tool"] is None and "thesis" in body["say"]
    use_llm(api, CLAUDE)
    body = post(api, "claude: dark mode").json()
    assert body["tool"] is None and "Projects page" in body["say"]



def claude_folder(folder):
    return message(tool="claude_code", args={"folder": folder, "prompt": "Fix the build."}, say="Starting.")


def test_a_folder_the_owner_typed_is_proposed(api):  # sidebar Review Focus 2
    use_llm(api, claude_folder(r"C:\Users\me\Tài liệu\old repo"))
    body = post(api, r"claude: fix the build in c:\users\me\tài liệu\old repo").json()
    assert body["tool"] == "claude_code" and body["args"]["folder"] == r"C:\Users\me\Tài liệu\old repo"


def test_a_folder_the_owner_didnt_type_is_refused(api):  # sidebar Review Focus 3
    use_llm(api, claude_folder(r"C:\Windows\System32"))
    body = post(api, "claude: fix the build").json()
    assert body["tool"] is None and "folder" in body["say"]



def test_a_parent_of_the_typed_folder_is_refused(api):  # final review: substring let C:\Users\me through
    for proposed in (r"C:\Users\me", "C:\\", r"C:\Users\me\proj"):
        use_llm(api, claude_folder(proposed))
        body = post(api, r"claude: fix it in C:\Users\me\project").json()
        assert body["tool"] is None, proposed


def test_the_typed_folder_may_be_followed_by_punctuation_or_quotes(api):
    use_llm(api, claude_folder(r"C:\Users\me\project"))
    assert post(api, r'claude: fix it in "C:\Users\me\project".').json()["tool"] == "claude_code"
