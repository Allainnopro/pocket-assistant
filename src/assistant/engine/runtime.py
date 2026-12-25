"""`assistant engine`: one long-running process that keeps your opportunities fresh.

| Job           | Every   | Does                                                      |
|---------------|---------|-----------------------------------------------------------|
| sweep         | 1 hour  | deletes email bodies past 7 days (the privacy rule)       |
| check_mail    | 2 min   | asks Gmail for new mail; new mail starts extract at once |
| extract       | 1 min   | runs the queue through Haiku, 4 emails at a time          |
| backup        | 1 hour  | after 03:00 HCMC: one gzipped copy a day, newest 7 kept   |
| labels        | 5 min   | writes each sorted email's Jarvis/ label in Gmail         |
| profile_watch | 30 s    | profile.toml saved: re-ranks everything                   |

The order above is also the catch-up order after the laptop wakes. One engine
at a time (engine.lock); while it runs, the CLI commands that write refuse.
"""

from __future__ import annotations

import logging
import os
import secrets
import threading
import time
import traceback
from collections.abc import Callable
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from ..config import Config
from ..gmail_imap import LabelWriter
from ..ingest import query_exclusions
from ..llm import LLM
from ..pipeline import utc_now
from ..store import Store
from ..vault import redact
from .api_deps import ApiContext
from .backup import BackupJob, backup_folder
from .events import EventBus
from .jobs import CheckMailJob, ExtractJob, ProfileHolder, ProfileWatchJob, SweepJob
from .labels import LABEL_EVERY, LabelJob
from .lock import EngineLock, lock_path
from .logs import setup_logging, stop_logging
from .scheduler import Scheduler
from .remote import EXPIRE_EVERY, expire
from .reports import REPORT_EVERY, ReportsJob
from .telegram_alerts import ALERT_EVERY, AlertJob

SWEEP_EVERY = timedelta(hours=1)
CHECK_EVERY = timedelta(minutes=2)
EXTRACT_EVERY = timedelta(minutes=1)
PROFILE_EVERY = timedelta(seconds=30)
BACKUP_EVERY = timedelta(hours=1)
BANNER = "Engine running. New mail is checked every 2 minutes. Press Ctrl+C to stop."


