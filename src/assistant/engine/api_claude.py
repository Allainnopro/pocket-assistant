"""Claude Code reports: the laptop's Stop hook posts Claude's last message, and the owner gets it where they are
(the bar at the PC, otherwise Telegram)."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel, Field

from ..commands import PROJECT_NAME
from ..notify import esc
from .api_deps import Authorized, Ctx, Db
from .presence import deliver
from .telegram_alerts import telegram_sender

router = APIRouter()
TELEGRAM_CHARS = 1500


class ClaudeReport(BaseModel):
    project: Annotated[str, Field(pattern=PROJECT_NAME)]
    message: Annotated[str, Field(max_length=8000)]


@router.post("/api/claude/report")
def report(body: ClaudeReport, who: Authorized, ctx: Ctx, db: Db) -> dict[str, bool]:
    if who.device_id is None:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Only a paired machine reports Claude Code sessions.")
    first = next((line.strip() for line in body.message.splitlines() if line.strip()), "done")
    text = body.message if len(body.message) <= TELEGRAM_CHARS else body.message[: TELEGRAM_CHARS - 1] + "…"
    deliver(db, ctx.bus, pc_line=f"Claude finished in {body.project}: {first}",
            telegram_html=f"<b>Claude finished in {esc(body.project)}</b>\n{esc(text)}", urgent=False,
            now=ctx.clock(), telegram=telegram_sender(db, ctx.bus))
    return {"ok": True}
