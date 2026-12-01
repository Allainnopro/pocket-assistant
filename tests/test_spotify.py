"""The Spotify client: sign-in, token refresh, finding and playing. No network: a fake opener."""

import base64
import hashlib
import io
import json
import urllib.error
from datetime import datetime, timedelta, timezone
from urllib.parse import parse_qs, urlsplit

import pytest

from assistant import spotify
from assistant.spotify import Spotify, SpotifyError, finish_login, login_link, valid_uri

CLIENT = "0123456789abcdef0123456789abcdef"
REFRESH = "AQ" + "r" * 120
TRACK = "spotify:track:" + "A" * 22
PLAYLIST = "spotify:playlist:" + "B" * 22


class FakeHttp:
    """Answers by (method, path); each answer is a dict, a list of dicts (one per call), or an exception."""

    def __init__(self, answers):
        self.answers, self.requests = answers, []

    def __call__(self, request, timeout):
        self.timeouts = getattr(self, "timeouts", []) + [timeout]
        parts = urlsplit(request.full_url)
        self.requests.append((request.get_method(), request.full_url, request.data, dict(request.header_items())))
        answer = self.answers[(request.get_method(), parts.path)]
        if isinstance(answer, list):
            answer = answer.pop(0) if len(answer) > 1 else answer[0]
        if isinstance(answer, Exception):
            raise answer
        return io.BytesIO(b"" if answer is None else json.dumps(answer).encode())

    def calls(self, method, path):
        return [r for r in self.requests if r[0] == method and urlsplit(r[1]).path == path]


def http_error(code, body=None):
    return urllib.error.HTTPError("https://api.spotify.com/v1/x", code, "err", {},
                                  io.BytesIO(json.dumps(body or {}).encode()))


TOKEN_OK = {"access_token": "access-1", "expires_in": 3600}


def client(http, saved=None, refresh=REFRESH, clock=None):
    saved = [] if saved is None else saved
    now = clock or (lambda: datetime(2026, 12, 1, tzinfo=timezone.utc))
    return Spotify(CLIENT, lambda: refresh, saved.append, opener=http, clock=now, sleep=lambda s: None)


def test_valid_uri_shapes():
    assert valid_uri(TRACK) and valid_uri(PLAYLIST)
    for bad in ["spotify:artist:" + "A" * 22, "spotify:track:" + "A" * 21, "https://open.spotify.com/track/x",
                TRACK + "x", "spotify:track:" + "A" * 21 + "!"]:
        assert not valid_uri(bad), bad


def test_login_link_uses_pkce_s256_and_the_loopback_redirect():
    url, verifier, state = login_link(CLIENT)
    q = parse_qs(urlsplit(url).query)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    assert url.startswith("https://accounts.spotify.com/authorize?")
    assert q["code_challenge"] == [challenge] and q["code_challenge_method"] == ["S256"]
    assert q["redirect_uri"] == ["http://127.0.0.1:8888/callback"] and q["state"] == [state]
    assert q["client_id"] == [CLIENT] and q["response_type"] == ["code"]
    assert set(q["scope"][0].split()) == {"user-modify-playback-state", "user-read-playback-state",
                                          "playlist-read-private", "user-read-private"}
    assert 43 <= len(verifier) <= 128 and len(state) >= 16


@pytest.mark.parametrize("pasted", [
    "http://127.0.0.1:8888/callback?code=abc&state=WRONG",
    "http://127.0.0.1:8888/callback?error=access_denied&state=S",
    "http://127.0.0.1:8888/callback?state=S",
    "not a url",
])
def test_finish_login_refuses_bad_replies(pasted):  # Review Focus 1
    http = FakeHttp({})
    with pytest.raises(SpotifyError) as err:
        finish_login(CLIENT, pasted, "v" * 64, "S", opener=http)
    assert err.value.kind == "refused" and http.requests == []


def test_finish_login_trades_the_code_with_the_verifier():
    http = FakeHttp({("POST", "/api/token"): {"access_token": "a", "refresh_token": REFRESH, "expires_in": 3600}})
    assert finish_login(CLIENT, "http://127.0.0.1:8888/callback?code=abc&state=S", "v" * 64, "S", opener=http) == REFRESH
    body = parse_qs(http.requests[0][2].decode())
    assert body == {"grant_type": ["authorization_code"], "code": ["abc"], "client_id": [CLIENT],
                    "redirect_uri": ["http://127.0.0.1:8888/callback"], "code_verifier": ["v" * 64]}


