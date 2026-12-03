"""The local API: what the dashboard and the chibi talk to.

It listens on 127.0.0.1 only. Other devices reach it through `tailscale serve`, which
passes the PC's *.ts.net name as the Host header. Checks, outermost first:

1. Host: exactly 127.0.0.1:<port> or [api] tailnet_host. This stops DNS rebinding,
   where a web page's own domain is pointed at 127.0.0.1 to read this API.
2. CORS: only the Tauri window's origin (plus Vite's with --dev), so other web pages
   can't read the answers.
3. A secret on every route but /api/health and /api/pair (api_deps.py).

No documentation routes: nothing but this app has a reason to read them.
"""

from __future__ import annotations

import threading
from pathlib import Path

from fastapi import FastAPI, HTTPException, status
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field
from starlette.responses import PlainTextResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from .. import __version__
from ..errors import PairingError
from . import (api_admin, api_claude, api_commands, api_emails, api_events, api_opportunities, api_overview, api_remote,
               api_spotify, api_telegram)
from .api_deps import ApiContext, Ctx, Db, LocalOnly, OwnerLogin, local_host
from .devices import list_devices, redeem_code, revoke
from .events import EventBus

__all__ = ["ApiContext", "create_app", "openapi_document"]

TAURI_ORIGIN = "http://tauri.localhost"  # Tauri 2's default webview origin on Windows
VITE_ORIGIN = "http://localhost:5173"


class HostCheck:
    """Exact, port included. (Starlette's TrustedHostMiddleware ignores ports.)"""

    def __init__(self, app: ASGIApp, allowed: frozenset[str]) -> None:
        self.app, self.allowed = app, allowed

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http":
            hosts = [value for name, value in scope["headers"] if name == b"host"]
            if len(hosts) != 1 or hosts[0].decode("latin-1").lower() not in self.allowed:
                await PlainTextResponse("Invalid host header", status_code=400)(scope, receive, send)
                return
        await self.app(scope, receive, send)


MAX_BODY = 4096  # a pairing request is well under 1 KB
PROFILE_PATHS, MAX_PROFILE_BODY = ("/api/profile/text", "/api/profile"), 140_000  # 64 KB of text, some of it JSON escapes


async def _too_large(scope: Scope, receive: Receive, send: Send) -> None:
    await PlainTextResponse("Request body too large", status_code=413)(scope, receive, send)


class BodyLimit:
    """Refuses a body over MAX_BODY before the app reads it: FastAPI reads any body whole,
    and its 422 echoes it back. A body without Content-Length is read up to the limit,
    then handed on."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        # a Claude Code report carries up to 8,000 characters of the reply (Vietnamese is 3 bytes each)
        limit = MAX_PROFILE_BODY if scope["path"] in PROFILE_PATHS or scope["path"] == "/api/claude/report"             else MAX_BODY
        declared = [value for name, value in scope["headers"] if name == b"content-length"]
        if any(not v.isdigit() or len(v) > 9 or int(v) > limit for v in declared):
            await _too_large(scope, receive, send)
            return
        body, more = b"", True
        while more:
            message = await receive()
            if message["type"] != "http.request":  # the client went away
                return
            body += message.get("body", b"")
            more = message.get("more_body", False)
            if len(body) > limit:
                await _too_large(scope, receive, send)
                return
        handed = False

        async def replay() -> Message:
            nonlocal handed
            if handed:
                return await receive()  # later messages: a disconnect, which the event stream watches for
            handed = True
            return {"type": "http.request", "body": body, "more_body": False}

        await self.app(scope, replay, send)


class Health(BaseModel):
    ok: bool
    version: str


class PairRequest(BaseModel):
    code: str = Field(max_length=20)
    device_name: str = Field(default="", max_length=200)


class PairResponse(BaseModel):
    device_id: int
    key: str


class Device(BaseModel):
    id: int
    name: str
    created_at: str
    last_seen_at: str | None
    revoked_at: str | None


class DeviceList(BaseModel):
    devices: list[Device]


class Revoked(BaseModel):
    revoked: bool


def create_app(ctx: ApiContext) -> FastAPI:
    """Builds the app and reads nothing, so it can also produce the OpenAPI document."""
    app = FastAPI(title="Pocket Assistant", version=__version__, docs_url=None, redoc_url=None, openapi_url=None)
    app.state.ctx = ctx
    app.add_middleware(CORSMiddleware, allow_origins=[TAURI_ORIGIN] + ([VITE_ORIGIN] if ctx.dev else []),
                       allow_methods=["GET", "POST", "PUT", "DELETE"], allow_headers=["Authorization", "Content-Type"],
                       expose_headers=["X-Backup-Date", "X-Backup-SHA256"])
    app.add_middleware(BodyLimit)
    # Added last, so it runs first
    allowed ={local_host(ctx)} | ({ctx.cfg.api.tailnet_host} if ctx.cfg.api.tailnet_host else set())
    app.add_middleware(HostCheck, allowed=frozenset(allowed))

    @app.get("/api/health")
    def health() -> Health:
        return Health(ok=True, version=__version__)

    @app.post("/api/pair")
    def pair(body: PairRequest, _: OwnerLogin, ctx: Ctx, db: Db) -> PairResponse:
        try:
            device_id, key = redeem_code(db, body.code, body.device_name, ctx.clock())
        except PairingError as exc:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, str(exc)) from None
        return PairResponse(device_id=device_id, key=key)

    @app.get("/api/devices")
    def devices(_: LocalOnly, db: Db) -> DeviceList:
        return DeviceList(devices=[Device(**dict(r)) for r in list_devices(db)])

    @app.delete("/api/devices/{device_id}")
    def revoke_device(device_id: int, _: LocalOnly, ctx: Ctx, db: Db) -> Revoked:
        if not revoke(db, device_id, ctx.clock()):
            raise HTTPException(status.HTTP_404_NOT_FOUND, "No such device.")
        return Revoked(revoked=True)

    app.include_router(api_opportunities.router)
    app.include_router(api_emails.router)
    app.include_router(api_overview.router)
    app.include_router(api_events.router)
    app.include_router(api_admin.router)
    app.include_router(api_commands.router)
    app.include_router(api_telegram.router)
    app.include_router(api_spotify.router)
    app.include_router(api_remote.router)
    app.include_router(api_claude.router)
    return app


def openapi_document() -> dict:
    """The contract the dashboard's TypeScript types come from. Building the app reads
    nothing, so a placeholder context will do."""
    from ..config import Config

    ctx = ApiContext(cfg=Config("", 0, (), Path("unused.db"), 0), holder=None, bus=EventBus(),
                     launch_password="unused", stop=threading.Event())
    return create_app(ctx).openapi()
