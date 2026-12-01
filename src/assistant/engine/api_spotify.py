"""Starting a Spotify track or playlist on the owner's computer: the bar calls this right after the
laptop opened the Spotify app, with the computer's name."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel, Field

from ..errors import SecretError
from ..spotify import SIGN_IN_LASTS, URI, SpotifyError
from ..store import Store
from ..vault import load
from .api_deps import Authorized, Ctx, Db

router = APIRouter()
SIGNED_IN_KEY, EXPIRED_KEY = "spotify_signed_in_at", "spotify_expired"

REASONS = {
    "not_signed_in": (status.HTTP_409_CONFLICT, "Spotify isn't set up: run `assistant spotify login` on the engine."),
    "expired": (status.HTTP_409_CONFLICT, "Spotify sign-in expired: sign in to Spotify again."),
    "no_device": (status.HTTP_404_NOT_FOUND, "Spotify didn't show up on this computer in time. Try again."),
    "rate_limited": (status.HTTP_502_BAD_GATEWAY, "Spotify is busy. Try again in a minute."),
    "refused": (status.HTTP_502_BAD_GATEWAY, "Spotify refused (is Premium active?)."),
}
TROUBLE = (status.HTTP_502_BAD_GATEWAY, "Spotify didn't answer. Try again.")


def spotify_state(store: Store, now: datetime) -> tuple[bool, str | None, bool]:
    """(signed in, sign in again by YYYY-MM-DD, expired)."""
    try:
        load("spotify")
    except SecretError:
        return False, None, False
    since = store.get_state(SIGNED_IN_KEY)
    renew = datetime.fromisoformat(since) + SIGN_IN_LASTS if since else None
    expired = store.get_state(EXPIRED_KEY) is not None or (renew is not None and now >= renew)
    return True, renew.date().isoformat() if renew else None, expired


def note_error(store: Store, err: SpotifyError) -> None:
    if err.kind == "expired":
        store.set_state(EXPIRED_KEY, "1")


class PlayIn(BaseModel):
    uri: Annotated[str, Field(pattern=URI.pattern)]
    device: Annotated[str, Field(min_length=1, max_length=100)]


class Played(BaseModel):
    played_on: str


@router.post("/api/spotify/play")
def play(body: PlayIn, _: Authorized, ctx: Ctx, db: Db) -> Played:
    if ctx.spotify is None:
        raise HTTPException(*REASONS["not_signed_in"])
    try:
        return Played(played_on=ctx.spotify.play(body.uri, body.device))
    except SpotifyError as err:
        note_error(db, err)
        raise HTTPException(*REASONS.get(err.kind, TROUBLE)) from None