def test_the_access_token_is_reused_then_refreshed_and_a_new_refresh_token_saved():
    now = [datetime(2026, 12, 1, tzinfo=timezone.utc)]
    http = FakeHttp({("POST", "/api/token"): [TOKEN_OK, {**TOKEN_OK, "access_token": "access-2",
                                                          "refresh_token": "AQ" + "n" * 120}],
                     ("GET", "/v1/search"): {"tracks": {"items": []}}})
    saved = []
    s = client(http, saved, clock=lambda: now[0])
    s.find("a")
    s.find("b")
    assert len(http.calls("POST", "/api/token")) == 1
    now[0] += timedelta(hours=1)
    s.find("c")
    assert len(http.calls("POST", "/api/token")) == 2 and saved == ["AQ" + "n" * 120]
    assert http.calls("GET", "/v1/search")[-1][3]["Authorization"] == "Bearer access-2"


def test_a_revoked_or_old_sign_in_is_expired():  # Review Focus 4
    http = FakeHttp({("POST", "/api/token"): http_error(400, {"error": "invalid_grant"})})
    with pytest.raises(SpotifyError) as err:
        client(http).find("x")
    assert err.value.kind == "expired"


def test_no_saved_sign_in():
    from assistant.errors import SecretError

    def missing():
        raise SecretError("none")

    s = Spotify(CLIENT, missing, lambda t: None, opener=FakeHttp({}))
    with pytest.raises(SpotifyError) as err:
        s.find("x")
    assert err.value.kind == "not_signed_in"


def test_find_a_track_with_its_name_and_artist():
    http = FakeHttp({("POST", "/api/token"): TOKEN_OK, ("GET", "/v1/search"): {"tracks": {"items": [
        {"uri": TRACK, "name": "Skyfall", "artists": [{"name": "Adele"}]}]}}})
    assert client(http).find("Skyfall Adele") == (TRACK, "Skyfall by Adele")
    q = parse_qs(urlsplit(http.calls("GET", "/v1/search")[0][1]).query)
    assert q["type"] == ["track"] and q["limit"] == ["10"] and q["q"] == ["Skyfall Adele"]


def test_a_query_is_encoded_once():  # Review Focus 5
    http = FakeHttp({("POST", "/api/token"): TOKEN_OK, ("GET", "/v1/search"): {"tracks": {"items": []}}})
    client(http).find('Để "Ai" & Cần')
    url = http.calls("GET", "/v1/search")[0][1]
    assert parse_qs(urlsplit(url).query)["q"] == ['Để "Ai" & Cần'] and "%25" not in url


def test_my_playlist_matches_the_owners_playlists_first():
    http = FakeHttp({("POST", "/api/token"): TOKEN_OK,
                     ("GET", "/v1/me/playlists"): {"items": [{"uri": "spotify:playlist:" + "C" * 22, "name": "Gym"},
                                                             {"uri": PLAYLIST, "name": "Chill Vibes"}], "next": None}})
    assert client(http).find("my chill PLAYLIST") == (PLAYLIST, "Chill Vibes")
    assert http.calls("GET", "/v1/search") == []


def test_a_playlist_not_in_the_owners_list_is_searched():
    http = FakeHttp({("POST", "/api/token"): TOKEN_OK, ("GET", "/v1/me/playlists"): {"items": [], "next": None},
                     ("GET", "/v1/search"): {"playlists": {"items": [None, {"uri": PLAYLIST, "name": "Lofi Beats"}]}}})
    assert client(http).find("lofi playlist") == (PLAYLIST, "Lofi Beats")
    q = parse_qs(urlsplit(http.calls("GET", "/v1/search")[0][1]).query)
    assert q["type"] == ["playlist"] and q["q"] == ["lofi"]


def test_nothing_found():
    http = FakeHttp({("POST", "/api/token"): TOKEN_OK, ("GET", "/v1/search"): {"tracks": {"items": []}}})
    assert client(http).find("zzzz") is None


def devices(*named):
    return {"devices": [{"id": f"id-{n}", "name": n, "type": t, "is_active": False} for n, t in named]}


def test_play_waits_for_this_computer_then_plays_the_track():  # Review Focus 3
    http = FakeHttp({("POST", "/api/token"): TOKEN_OK,
                     ("GET", "/v1/me/player/devices"): [devices(), devices(("Phone", "Smartphone")),
                                                         devices(("Phone", "Smartphone"), ("LAPTOP-X", "Computer"))],
                     ("PUT", "/v1/me/player/play"): None})
    assert client(http).play(TRACK, "laptop-x") == "LAPTOP-X"
    put = http.calls("PUT", "/v1/me/player/play")[0]
    assert parse_qs(urlsplit(put[1]).query)["device_id"] == ["id-LAPTOP-X"]
    assert json.loads(put[2]) == {"uris": [TRACK]}


