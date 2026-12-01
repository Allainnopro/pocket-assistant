"""Pairing the Telegram bot from the dashboard: a one-time code to send it, and unpairing."""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel

from ..errors import SecretError
from ..vault import load
from .api_deps import Authorized, Ctx, Db
from .telegram_bot import BLOCKED_KEY, CHAT_KEY, CODE_TTL, new_code

router = APIRouter()


class TelegramCode(BaseModel):
    code: str
    expires_at: str


@router.post("/api/telegram/pair")
def pair(_: Authorized, ctx: Ctx, db: Db) -> TelegramCode:
    try:
        load("telegram")
    except SecretError:
        raise HTTPException(status.HTTP_409_CONFLICT, "Save the bot token on the engine first.") from None
    code, expires = new_code(db, ctx.clock())
    return TelegramCode(code=code, expires_at=expires.isoformat(timespec="seconds"))


@router.post("/api/telegram/unpair")
def unpair(_: Authorized, db: Db) -> dict[Literal["ok"], bool]:
    db.set_state(CHAT_KEY, None)
    db.set_state(BLOCKED_KEY, None)
    return {"ok": True}
