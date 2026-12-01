# M6 part 2a: Telegram chat and alerts: implementation plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A Telegram bot paired to the owner's one chat answers four fixed commands and sends urgent-email and deadline alerts.

**Architecture:** `notify.py` is a small stdlib client for the Bot API plus a safe HTML renderer. `engine/telegram_bot.py` holds pairing, the command replies and the long-polling thread (started next to the API server). `engine/telegram_alerts.py` is a scheduler job that picks what to alert and records what was sent. Settings gets Pair/Unpair.

**Tech Stack:** Python stdlib (`urllib.request`, `json`, `html`), FastAPI, SQLite; React for Settings.

**Spec:** `docs/superpowers/specs/2026-12-01-m6b-telegram-chat-design.md`

## Global Constraints

- HTTPS to `https://api.telegram.org/bot<token>/<method>` only; no new dependency. Calls: `getUpdates` (`allowed_updates=["message","callback_query"]`, `timeout` 50 s), `sendMessage` (`parse_mode="HTML"`, `link_preview_options={"is_disabled": true}`), `setMyCommands`, `answerCallbackQuery`.
- Token: vault kind `telegram`, keyring entry `telegram-bot-token`, shape `\d{6,12}:[A-Za-z0-9_-]{35}`, `shows_ending=False`. `redact()` also hides `\d{6,12}:[A-Za-z0-9_-]{30,}`. No URL, exception text from urllib, or token ever reaches a log or an API response.
- Pairing code: 6 digits, valid 10 minutes, one at a time, 5 wrong tries cancel it; stored hashed in `state` like `engine/devices.py`. State keys: `telegram_code_hash`, `telegram_code_expires_at`, `telegram_code_tries`, `telegram_chat_id`, `telegram_offset`, `telegram_blocked`.
- After pairing, updates whose `chat.id` is not `telegram_chat_id` are dropped without a reply. Before pairing, only `/start <code>` is answered (one generic reply for wrong/expired/no code).
- Replies and alerts: every text through `html.escape`; links only `http(s)`, with a host, ≤ 500 chars, host shown as punycode; messages split between items under 3,800 UTF-16 units. Emails show sender name and subject only.
- Alerts: urgent emails (`URGENT_SQL` in `engine/api_emails.py`) always, grouped per run; deadlines when `deadline` is today, +1 or +2 days (HCMC local date) for open items that are starred or score ≥ `cfg.dashboard.for_you_min_score`, held during 23:00–07:00 local. Job every 5 minutes. Recorded in `telegram_alerts` only after Telegram accepts the message.
- The bot never calls the AI. Commands are an exact-match table.
- Commit trailer: `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.

## Review Focus

1. A message from a second chat after pairing (or a group the bot was added to) gets no reply and changes nothing.
2. The token never appears in logs, problems or API output, including on `HTTPError`/`URLError`.
3. An email subject with `<a href=...>`, `&`, or a bare domain renders as plain escaped text, with no link and no preview.
4. Telegram down or 429 during alerts: nothing is marked sent, the next run sends it once, never twice.
5. A restart in the middle neither replays old commands (offset stored) nor re-sends alerts.

---

### Task 1: The Bot API client and the safe renderer

**Files:**
- Create: `src/assistant/notify.py`
- Modify: `src/assistant/vault.py` (kind `telegram`, redaction)
- Test: `tests/test_notify.py`, `tests/test_vault.py` (one case)

**Interfaces:**
- Produces: `class TelegramError(Exception)` with `.kind: Literal["network", "blocked", "bad_request", "rate_limited", "bad_token"]`, `.retry_after: int | None`, message never containing the token or URL.
- `call(token: str, method: str, params: dict, *, timeout: float = 15, opener=urllib.request.urlopen) -> dict` (returns `result`).
- `send(token, chat_id: int, html_text: str, *, buttons: list[str] | None = None, opener=...) -> None`: HTML first; `bad_request` → resend once as plain text (tags stripped, entities unescaped); `rate_limited` → sleep `retry_after` (≤ 30 s) once, then raise.
- `esc(text) -> str`, `link(url: str, label: str) -> str` (escaped label only when the URL is unsafe), `split(items: list[str], header: str = "") -> list[str]` (UTF-16 count).

- [ ] **Step 1: Failing tests:** `call` builds the URL and JSON body; HTTP 403 → `blocked`, 429 with `parameters.retry_after` → `rate_limited`, 401/404 → `bad_token`, `URLError` → `network`, and `str(err)` never contains the token; `send` falls back to plain text on 400; `esc("<a href=x>&")`; `link("javascript:x", "t")` → `"t"`; `link("https://xn--80ak6aa92e.com/a", ...)` keeps punycode host; a 501-char URL dropped; `split` of Vietnamese + emoji items stays ≤ 3,800 UTF-16 units and never splits an item; vault accepts a well-shaped token, refuses `sk-ant-…`; `redact("123456789:AA" + "x"*33)` hides it.
- [ ] **Step 2: Run** `pytest tests/test_notify.py tests/test_vault.py -q` → FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** `pytest -q` → pass (known `test_parser` failure aside).
- [ ] **Step 5: Commit** `Telegram: Bot API client and safe renderer`.

### Task 2: Pairing, commands and the polling thread

**Files:**
- Create: `src/assistant/engine/telegram_bot.py`, `src/assistant/engine/api_telegram.py`
- Modify: `src/assistant/engine/api.py` (router), `src/assistant/engine/api_overview.py` (`TelegramConnection` gains `blocked: bool`, `token_saved: bool`), `src/assistant/engine/runtime.py` (start/stop the thread next to `ApiServer`, not in `--dev`), `app/src/api/openapi.json` + `schema.d.ts` (`assistant api-schema`, then `npx openapi-typescript`)
- Test: `tests/test_telegram_bot.py`, `tests/test_api_telegram.py`

**Interfaces:**
- Consumes: Task 1 `call`, `send`, `esc`, `link`, `split`, `TelegramError`.
- `new_code(store, now_utc) -> str`; `handle(update: dict, store: Store, ctx: ApiContext, reply: Callable[[int, str, list[str] | None], None], now_utc) -> None`: pairing and commands; `/today` builds from `api_overview.today(None, ctx, store)`; `/deadlines` open items with a deadline in the next 7 days; `/urgent` urgent emails (sender name, subject); `/status` last good sync, `ctx.bus.problems()` names, month spend vs cap. Buttons: the four commands. Free text → "Try /today, /deadlines, /urgent or /status."
- `class TelegramBot(threading.Thread)`: own `Store(cfg.db_path)`; loop `getUpdates(offset=state+1)`, `handle` each, store offset after each update; back-off 5 s doubling to 300 s on `network`, reported via `ctx.bus.report("telegram", "unreachable")` and cleared on success; `blocked` sets `telegram_blocked`; `bad_token` reports and waits 300 s. Calls `setMyCommands` once at start. Stops on `ctx.stop`.
- API: `POST /api/telegram/pair` → `{code: str, expires_at: str}` (409 when no token is saved); `POST /api/telegram/unpair` → `{ok: true}` (clears chat id and blocked). Owner devices only (`Authorized`).

- [ ] **Step 1: Failing tests:** `/start <right code>` stores chat id and replies; wrong code → generic reply, 5th wrong kills the code; expired code; after pairing a second chat id gets no reply and state unchanged; a callback query from the paired chat runs its command and is answered; `/today` reply contains an escaped title from a seeded opportunity; `/urgent` shows sender and subject, never the excerpt; free text gets the hint; offset is stored so a second run skips handled updates; API pair returns a 6-digit code, unpair clears; settings shows `blocked`.
- [ ] **Step 2: Run** `pytest tests/test_telegram_bot.py tests/test_api_telegram.py -q` → FAIL.
- [ ] **Step 3: Implement.** Regenerate the API contract.
- [ ] **Step 4: Run** `pytest -q` and `cd app && npm run check:api` → pass.
- [ ] **Step 5: Commit** `Telegram: pairing, fixed commands, polling thread`.

### Task 3: Alerts

**Files:**
- Create: `src/assistant/engine/telegram_alerts.py`
- Modify: `src/assistant/store.py` (`_v12_telegram_alerts`: `telegram_alerts(kind TEXT CHECK(kind IN ('email','deadline')), ref TEXT, sent_at TEXT, PRIMARY KEY(kind, ref))`), `src/assistant/engine/runtime.py` (job `telegram_alerts`, every 5 minutes, not in `--dev`)
- Test: `tests/test_telegram_alerts.py`, migration case in `tests/test_store.py`

**Interfaces:**
- Consumes: Task 1 `send`, `split`, `esc`; Task 2 state keys.
- `pending(store, cfg, now_utc) -> tuple[list[Row], list[Row]]` (urgent emails, due deadlines not yet in `telegram_alerts`; deadlines empty during quiet hours); `AlertJob(store, cfg, bus, say, token_loader=lambda: load("telegram"), sender=send)`, callable `(now) -> None`: no token, not paired or blocked → nothing; one message for the emails, one for the deadlines; rows recorded in the same transaction only after `send` returns.

- [ ] **Step 1: Failing tests:** an urgent email alerts once across two runs; a non-urgent or grey one never; deadline today/+2 alerts, +3 doesn't; unstarred low score doesn't; 23:30 local holds deadlines but not emails, 07:00 sends them; `send` raising `network` records nothing and the next run sends once; `blocked` sets the state and stops; not paired → `send` never called; migration v12 creates the table.
- [ ] **Step 2: Run** `pytest tests/test_telegram_alerts.py tests/test_store.py -q` → FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** `pytest -q` → pass.
- [ ] **Step 5: Commit** `Telegram: urgent-email and deadline alerts`.

### Task 4: Settings and docs

**Files:**
- Modify: `app/src/views/Settings.tsx` (Telegram row), `app/src/views/Settings.test.tsx`, `deploy/README.md` ("Setting up Telegram": BotFather `/newbot`, `sudo -u pocket … assistant set-key telegram`, restart, Pair in Settings), `CLAUDE.md` (layout lines, roadmap M6 part 2a)
- Test: `app/src/views/Settings.test.tsx`

**Interfaces:**
- Consumes: Task 2 settings fields and endpoints.
- Telegram row: no token → "Save the bot token on the VM (see deploy/README)"; token, not paired → Pair button; after Pair → the code, "send /start <code> to your bot", expiry time; paired → "Paired" + Unpair; blocked → "Press Start in Telegram" + Unpair. Selected/disabled states visible in the dark theme (UI rule).

- [ ] **Step 1: Failing tests:** each of the four states renders its text; Pair posts and shows the code; Unpair posts and refetches settings.
- [ ] **Step 2: Run** `npx vitest run src/views/Settings.test.tsx` → FAIL. **Step 3: Implement.** **Step 4: Run** `npm run verify` → pass.
- [ ] **Step 5: Commit** `Settings: pair Telegram; docs`.