def test_two_computers_play_on_the_named_one():  # Review Focus 2
    http = FakeHttp({("POST", "/api/token"): TOKEN_OK,
                     ("GET", "/v1/me/player/devices"): devices(("DESKTOP-PC", "Computer"), ("LAPTOP-X", "Computer")),
                     ("PUT", "/v1/me/player/play"): None})
    assert client(http).play(PLAYLIST, "LAPTOP-X") == "LAPTOP-X"
    put = http.calls("PUT", "/v1/me/player/play")[0]
    assert parse_qs(urlsplit(put[1]).query)["device_id"] == ["id-LAPTOP-X"]
    assert json.loads(put[2]) == {"context_uri": PLAYLIST}


def test_the_only_computer_is_used_when_the_name_differs():
    http = FakeHttp({("POST", "/api/token"): TOKEN_OK,
                     ("GET", "/v1/me/player/devices"): devices(("Allain's Laptop", "Computer")),
                     ("PUT", "/v1/me/player/play"): None})
    assert client(http).play(TRACK, "LAPTOP-X") == "Allain's Laptop"


def test_no_device_after_ten_polls():
    http = FakeHttp({("POST", "/api/token"): TOKEN_OK, ("GET", "/v1/me/player/devices"): devices()})
    with pytest.raises(SpotifyError) as err:
        client(http).play(TRACK, "LAPTOP-X")
    assert err.value.kind == "no_device" and len(http.calls("GET", "/v1/me/player/devices")) == spotify.DEVICE_POLLS


def test_play_refuses_a_bad_uri_before_any_call():
    http = FakeHttp({})
    with pytest.raises(SpotifyError):
        client(http).play("spotify:artist:" + "A" * 22, "x")
    assert http.requests == []


@pytest.mark.parametrize("code,kind", [(403, "refused"), (429, "rate_limited"), (500, "network")])
def test_errors_never_carry_tokens(code, kind):
    http = FakeHttp({("POST", "/api/token"): TOKEN_OK,
                     ("GET", "/v1/search"): http_error(code, {"error": {"message": f"bad token {REFRESH}"}})})
    with pytest.raises(SpotifyError) as err:
        client(http).find("x")
    assert err.value.kind == kind and REFRESH not in str(err.value) and "access-1" not in str(err.value)
    assert err.value.__suppress_context__


def test_the_other_computer_is_not_chosen_while_this_one_starts():  # final review 1
    http = FakeHttp({("POST", "/api/token"): TOKEN_OK,
                     ("GET", "/v1/me/player/devices"): [devices(("DESKTOP-PC", "Computer")),
                                                         devices(("DESKTOP-PC", "Computer"), ("LAPTOP-X", "Computer"))],
                     ("PUT", "/v1/me/player/play"): None})
    assert client(http).play(TRACK, "LAPTOP-X") == "LAPTOP-X"


def test_the_wait_has_one_deadline_and_requests_never_outlast_it():  # final review 2
    now = [0.0]

    def sleep(seconds):
        now[0] += seconds + 2  # a slow Spotify: every poll costs 3 s in all

    http = FakeHttp({("POST", "/api/token"): TOKEN_OK, ("GET", "/v1/me/player/devices"): devices()})
    s = Spotify(CLIENT, lambda: REFRESH, lambda t: None, opener=http, sleep=sleep, monotonic=lambda: now[0],
                clock=lambda: datetime(2026, 12, 1, tzinfo=timezone.utc))
    with pytest.raises(SpotifyError) as err:
        s.play(TRACK, "LAPTOP-X")
    assert err.value.kind == "no_device"
    assert now[0] <= spotify.PLAY_DEADLINE_S + 3 and len(http.calls("GET", "/v1/me/player/devices")) < spotify.DEVICE_POLLS
    assert all(t <= spotify.PLAY_DEADLINE_S for t in http.timeouts)


def track(name, artist, album_type="single", album="A"):
    return {"uri": "spotify:track:" + (name + artist + album).encode().hex()[:22].ljust(22, "0"), "name": name,
            "artists": [{"name": artist}], "album": {"album_type": album_type, "name": album}}


SKYFALL_RESULTS = [  # shaped like Spotify's real answer for "Skyfall by Adele"
    track("Skyfall (made popular by Adele) [vocal version]", "Party Tyme", "compilation", "Pop Female Hits 8"),
    track("Skyfall - Slowed + Reverb", "skyemane"),
    track("Skyfall (Originally Perfomed By Adele) - Melody Karaoke Version", "ZZang KARAOKE", "album"),
    track("Skyfall", "Adele", "single", "Skyfall"),
    track("Skyfall - Orchestra Nightcore", "Nøvacore"),
]


