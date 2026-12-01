# M6 part 2b: remote mode: implementation plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A Telegram message runs as a harmless command on the machine that has remote mode on, and the result comes back to the chat.

**Architecture:** The engine turns Telegram free text into a proposal (the bar's AI step), queues it for the target device and publishes a `remote_command` live event. The bar window on that device runs it like a typed command and posts the outcome, which the engine relays to Telegram. Remote mode is a per-machine switch that also keeps Windows awake.

**Tech Stack:** Python/FastAPI/SQLite, Rust/Tauri 2 (`windows` crate), React.

**Spec:** `docs/superpowers/specs/2026-12-01-m6c-remote-mode-design.md`

## Global Constraints

- Only `harmless` tools run remotely; the tier comes from `commands.TOOLS`, never the reply.
- Remote mode is off by default; only the machine itself turns it on (tray tick or Settings). Stored in `remote.json` (`remote-dev.json` in debug) beside `hotkey.json`.
- Target: devices with `remote_on = 1` and not revoked; with several, the latest `last_seen_at`; text ending in `on <name>` (case-insensitive, a paired device name) picks that one and is cut from the text.
- A Telegram command not reported within 60 s is failed (`detail = "no answer from <name>"`) and the chat told; the job runs every 30 s.
- Results to Telegram go through `notify.send` with `esc()`; nothing from email is involved.
- Keep-awake: `SetThreadExecutionState(ES_CONTINUOUS | ES_SYSTEM_REQUIRED)` while on, `ES_CONTINUOUS` alone when off.
- New Tauri commands are added to `build.rs`, a capability file and the grants test (`get_remote`/`set_remote`: bar and dashboard).
- Commit trailer: `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.

## Review Focus

1. Two machines connected: a remote command runs only on its target, never on both.
2. A change-tier proposal from Telegram (`close notepad`) never reaches a laptop.
3. A laptop offline or asleep: the command expires after 60 s and can't run when the laptop wakes hours later.
4. Remote mode off on the laptop: commands are refused at the engine ("no machine in remote mode") and the bar ignores any stray event.
5. The bar's own typed commands keep working while a remote command runs (no shared busy state lost).

---

### Task 1: The engine side

**Files:**
- Modify: `src/assistant/store.py` (`_v13_remote`: `ALTER TABLE devices ADD COLUMN remote_on INTEGER NOT NULL DEFAULT 0`, `ALTER TABLE commands ADD COLUMN source TEXT NOT NULL DEFAULT 'bar'`; `add_command(..., source="bar")`), `src/assistant/engine/api_commands.py` (split the AI step into `ask(ctx, db, text) -> Proposal | Offline`; `CommandRow.source`), `src/assistant/engine/runtime.py` (job `remote_expiry`, 30 s)
- Create: `src/assistant/engine/remote.py` (`set_remote(db, device_id, on)`, `pick_target(db, text) -> tuple[device row | None, str]`, `queue_remote(db, ctx, text) -> str` reply for the chat, `expire(db, ctx, now, send) -> None`), `src/assistant/engine/api_remote.py` (`POST /api/remote {on: bool}` → `{device_id: int}`; 403 for the local owner login, devices only)
- Modify: outcome endpoint: a `source = telegram` command's outcome is sent to the chat (`"<result>"` or `"Couldn't: <detail>"`)
- Regenerate the API contract.
- Test: `tests/test_remote.py`, `tests/test_api_remote.py`, `tests/test_api_commands.py`, `tests/test_store.py`

**Interfaces:**
- Produces: event `remote_command` `{id, device_id, tool, args, say}` on `ctx.bus`; `queue_remote` replies `Sent to <name>: <say>`, `No machine is in remote mode. Turn it on in the tray on your laptop.`, `That needs a confirm at the laptop.`, the proposal's `say` when no tool fits, or `AI is offline: <reason>`.

- [ ] **Step 1: Failing tests:** migration v13 columns; `/api/remote` sets and clears the flag and returns the device id; `pick_target` with none / one / two (latest seen) / `on laptop`; `queue_remote` harmless → row `proposed`, `source = telegram`, `device_id` target, event published, reply names the target; change tier → refusal, no row run, no event; no target → refusal, no AI call; outcome of a telegram command sends the result to the chat; `expire` fails a 61 s old one, tells the chat once, leaves a 30 s old one and bar commands alone; a late outcome after expiry → 409.
- [ ] **Step 2: Run** the test files → FAIL. **Step 3: Implement.** **Step 4: Run** `pytest -q` and `npm run check:api` → pass.
- [ ] **Step 5: Commit** `Remote mode: engine queue, target, expiry`.

### Task 2: Telegram hands free text to the queue

**Files:**
- Modify: `src/assistant/engine/telegram_bot.py` (free text → `queue_remote`, replacing the hint; `/start` and the 4 commands unchanged)
- Test: `tests/test_telegram_bot.py`

- [ ] **Step 1: Failing tests:** free text from the paired chat calls `queue_remote` and replies its text; another chat still gets nothing; the 4 commands still answer as before.
- [ ] **Step 2–4:** RED, implement, `pytest -q` green. **Step 5: Commit** `Telegram: messages become remote commands`.

### Task 3: The laptop

**Files:**
- Modify: `app/src-tauri/src/settings.rs` (`remote_file_name(debug)`, load/save a bool), `app/src-tauri/src/lib.rs` (`get_remote`, `set_remote(on)` commands; tray `CheckMenuItem` "Remote mode"; keep-awake; emit `remote-changed` to both windows), `app/src-tauri/Cargo.toml` (`Win32_System_Power` feature), `build.rs`, `capabilities/*.json`, grants test
- Modify: `app/src/views/Bar.tsx` (on start and on `remote-changed`: `POST /api/remote`; while on, `connectEvents` to `/api/events`; a `remote_command` for its device runs through `run` with note "From Telegram" and the bar shown), `app/src/lib/tauri.ts` if a listen helper is missing
- Test: Rust unit tests (`remote` file round trip, debug name), grants test, `app/src/views/Bar.test.tsx`

- [ ] **Step 1: Failing tests:** Rust: saved remote flag round-trips, default off, debug file name differs; grants include `get_remote`/`set_remote` for both windows. Bar: with remote on it posts `/api/remote {on: true}`; a `remote_command` for its device id runs `run_tool` and posts the outcome, showing "From Telegram"; one for another device id is ignored; with remote off no event stream is opened.
- [ ] **Step 2–4:** RED; implement; `cargo test --lib`, `cargo clippy --all-targets -- -D warnings`, `npm run verify` green.
- [ ] **Step 5: Commit** `Remote mode: the laptop switch, keep-awake and the bar runs Telegram commands`.

### Task 4: Settings, history, docs

**Files:**
- Modify: `app/src/components/DesktopAgent.tsx` (Remote mode switch row; in-app only; selected state visible in the dark theme), `app/src/components/CommandHistory.tsx` ("from Telegram"), tests, `deploy/README.md` (Using remote mode), `CLAUDE.md` (layout + roadmap)
- Test: `app/src/components/*.test.tsx` or `Settings.test.tsx`

- [ ] **Step 1: Failing tests:** the switch shows the saved state and calls `set_remote`; a Telegram row shows "from Telegram".
- [ ] **Step 2–4:** RED; implement; `npm run verify` green. **Step 5: Commit** `Settings: remote mode switch; history source; docs`.