class Engine:
    """Use it from one thread: its Store connection belongs to the thread that built it.
    Setting `stop` (Ctrl+C) lets the running job finish and starts nothing new."""

    def __init__(self, cfg: Config, *, clock: Callable[[], datetime], gmail: Callable[[], Any], llm: LLM | None,
                 label_writer: Callable[[], LabelWriter], bus: EventBus, log: logging.Logger,
                 stop: threading.Event | None = None,
                 gmail_token: Callable[[], bytes | None] = lambda: None, dev: bool = False) -> None:
        self.cfg, self.bus, self.log = cfg, bus, log
        self.stop = stop or threading.Event()
        self.store = Store(cfg.db_path)
        try:
            self.holder = ProfileHolder.from_file(cfg.profile_path)
            # Holding engine.lock, no run can be mid-call: give back what a hard stop left claimed
            released = self.store.release_orphaned_claims()
            # new kind rules (email_kinds.RULES_VERSION) reach the mail already stored; the AI's answers stay
            resorted = (self.store.resort_kinds((cfg.gmail_address, *cfg.university_addresses))
                        if self.store.kinds_outdated() else 0)
        except BaseException:
            self.store.close()
            raise
        if released:
            log.info(f"gave back {released} attempt(s) held by calls a hard stop cut off")
        if resorted:
            log.info(f"sorted {resorted} stored email(s) with the current kind rules")
        unsupported = query_exclusions(cfg.gmail_query)[1]
        if unsupported:
            log.warning(f"config.toml [gmail] query: new mail can't be filtered by {' '.join(unsupported)}; "
                        "only label exclusions (-in:, -category:) apply to it. The rest still applies to "
                        "the catch-up search and `assistant sync`.")
        say = log.info
        self.scheduler = Scheduler(clock, on_error=self._job_failed)
        jobs = [("sweep", SWEEP_EVERY, SweepJob(self.store, say))]
        if not dev:  # --dev runs on a restored backup: it must never be a second engine on the real mailbox
            jobs += [
                ("check_mail", CHECK_EVERY, CheckMailJob(self.store, gmail, cfg, bus, self.scheduler, say,
                                                         gmail_token=gmail_token)),
                ("extract", EXTRACT_EVERY, ExtractJob(self.store, llm, self.holder, cfg, bus, say,
                                                      workers=cfg.engine.extract_workers, cancel=self.stop)),
                ("backup", BACKUP_EVERY, BackupJob(cfg.db_path, backup_folder(cfg), bus, say)),
                ("telegram_alerts", ALERT_EVERY, AlertJob(self.store, cfg, bus, say)),
                ("remote_expiry", EXPIRE_EVERY, lambda now: expire(self.store, now)),
                ("reports", REPORT_EVERY, ReportsJob(self.store, cfg, bus, llm)),
                ("labels", LABEL_EVERY, LabelJob(self.store, label_writer, say)),
            ]
        jobs.append(("profile_watch", PROFILE_EVERY, ProfileWatchJob(self.store, cfg, self.holder, bus, say)))
        for name, every, job in jobs:
            self.scheduler.add(name, every, self._clears_its_error(name, job))

    def _clears_its_error(self, name: str, job: Callable[[datetime], timedelta | None]):
        """A job that runs cleanly again ends its "job_error" problem."""
        def run(now: datetime) -> timedelta | None:
            delay = job(now)
            self.bus.report(f"job:{name}", None)
            return delay
        return run

    def _job_failed(self, name: str, exc: BaseException) -> None:
        """A bug or a surprise in one job: log where (never local data), tell the
        dashboard, and let the scheduler run it again at its next time."""
        frames = traceback.extract_tb(exc.__traceback__)
        where = f" (at {Path(frames[-1].filename).name}:{frames[-1].lineno} in {frames[-1].name})" if frames else ""
        self.log.error(f"{name} failed: {type(exc).__name__}: {redact(str(exc))}{where}")
        self.bus.report(f"job:{name}", "job_error", detail=f"{name}: {type(exc).__name__}")

    def run(self, poll_seconds: float = 15.0) -> None:
        self.scheduler.run_forever(self.stop, poll_seconds)

    def close(self) -> None:
        self.store.close()


def wait_until_stopped(thread: threading.Thread, stop: threading.Event, *,
                       sleep: Callable[[float], None] = time.sleep, say: Callable[[str], None] = print) -> None:
    """The main thread waits in short sleeps, because on Windows a blocking wait
    ignores Ctrl+C until it times out. The first Ctrl+C lets the running job
    finish (no paid reply is thrown away); a second one quits at once."""
    while thread.is_alive():
        try:
            sleep(0.2)
        except KeyboardInterrupt:
            if stop.is_set():
                raise
            stop.set()
            say("Stopping after the current job... (Ctrl+C again to quit now)")


# --dev only: the browser dashboard's dev server (app/vite.config.ts) reads the launch password here and
# hands it to its own page, so the owner never copies it out of a terminal (where Ctrl+C means "stop").
# Only a checkout has app/; the file lives while the engine runs, and a stale one is useless (new each start).
DEV_PASSWORD_FILE = Path(__file__).resolve().parents[3] / "app" / ".launch-password"


def _spotify(cfg: Config):
    """The Spotify client when the owner's app is configured; signing in can come later (it reads the
    vault on each use)."""
    if not cfg.spotify.client_id:
        return None
    from ..spotify import Spotify
    from ..vault import load, save

    return Spotify(cfg.spotify.client_id, lambda: load("spotify"), lambda token: save("spotify", token))


