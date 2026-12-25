"""Gmail shows how each email was sorted: one Jarvis/ label for the last 30 days of mail.

`mail_items.gmail_label` is what was last written, so Gmail is signed into only when an email's kind
has moved away from it, and a label the owner removes by hand stays removed.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime, timedelta

from ..email_kinds import GMAIL_LABELS
from ..gmail_imap import LabelWriter
from ..store import Store
from .api_emails import KIND_SQL
from .jobs import _gmail_trouble

LABEL_EVERY = timedelta(minutes=5)
WINDOW = timedelta(days=30)
SEARCH_LAG = timedelta(hours=1)  # Gmail's search can trail new mail: a younger miss is looked for again


class LabelJob:
    def __init__(self, store: Store, writer: Callable[[], LabelWriter], log: Callable[[str], None]) -> None:
        """writer: opens a LabelWriter (gmail_imap.open_label_writer), a fresh one for each run that has work."""
        self.store, self.writer, self.log = store, writer, log

    def __call__(self, now: datetime) -> None:
        if self.store.get_state("last_check_error"):
            return  # the mail check can't get in: a refused password mustn't be tried twice as often
        due: dict[str | None, list] = {}  # wanted label -> the emails that don't have it written yet
        for row in self.store.conn.execute(
                f"SELECT m.message_id, m.received_at, m.gmail_label, {KIND_SQL} AS kind FROM mail_items m "
                "WHERE m.status != 'new' AND m.received_at >= ?", ((now - WINDOW).isoformat(),)).fetchall():
            wanted = GMAIL_LABELS.get(row["kind"])
            if wanted != row["gmail_label"]:
                due.setdefault(wanted, []).append(row)
        if not due:
            return
        try:
            with self.writer() as box:
                # shortcut: the newest 5000 of 31 days; page the search if a month ever holds more
                refs = {ref.id: ref for ref in box.search("newer_than:31d", 5000)}
                if not refs:  # mail is due, so an empty month is a bad answer, not deleted mail
                    self.log("labels: Gmail's search found no mail at all; trying again later")
                    return
                for wanted, rows in due.items():
                    self._write(box, refs, wanted, rows, now)
        except Exception as exc:
            trouble = _gmail_trouble(exc)
            if trouble is None:
                raise
            self.log(f"labels: not finished ({trouble}); trying again later")

    def _write(self, box: LabelWriter, refs: dict, wanted: str | None, rows: list, now: datetime) -> None:
        found = [refs[r["message_id"]] for r in rows if r["message_id"] in refs]
        if wanted:
            box.add_label([ref.uid for ref in found if wanted not in ref.labels], wanted)
        for old in GMAIL_LABELS.values():  # only our ten: a Jarvis/ label the owner made stays
            if old != wanted:
                box.remove_label([ref.uid for ref in found if old in ref.labels], old)
        lagging = (now - SEARCH_LAG).isoformat()
        done = [(wanted, r["message_id"]) for r in rows if r["message_id"] in refs or r["received_at"] < lagging]
        with self.store.transaction():
            self.store.conn.executemany("UPDATE mail_items SET gmail_label = ? WHERE message_id = ?", done)
        gone = len(done) - len(found)  # recorded without a label, so this line is their only trace
        self.log(f"labels: {len(found)} email(s) now {wanted or 'unlabelled'}"
                 + (f", {gone} not in Gmail" if gone else ""))
