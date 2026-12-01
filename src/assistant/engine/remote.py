"""Remote mode (M6 part 2b): a Telegram message becomes a harmless command for the machine that has remote
mode on. The engine queues it as a `proposed` command for that device and publishes a `remote_command` event;
the bar window on that machine runs it like a typed command and reports back, and the result goes to the chat.
A command nobody takes within a minute expires, so a laptop waking hours later can't run it.
"""

from __future__ import annotations

import re
from datetime import datetime, timedelta

from .. import notify
from ..errors import SecretError
from ..notify import TelegramError, esc
from ..store import Store
from ..vault import load

EXPIRE_AFTER = timedelta(seconds=60)
EXPIRE_EVERY = timedelta(seconds=30)
RUN_LIMIT = timedelta(minutes=5)  # a claimed command with no outcome by then failed on the machine
NO_MACHINE = "No machine is in remote mode. Turn it on in the tray on your laptop."
NEEDS_CONFIRM = "That needs a confirm at the laptop."


def set_remote(db: Store, device_id: int, on: bool) -> None:
    db.conn.execute("UPDATE devices SET remote_on = ? WHERE id = ?", (int(on), device_id))
    db.conn.commit()


def pick_target(db: Store, text: str):
    """(device row or None, the text without "on <name>", the reason when None). "on <name>" counts only when
    <name> is a paired device ("play Skyfall on Spotify" keeps its words)."""
    devices = db.conn.execute("SELECT id, name, remote_on, last_seen_at FROM devices WHERE revoked_at IS NULL "
                              "ORDER BY last_seen_at IS NULL, last_seen_at DESC, id DESC").fetchall()
    named = re.fullmatch(r"(.+?)\s+on\s+(.+)", text.strip(), re.IGNORECASE)
    if named:
        match = [d for d in devices if d["name"].casefold() == named[2].strip().casefold()]
        if match:
            if not match[0]["remote_on"]:
                return None, text, f"{match[0]['name']} isn't in remote mode. Turn it on in its tray."
            return match[0], named[1].strip(), ""
    on = [d for d in devices if d["remote_on"]]
    return (on[0], text.strip(), "") if on else (None, text, NO_MACHINE)


def queue_remote(db: Store, ctx, text: str) -> str:
    """Queue `text` for the remote machine; returns the reply for the chat."""
    from .api_commands import Offline, ask  # api_commands imports this module

    device, text, reason = pick_target(db, text)
    if device is None:
        return reason
    answer = ask(ctx, db, text)
    if isinstance(answer, Offline):
        return answer.say
    tool, args, tier, say = answer
    if tool is None:
        db.add_command(device_id=device["id"], text=text, tool=None, args={}, tier=None, status="none",
                       source="telegram")
        return say
    if tier != "harmless":  # changes stay at the laptop, where the confirm shows the exact windows
        cid = db.add_command(device_id=device["id"], text=text, tool=tool, args=args, tier=tier, status="proposed",
                             source="telegram")
        db.set_command_outcome(cid, "refused", "needs a confirm at the laptop")
        return NEEDS_CONFIRM
    cid = db.add_command(device_id=device["id"], text=text, tool=tool, args=args, tier=tier, status="proposed",
                         source="telegram")
    ctx.bus.publish("remote_command", {"id": cid, "device_id": device["id"], "tool": tool, "args": args, "say": say})
    return f"Sent to {device['name']}: {say}"


def tell(db: Store, html_text: str) -> None:
    """Best effort: a message to the paired chat (no token or no pairing: nothing)."""
    chat = db.get_state("telegram_chat_id")
    if chat is None:
        return
    try:
        notify.send(load("telegram"), int(chat), html_text)
    except (SecretError, TelegramError):
        pass


def relay_outcome(db: Store, command_id: int, status: str, detail: str | None) -> None:
    row = db.conn.execute("SELECT source FROM commands WHERE id = ?", (command_id,)).fetchone()
    if row is None or row["source"] != "telegram":
        return
    tell(db, esc(detail or status) if status == "ok" else f"Couldn't: {esc(detail or status)}")


def _sql_time(moment: datetime) -> str:
    return moment.strftime("%Y-%m-%d %H:%M:%S")  # how SQLite's datetime('now') writes created_at


def claim(db: Store, command_id: int, device_id: int, now: datetime) -> bool:
    """The target machine takes a fresh Telegram command before running it, once. An event that reaches a
    machine late (a laptop waking with it still in its socket) finds the minute gone and runs nothing."""
    with db.conn:
        return db.conn.execute(
            """UPDATE commands SET claimed_at = ? WHERE id = ? AND device_id = ? AND source = 'telegram'
               AND status = 'proposed' AND claimed_at IS NULL AND created_at >= ?""",
            (_sql_time(now), command_id, device_id, _sql_time(now - EXPIRE_AFTER))).rowcount == 1


def expire(db: Store, now: datetime) -> None:
    """Fail Telegram commands nobody took within EXPIRE_AFTER, or took without reporting within RUN_LIMIT,
    and say so in the chat."""
    rows = db.conn.execute(
        """SELECT c.id, c.text, c.claimed_at, d.name FROM commands c LEFT JOIN devices d ON d.id = c.device_id
           WHERE c.source = 'telegram' AND c.status = 'proposed'
           AND ((c.claimed_at IS NULL AND c.created_at < ?) OR c.claimed_at < ?)""",
        (_sql_time(now - EXPIRE_AFTER), _sql_time(now - RUN_LIMIT))).fetchall()
    for row in rows:
        name = row["name"] or "the machine"
        if row["claimed_at"] is None:
            detail, message = f"no answer from {name}", f"No answer from {esc(name)}, so this expired"
        else:
            detail, message = f"no result from {name}", f"No result from {esc(name)} for"
        if db.set_command_outcome(row["id"], "failed", detail):
            tell(db, f"{message}: {esc(row['text'])}")