def _start_telegram(ctx: ApiContext, log: logging.Logger) -> None:
    """The bot runs only when its token is saved; saving one later takes an engine restart."""
    from ..errors import SecretError
    from ..vault import load
    from .telegram_bot import TelegramBot

    try:
        token = load("telegram")
    except SecretError:
        return
    TelegramBot(ctx, token).start()
    log.info("telegram bot started")


def _hand_over(password: str) -> None:
    if DEV_PASSWORD_FILE.parent.is_dir():
        DEV_PASSWORD_FILE.write_text(password, encoding="utf-8")


def _quit_now() -> None:
    """The second Ctrl+C. Calls on their way are dropped; the attempts their emails
    hold are given back at the next start (Store.release_orphaned_claims)."""
    logging.shutdown()
    os._exit(130)


def run_engine(cfg: Config, dev: bool = False) -> None:
    """dev: print the launch password, hand it to the Vite dev server, and never check mail or call the model."""
    lock = EngineLock(lock_path(cfg))
    lock.acquire()  # before anything else: a second engine changes nothing
    try:
        log = setup_logging(cfg.db_path.parent / "logs")
        from .. import gmail_imap
        from .. import llm as llm_module
        from .api import ApiContext, create_app
        from .server import ApiServer

        llm = None if dev else llm_module.VaultLLM()  # no key: say so now, not at the first email
        stop, ready, failed, made = threading.Event(), threading.Event(), [], []

        def engine_thread() -> None:
            try:
                engine = Engine(cfg, clock=utc_now, gmail=lambda: gmail_imap.open_mailbox(cfg), llm=llm,
                                bus=EventBus(), log=log, stop=stop, gmail_token=gmail_imap.token_fingerprint,
                                label_writer=lambda: gmail_imap.open_label_writer(cfg), dev=dev)
            except BaseException as exc:  # a broken profile.toml, a locked database...
                failed.append(exc)
                ready.set()
                return
            made.append(engine)
            ready.set()
            try:
                engine.run()
            except BaseException as exc:
                failed.append(exc)
            finally:
                engine.close()

        thread = threading.Thread(target=engine_thread, name="engine", daemon=True)
        thread.start()
        while not ready.wait(0.1):
            pass
        server = None
        try:
            if not failed:
                password = secrets.token_urlsafe(32)  # new at each launch
                ctx = ApiContext(cfg=cfg, holder=made[0].holder, bus=made[0].bus, launch_password=password,
                                 stop=stop, dev=dev, llm=llm, spotify=None if dev else _spotify(cfg),
                                 gmail=None if dev else lambda: gmail_imap.open_mailbox(cfg),
                                 label_writer=None if dev else lambda: gmail_imap.open_label_writer(cfg))
                server = ApiServer(create_app(ctx), cfg.api.port)
                port = server.start()
                if not dev:  # --dev runs on a restored backup: it must not answer the real chat
                    _start_telegram(ctx, log)
                log.info(f"engine started ({cfg.engine.extract_workers} extract workers)")
                print(BANNER)
                print(f"API on http://127.0.0.1:{port}")
                if dev:
                    print(f"Launch password: {password}")  # printed only, never logged
                    _hand_over(password)
                try:
                    wait_until_stopped(thread, stop)
                except KeyboardInterrupt:
                    stop.set()  # whatever is still queued must not start
                    print("Stopped without waiting for the current job.")
                    _quit_now()
        finally:
            if dev:
                DEV_PASSWORD_FILE.unlink(missing_ok=True)
            try:
                if server is not None:
                    server.stop()  # the server first: it holds no job, and its streams end on `stop`
                if thread.is_alive():  # a failed start: the engine goes too, after its current job
                    stop.set()
                    while thread.is_alive():
                        thread.join(0.2)
            except KeyboardInterrupt:  # the second Ctrl+C can land here too
                stop.set()
                print("Stopped without waiting for the current job.")
                _quit_now()
        if failed:
            raise failed[0]
        log.info("engine stopped")
        print("Engine stopped.")
    finally:
        stop_logging()
        lock.release()
