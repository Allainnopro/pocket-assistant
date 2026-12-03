"""Typed commands for the desktop agent: text in, one validated tool proposal out.

The model sees only the owner's text and the tool table (commands.py). The laptop runs the
tool and reports back with /outcome. A command that ends offline (cap, API trouble) stores
nothing: the bar falls back to its own patterns.
"""

from __future__ import annotations

import json
from typing import Annotated, Literal

from fastapi import APIRouter, HTTPException, Query, status
from pydantic import BaseModel, Field

from ..commands import MAX_TEXT_CHARS, PROJECT_NAME, command_request, parse_command
from ..errors import CapReached, SecretError
from ..llm import LlmError, call_logged
from ..vault import load
from ..spotify import SpotifyError
from ..youtube import YouTubeError, find_video, search_url, watch_url
from . import remote
from .api_deps import Authorized, Ctx, Db
from .api_spotify import REASONS, TROUBLE, note_error

router = APIRouter()


class CommandIn(BaseModel):
    text: Annotated[str, Field(min_length=1, max_length=MAX_TEXT_CHARS)]
    # this machine's Claude Code project names (the folders stay on the machine)
    projects: Annotated[list[Annotated[str, Field(pattern=PROJECT_NAME)]], Field(max_length=30)] = []


class Proposed(BaseModel):
    id: int
    tool: str | None
    args: dict | None = None
    tier: Literal["harmless", "change"] | None = None
    say: str


class Offline(BaseModel):
    offline: Literal["capped", "error"]
    say: str


class Outcome(BaseModel):
    status: Literal["ok", "refused", "failed", "cancelled"]
    detail: Annotated[str, Field(max_length=500)] = ""


class CommandRow(BaseModel):
    id: int
    created_at: str
    device_id: int | None
    text: str
    tool: str | None
    args: dict | None
    tier: str | None
    status: str
    detail: str | None
    source: str = "bar"  # bar or telegram


def _with_video_url(args: dict, say: str) -> tuple[dict, str]:
    """play on YouTube gets a direct watch link, or the search page and the reason why."""
    query = args["query"]
    try:
        video = find_video(query, load("youtube"))
        problem = None if video else "no match found"
    except SecretError:
        video, problem = None, "no YouTube key saved"
    except YouTubeError as err:
        video, problem = None, f"YouTube lookup failed ({err.reason})"
    if video:
        return {**args, "url": watch_url(video.video_id)}, say
    return {**args, "url": search_url(query)}, f"{problem}; opening the YouTube search page instead."


def _with_spotify_uri(args: dict, say: str, ctx, db) -> tuple[dict, str]:
    """play on Spotify gets the exact track or playlist, or keeps opening the search and says why."""
    if ctx.spotify is None:
        return args, "Spotify autoplay isn't set up; opening the Spotify search instead."
    try:
        found = ctx.spotify.find(args["query"])
    except SpotifyError as err:
        note_error(db, err)
        why = REASONS.get(err.kind, TROUBLE)[1]
        return args, f"{why} Opening the Spotify search instead."
    if found is None:
        return args, "Spotify: nothing found; opening the Spotify search instead."
    return {**args, "uri": found[0], "name": found[1]}, say


_EDGE = set(" \t\r\n\"'`.,;:!?")


def _typed_whole(path: str, text: str) -> bool:
    """The path appears in the text as a whole word, so a parent folder of what was typed never passes."""
    path, text = path.casefold(), text.casefold()
    at = text.find(path)
    while at != -1:
        end = at + len(path)
        if (at == 0 or text[at - 1] in _EDGE) and (end == len(text) or text[end] in _EDGE):
            return True
        at = text.find(path, at + 1)
    return False


def ask(ctx, db, text: str, projects: list[str] = (), allow_folder: bool = False) -> Offline | tuple[str | None, dict, str | None, str]:
    """The AI step shared by the bar and Telegram: (tool, args, tier, say), with the YouTube or Spotify
    lookup already done, or Offline. Only the laptop's bar may name a folder outside the projects."""
    if ctx.llm is None:
        return Offline(offline="error", say="AI is not available.")
    request = command_request(text, ctx.cfg.llm.extract_model, projects)
    try:
        result = call_logged(db, ctx.llm, request, parse_command, caps=ctx.cfg.llm.caps, now_utc=ctx.clock())
    except CapReached:
        return Offline(offline="capped", say="AI paused (spending cap).")
    except LlmError:
        return Offline(offline="error", say="The AI did not answer.")
    if result.outcome != "ok":
        return Offline(offline="error", say="The AI gave an unusable answer.")
    proposal = result.value
    args, say = proposal.args, proposal.say
    if proposal.tool == "claude_code" and "folder" in args:  # a path only when the owner typed it
        if not allow_folder:
            return None, {}, None, "Claude Code from here can use only a project, not a folder."
        if not _typed_whole(args["folder"], text):
            return None, {}, None, "Name the folder's full path in your command to use a folder outside your projects."
    elif proposal.tool == "claude_code":  # only a project the machine sent, never a guess
        known = {p.casefold(): p for p in projects}
        if args["project"].casefold() not in known:
            return None, {}, None, (f"Claude Code can use {', '.join(projects)}." if projects else
                                    "No Claude Code projects yet: set a projects folder on the Projects page.")
        args = {**args, "project": known[args["project"].casefold()]}
    if proposal.tool == "play" and args["platform"] == "youtube":
        args, say = _with_video_url(args, say)
    elif proposal.tool == "play" and args["platform"] == "spotify":
        args, say = _with_spotify_uri(args, say, ctx, db)
    return proposal.tool, args, proposal.tier, say


@router.post("/api/commands")
def propose(body: CommandIn, who: Authorized, ctx: Ctx, db: Db) -> Proposed | Offline:
    answer = ask(ctx, db, body.text, body.projects, allow_folder=True)
    if isinstance(answer, Offline):
        return answer
    tool, args, tier, say = answer
    cid = db.add_command(device_id=who.device_id, text=body.text, tool=tool, args=args,
                         tier=tier, status="proposed" if tool else "none")
    if tool is None:
        return Proposed(id=cid, tool=None, say=say)
    return Proposed(id=cid, tool=tool, args=args, tier=tier, say=say)


@router.post("/api/commands/{command_id}/outcome")
def record_outcome(command_id: int, body: Outcome, _: Authorized, db: Db) -> dict[str, bool]:
    if not db.set_command_outcome(command_id, body.status, body.detail):
        known = db.conn.execute("SELECT 1 FROM commands WHERE id = ?", (command_id,)).fetchone()
        if known is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "No such command.")
        raise HTTPException(status.HTTP_409_CONFLICT, "That command already has an outcome.")
    remote.relay_outcome(db, command_id, body.status, body.detail)
    return {"ok": True}


@router.get("/api/commands")
def history(_: Authorized, db: Db, limit: Annotated[int, Query(ge=1, le=200)] = 50) -> list[CommandRow]:
    return [CommandRow(**{**dict(r), "args": json.loads(r["args"]) if r["args"] else None})
            for r in db.recent_commands(limit)]
