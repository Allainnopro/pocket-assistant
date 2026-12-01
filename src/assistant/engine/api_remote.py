"""A machine tells the engine whether it is in remote mode (switched on at the machine itself)."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel

from .api_deps import Authorized, Ctx, Db
from .remote import claim, set_remote

router = APIRouter()


class RemoteIn(BaseModel):
    on: bool


class RemoteOut(BaseModel):
    device_id: int


@router.post("/api/remote")
def remote_mode(body: RemoteIn, who: Authorized, db: Db) -> RemoteOut:
    if who.device_id is None:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Only a paired machine has a remote mode.")
    set_remote(db, who.device_id, body.on)
    return RemoteOut(device_id=who.device_id)


@router.post("/api/commands/{command_id}/claim")
def claim_command(command_id: int, who: Authorized, ctx: Ctx, db: Db) -> dict[str, bool]:
    """The bar asks before running a Telegram command: only its target, only once, only within the minute."""
    if who.device_id is None or not claim(db, command_id, who.device_id, ctx.clock()):
        raise HTTPException(status.HTTP_409_CONFLICT, "That command isn't this machine's to run (taken or expired).")
    return {"ok": True}
