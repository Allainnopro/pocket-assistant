"""The nightly backup, for the one device that keeps copies, and profile.toml over the API."""

from __future__ import annotations

import hashlib
import os
import threading
from typing import Literal

from fastapi import APIRouter, HTTPException, status
from fastapi.responses import FileResponse
from pydantic import BaseModel, field_validator

from ..errors import ConfigError
from ..models import OPPORTUNITY_KINDS
from ..profile import load_profile, profile_dict, profile_toml
from ..textnorm import fold
from .api_deps import ApiContext, Authorized, Ctx
from .backup import backup_folder, latest
from .events import PROFILE_CHANGED

router = APIRouter()

MAX_PROFILE_BYTES = 65_536
_writing = threading.Lock()  # one fixed staged name: two PUTs at once must not mix


class ProfileText(BaseModel):
    text: str


class Keyword(BaseModel):
    word: str
    weight: int  # > 0 boosts, < 0 penalizes

    @field_validator("weight")
    @classmethod
    def _not_zero(cls, weight: int) -> int:
        if weight == 0:
            raise ValueError("a keyword's weight can't be 0")
        return weight


class ProfileFilter(BaseModel):
    drop_sender_domains: list[str]
    drop_subject_patterns: list[str]
    drop_promotions: bool


class ProfileHome(BaseModel):
    name: str
    country: str
    weight: int
    area: Literal["city", "region", "country"]


class ProfileFormIn(BaseModel):
    levels: list[str]
    interests: list[str]
    open_to: list[str]
    homes: list[ProfileHome]
    outside_home: int
    remote_ok: str
    keywords: list[Keyword]
    aliases: dict[str, list[str]]
    filter: ProfileFilter


class ProfileForm(ProfileFormIn):
    all_kinds: list[str]


@router.get("/api/backup/latest", response_class=FileResponse)
def newest_backup(who: Authorized, ctx: Ctx) -> FileResponse:
    keeper = ctx.cfg.backup.keeper_device
    if who.kind != "device" or keeper is None or who.device_id != keeper:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Only the device that keeps backups can download them.")
    found = latest(backup_folder(ctx.cfg))
    if found is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No backup yet.")
    day, path = found
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while chunk := handle.read(1 << 20):
            digest.update(chunk)
    return FileResponse(path, media_type="application/gzip",
                        headers={"X-Backup-Date": day.isoformat(), "X-Backup-SHA256": digest.hexdigest()})


@router.get("/api/profile/text")
def read_profile(_: Authorized, ctx: Ctx) -> ProfileText:
    try:
        return ProfileText(text=ctx.cfg.profile_path.read_bytes().decode("utf-8"))
    except FileNotFoundError:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No profile.toml yet.") from None
    except UnicodeDecodeError:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "profile.toml isn't valid UTF-8.") from None


@router.put("/api/profile/text")
def write_profile(body: ProfileText, _: Authorized, ctx: Ctx) -> ProfileText:
    _save_profile_text(ctx, body.text)
    return body


def _save_profile_text(ctx: ApiContext, text: str) -> None:
    data = text.encode("utf-8")
    if len(data) > MAX_PROFILE_BYTES:
        raise HTTPException(413, "profile.toml can be at most 64 KB.")
    target = ctx.cfg.profile_path
    staged = target.with_name(target.name + ".new")
    with _writing:
        try:
            staged.write_bytes(data)
            try:
                load_profile(staged)
            except ConfigError as exc:
                raise HTTPException(status.HTTP_400_BAD_REQUEST, str(exc).replace(staged.name, target.name)) from None
            os.replace(staged, target)  # the engine's profile watcher re-ranks within 30 s
        finally:
            staged.unlink(missing_ok=True)
    ctx.bus.publish(PROFILE_CHANGED, {})


def _form(ctx: ApiContext) -> ProfileForm:
    try:
        profile = load_profile(ctx.cfg.profile_path)
    except ConfigError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from None
    return ProfileForm(**profile_dict(profile), all_kinds=list(OPPORTUNITY_KINDS))


@router.get("/api/profile")
def read_profile_form(_: Authorized, ctx: Ctx) -> ProfileForm:
    return _form(ctx)


@router.put("/api/profile")
def write_profile_form(body: ProfileFormIn, _: Authorized, ctx: Ctx) -> ProfileForm:
    data = body.model_dump()
    for h in data["homes"]:
        h["name"] = h["name"].strip()  # load_profile strips too; aliases must match the stripped name
    aliases: dict[str, list[str]] = {}
    for word, spellings in data["aliases"].items():
        if word.strip():  # a padded key is the same word; merge rather than let profile_toml drop it as an orphan
            merged = aliases.setdefault(word.strip(), [])
            merged += [s for s in spellings if s not in merged]
    data["aliases"] = aliases
    for k in data["keywords"]:
        k["word"] = k["word"].strip()
    seen: set[str] = set()
    for k in data["keywords"]:
        if fold(k["word"]) in seen:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, f"{k['word']} is listed twice; keep it in one place.")
        seen.add(fold(k["word"]))
    _save_profile_text(ctx, profile_toml(data))
    return _form(ctx)