def searching(results_by_query):
    def answer(query):
        return {"tracks": {"items": results_by_query.get(query, [])}}
    return answer


def find_with(results_by_query, query):
    http = FakeHttp({("POST", "/api/token"): TOKEN_OK, ("GET", "/v1/search"): {}})
    asked = []

    def opener(request, timeout):
        q = parse_qs(urlsplit(request.full_url).query)
        if urlsplit(request.full_url).path == "/v1/search":
            asked.append((q["q"][0], q["limit"][0]))
            return io.BytesIO(json.dumps(searching(results_by_query)(q["q"][0])).encode())
        return http(request, timeout)

    found = Spotify(CLIENT, lambda: REFRESH, lambda t: None, opener=opener, sleep=lambda s: None).find(query)
    return found, asked


def test_by_artist_searches_with_filters_and_picks_the_original():
    found, asked = find_with({"track:Skyfall artist:Adele": SKYFALL_RESULTS}, "Skyfall by Adele")
    assert found[1] == "Skyfall by Adele" and asked == [("track:Skyfall artist:Adele", "10")]


def test_without_an_artist_versions_are_skipped_and_the_exact_title_wins():
    results = [track("AOT X Skyfall", "Farizki"), track("Skyfall - Sped Up", "skyemane"),
               track("Skyfall", "Adele"), track("Skyfall", "TommyMuzzic")]
    assert find_with({"Skyfall": results}, "Skyfall")[0][1] == "Skyfall by Adele"


def test_the_album_release_beats_a_compilation():
    results = [track("Attention", "Charlie Puth", "compilation", "Workout Songs"),
               track("Attention", "Charlie Puth", "album", "Voicenotes")]
    found, _ = find_with({"track:attention artist:charlie puth": results}, "attention by charlie puth")
    assert found[0] == results[1]["uri"]


def test_a_version_the_owner_asks_for_is_allowed():
    results = [track("Skyfall", "Adele"), track("Skyfall - Orchestra Nightcore", "Nøvacore")]
    found, _ = find_with({"Skyfall nightcore": results}, "Skyfall nightcore")
    assert found[1] == "Skyfall - Orchestra Nightcore by Nøvacore"


def test_a_title_with_by_in_it_falls_back_to_a_plain_search():
    stand = [track("Stand by Me", "Ben E. King", "album")]
    found, asked = find_with({"Stand by Me": stand}, "Stand by Me")
    assert found[1] == "Stand by Me by Ben E. King"
    assert asked == [("track:Stand artist:Me", "10"), ("Stand by Me", "10")]


def test_only_versions_found_still_plays_the_best_of_them():
    results = [track("Skyfall - Slowed + Reverb", "skyemane")]
    assert find_with({"Skyfall": results}, "Skyfall")[0][1] == "Skyfall - Slowed + Reverb by skyemane"


def test_an_artist_named_without_by_still_wins():  # history 2026-12-01: "Skyfall Adele" played elivator
    results = [track("Skyfall Adele", "elivator"), track("Skyfall", "Adele"), track("Skyfall", "TommyMuzzic")]
    assert find_with({"Skyfall Adele": results}, "Skyfall Adele")[0][1] == "Skyfall by Adele"


def test_an_asked_version_of_another_song_never_wins():  # history: "Starship nightcore" played Stereo Love
    results = [track("Stereo Love (Nightcore)", "Syrex"), track("Starship", "Nicki Minaj", "album"),
               track("Starship - Nightcore", "Nightcore Hits")]
    found, _ = find_with({"Starship nightcore version": results}, "Starship nightcore version")
    assert found[1] == "Starship - Nightcore by Nightcore Hits"
    found, _ = find_with({"Starship nightcore version": results[:2]}, "Starship nightcore version")
    assert found[1] == "Starship by Nicki Minaj"  # no nightcore of it: the song itself beats another song


def test_no_asked_version_found_plays_the_original_not_another_version():  # real result for Starship
    found, asked = find_with({"Starship nightcore version": [track("Starship - Slowed", "daxxel.bat")],
                              "Starship": [track("Starship", "Nicki Minaj", "album")]},
                             "Starship nightcore version")
    assert found[1] == "Starship by Nicki Minaj"
    assert asked == [("Starship nightcore version", "10"), ("Starship", "10")]


def test_a_plural_or_singular_title_still_counts():  # real result: "Starship nightcore" → "Starships (Nightcore)"
    results = [track("Starships (Nightcore)", "Syrex"), track("Starship - Slowed", "daxxel.bat")]
    assert find_with({"Starship nightcore version": results}, "Starship nightcore version")[0][1] == \
        "Starships (Nightcore) by Syrex"
