# M6 part 2c: presence routing and template reports: implementation plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Alerts and three template reports reach the owner on the PC they are using (the bar pops up without focus) or on Telegram when away; urgent items go to both.

**Architecture:** Each app reports input activity once a minute; the engine keeps `devices.active_at`. One `deliver()` routes a message by presence: a `pc_alert` live event for the active device and/or Telegram. The alert job and a new reports job both use it.

**Tech Stack:** Python/FastAPI/SQLite, Rust/Tauri 2 (`windows` crate, already has `Win32_UI_Input_KeyboardAndMouse`), React.

**Spec:** `docs/superpowers/specs/2026-12-02-m6d-presence-reports-design.md`

## Global Constraints

- Present = a non-revoked device whose `active_at` is within 5 minutes; the target is the latest `active_at`.
- The app posts `POST /api/presence {active: bool}` every 60 s, `active` = input within the last 300 s (`GetLastInputInfo` vs `GetTickCount64`). The response is `{device_id}`.
- Routing: urgent email → PC (if present) and Telegram; deadline alerts and reports → PC if present, else Telegram. Quiet hours 23:00–07:00 (HCMC) hold deadlines and reports (unchanged rule).
- Reports at 07:30 (morning), 21:30 (evening), Sunday 20:00 (weekly), HCMC time; each recorded in `reports_sent(kind, period)` (period = local date, or the week's Monday date) and sent at most once; a missed one is sent later the same day (week), never after.
- Telegram text through `esc()`/`link()` and `split()`; email lines use `urgent_lines` (sender and subject, defanged, flagged mail hidden).
- The PC line is plain text ≤ 160 chars; the bar shows it with `show_bar_quietly` (no `set_focus`) and hides it after 8 s; reports carry `open: "today"`.
- New Tauri commands (`idle_seconds`, `show_bar_quietly`, `open_dashboard`): `build.rs`, bar capability, grants test.
- Commit trailer: `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.

## Review Focus

1. Owner at the laptop: a deadline alert shows there and does not also go to Telegram; an urgent email goes to both.
2. Owner away (no input for 6 minutes on every device): everything goes to Telegram.
3. Engine restarted at 08:10: the morning briefing is sent once then; restarted at 00:30 the next day: yesterday's isn't.
4. The bar popping up for an alert never takes focus from what the owner is typing.
5. Two machines: an alert pops up only on the one used last.

---

### Task 1: Presence and delivery on the engine

**Files:**
- Modify: `src/assistant/store.py` (`_v14_presence_reports`: `devices.active_at TEXT`; `reports_sent(kind TEXT CHECK(kind IN ('morning','evening','weekly')), period TEXT, sent_at TEXT, PRIMARY KEY(kind, period))`), `src/assistant/engine/telegram_alerts.py` (send through `deliver`), `src/assistant/engine/api_remote.py` (`POST /api/presence`)
- Create: `src/assistant/engine/presence.py` (`note_presence(db, device_id, active, now)`, `at_pc(db, now) -> Row | None`, `deliver(db, bus, *, pc_line, telegram_html, urgent, now, open=None, send=...) -> list[str]` returns where it went)
- Regenerate the API contract.
- Test: `tests/test_presence.py`, `tests/test_telegram_alerts.py`, `tests/test_store.py`

- [ ] **Step 1: Failing tests:** migration v14; `/api/presence` updates `active_at` when active, leaves it when not, returns the device id, 403 for the owner login; `at_pc` none / one / two (latest) / 6-minute-old → none / revoked ignored; `deliver` urgent → event + Telegram, non-urgent present → event only, away → Telegram only; the event is `pc_alert {device_id, text, open}`; the alert job: present → deadline as event, urgent email both.
- [ ] **Step 2–4:** RED; implement; `pytest -q` and `npm run check:api` green.
- [ ] **Step 5: Commit** `Presence: where the owner is, and delivery by it`.

### Task 2: Template reports

**Files:**
- Create: `src/assistant/engine/reports.py` (`due(now) -> list[tuple[kind, period]]`, `build(kind, db, ctx_like, now) -> tuple[pc_line, telegram_html]`, `ReportsJob(store, cfg, bus)` every 5 min)
- Modify: `src/assistant/engine/runtime.py` (job `reports`, not in `--dev`)
- Test: `tests/test_reports.py`, `tests/test_engine_runtime.py` (job list)

- [ ] **Step 1: Failing tests:** `due` at 07:29 → none, 07:30 → morning, 23:10 → none (quiet hours), Sunday 20:00 → weekly; a sent report isn't due again; 00:30 next day → yesterday's morning not due; morning contains today–+2 deadlines, new top picks since the last morning, urgent emails as `urgent_lines`; evening has today's new count, tomorrow's deadlines, today's spend; weekly has the week's counts by kind, starred, applied, next week's deadlines, spend vs cap; PC line ≤ 160 chars; delivered through `deliver` and recorded once.
- [ ] **Step 2–4:** RED; implement; `pytest -q` green.
- [ ] **Step 5: Commit** `Reports: morning, evening and weekly, by presence`.

### Task 3: The laptop

**Files:**
- Modify: `app/src-tauri/src/lib.rs` (`idle_seconds`, `show_bar_quietly` = `show_bar` without `set_focus`, `open_dashboard`), `build.rs`, `capabilities/bar.json`, grants test; `app/src/api/events.ts` (`pc_alert`), `app/src/views/Bar.tsx` (post presence every 60 s and remember the device id; one event stream always open while signed in; `pc_alert` for this device shows the line quietly with an "Open" button when `open` is set; `remote_command` handled only while remote mode is on)
- Test: grants test; `app/src/views/Bar.test.tsx`

- [ ] **Step 1: Failing tests:** grants include the three commands for the bar only; the bar posts `/api/presence` with `active` from `idle_seconds` (< 300 → true); a `pc_alert` for its device calls `show_bar_quietly` (never `reveal_bar`) and shows the text, "Open" calls `open_dashboard`; one for another device is ignored; with remote mode off a `remote_command` is ignored while `pc_alert`s still show.
- [ ] **Step 2–4:** RED; implement; `cargo test --lib`, clippy, `npm run verify` green.
- [ ] **Step 5: Commit** `Presence: the laptop reports activity and shows alerts quietly`.

### Task 4: Docs

**Files:** `deploy/README.md` (presence and reports), `CLAUDE.md` (layout lines, roadmap: M6 part 2 done).

- [ ] **Step 1:** Write; **Step 2:** `npm run verify` and `pytest -q` green; **Step 3: Commit** `Docs: presence routing and reports`.
