from dataclasses import replace

import pytest
from api_helpers import PASSWORD, api, bearer  # noqa: F401

from assistant.spotify import SpotifyError
from assistant.vault import save

TRACK = "spotify:track:" + "A" * 22


class FakeSpotify:
    def __init__(self, error=None):
        self.error, self.played = error, []

    def play(self, uri, device):
        if self.error:
            raise SpotifyError(self.error)
        self.played.append((uri, device))
        return "LAPTOP-X"


def play(api, fake, uri=TRACK, device="LAPTOP-X"):
    api.app.state.ctx = replace(api.app.state.ctx, spotify=fake)
    return api.client.post("/api/spotify/play", json={"uri": uri, "device": device}, headers=bearer(PASSWORD))


def test_play_starts_it_on_the_device(api):
    fake = FakeSpotify()
    r = play(api, fake)
    assert r.status_code == 200 and r.json() == {"played_on": "LAPTOP-X"}
    assert fake.played == [(TRACK, "LAPTOP-X")]


def test_play_refuses_a_bad_uri(api):
    assert play(api, FakeSpotify(), uri="spotify:artist:" + "A" * 22).status_code == 422


@pytest.mark.parametrize("fake,status", [
    (None, 409), (FakeSpotify("not_signed_in"), 409), (FakeSpotify("expired"), 409),
    (FakeSpotify("no_device"), 404), (FakeSpotify("refused"), 502), (FakeSpotify("network"), 502),
])
def test_play_problems_have_a_status_and_a_reason(api, fake, status):
    r = play(api, fake)
    assert r.status_code == status and r.json()["detail"]


def test_an_expired_sign_in_is_remembered(api):
    play(api, FakeSpotify("expired"))
    assert api.store.get_state("spotify_expired") == "1"


def test_settings_show_spotify(api, vault):
    assert api.get("/api/settings")["connections"]["spotify"] == {"signed_in": False, "renew_by": None,
                                                                  "expired": False}
    save("spotify", "AQ" + "r" * 120)
    api.store.set_state("spotify_signed_in_at", "2026-10-01T00:00:00+00:00")
    assert api.get("/api/settings")["connections"]["spotify"] == {"signed_in": True, "renew_by": "2027-04-01",
                                                                  "expired": False}
    api.store.set_state("spotify_expired", "1")
    assert api.get("/api/settings")["connections"]["spotify"]["expired"] is True


def test_six_months_after_sign_in_is_expired(api, vault):
    save("spotify", "AQ" + "r" * 120)
    api.store.set_state("spotify_signed_in_at", "2026-04-01T00:00:00+00:00")  # api clock: 2026-11-03
    assert api.get("/api/settings")["connections"]["spotify"]["expired"] is True
