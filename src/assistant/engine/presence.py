"""Where the owner is (M6 part 2c): each app reports keyboard or mouse input once a minute. The owner is "at a PC"
when a device had input in the last few minutes; alerts and reports go there, or to Telegram when away, and urgent
ones to both. The PC side is a `pc_alert` live event the bar shows without taking focus.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Callable

from ..store import Store
from .events import EventBus

PRESENT_FOR = timedelta(minutes=5)
REPORTING_WITHIN = timedelta(seconds=90)  # the app reports every 60 s: one missed beat and it isn't there
PC_LINE_CHARS = 160


def note_presence(db: Store, device_id: int, idle_seconds: int, now: datetime) -> None:
    """Store when this machine last had input (not when it reported) and that it reported."""
    last_input = now - timedelta(seconds=idle_seconds)
    db.conn.execute("UPDATE devices SET active_at = ?, seen_at = ? WHERE id = ?",
                    (last_input.isoformat(timespec="seconds"), now.isoformat(timespec="seconds"), device_id))
    db.conn.commit()


def at_pc(db: Store, now: datetime):
    """The device with the latest input within PRESENT_FOR whose app is still reporting; else None."""
    return db.conn.execute(
        "SELECT id, name, active_at FROM devices WHERE revoked_at IS NULL AND active_at >= ? AND seen_at >= ? "
        "ORDER BY active_at DESC LIMIT 1",
        ((now - PRESENT_FOR).isoformat(timespec="seconds"), (now - REPORTING_WITHIN).isoformat(timespec="seconds"))
    ).fetchone()


def deliver(db: Store, bus: EventBus, *, pc_line: str, telegram_html: str, urgent: bool, now: datetime,
            open: str | None = None, telegram: Callable[[str], bool] | None = None) -> list[str]:
    """Send by presence; returns where it went ("pc", "telegram"). `telegram` sends and returns whether it got
    through (None: Telegram isn't set up)."""
    went = []
    pc = at_pc(db, now)
    if pc is not None:
        if pc_line:  # empty: an earlier line already covered this one (a later chunk of the same alert)
            line = pc_line if len(pc_line) <= PC_LINE_CHARS else pc_line[: PC_LINE_CHARS - 1] + "…"
            bus.publish("pc_alert", {"device_id": pc["id"], "text": line, "open": open})
        went.append("pc")
    if telegram is not None and (urgent or pc is None) and telegram(telegram_html):
        went.append("telegram")
    return went
