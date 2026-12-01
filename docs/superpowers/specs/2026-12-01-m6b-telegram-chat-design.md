# M6 part 2a: Telegram chat and alerts: design (short)

Date: 2026-12-01. Follows M6 part 1 (`2026-11-30-m6a-desktop-agent-design.md`) and the Jarvis plan in `CLAUDE.md`.
Part 2 is split in three (owner, 2026-12-01): **2a chat and alerts (this)**, 2b remote mode (Telegram commands reach
the laptop), 2c presence routing and template reports.

## Intent

The owner can check on things from the phone and gets told about what matters without opening the dashboard.
2a also sets up the bot, the pairing and the sending rules that 2b and 2c build on.

## Goals

- A Telegram bot paired to the owner's one chat; every other chat is ignored.
- Fixed commands, also shown as tap buttons: `/today`, `/deadlines`, `/urgent`, `/status`. Replies are built by
  code from the database. Free text gets a short "try these" reply (2b turns it into laptop commands).
- Alerts:
  - **Urgent email:** one alert per email, sender and subject only, never the body. Several in one check are
    grouped into one message. Always sent at once (no quiet hours).
  - **Opportunity deadline:** one alert per opportunity when its deadline is within 2 days (today or the next two
    days, `deadline` is a date), for starred items and items scoring at least `for_you_min_score`. Quiet hours
    23:00–07:00 local: held until 07:00.
- Settings shows the connection and has Pair and Unpair.

## Non-goals

- AI answers to free questions (M8 "ask and answer"); any AI call from the bot.
- Laptop actions from Telegram (2b). Presence routing and reports (2c).
- Email bodies, excerpts or links from emails in Telegram.

## Approaches

- **A. A long-polling thread in the engine, stdlib HTTP (chosen).** The VM has no public address, so the engine
  asks Telegram (`getUpdates` with a long timeout). The Bot API is JSON over HTTPS; `youtube.py` already calls an
  API this way. No new dependency, fits the engine's threads and scheduler. We write four small calls.
- B. `python-telegram-bot` (Phase 1's choice): handles retries and parsing, but it is async-first and the engine is
  threaded, so it needs its own event loop; a large dependency for four calls.
- C. Webhook through Tailscale Funnel: instant, but gives the VM a public address, against the M5 rule.

## Design

- **Module `notify.py`** (not `telegram.py`, which would read as the library): the four calls (`getUpdates`,
  `sendMessage`, `setMyCommands`, `answerCallbackQuery`) with `urllib.request`, HTTPS to `api.telegram.org` only.
  `getUpdates` asks only for `message` and `callback_query` updates.
- **Token:** a new vault kind `telegram` (shape `<digits>:<35 chars>`), saved with `assistant set-key telegram`
  at the hidden prompt, like the other keys. It sits in the request URL, so: the redact filter learns its shape,
  errors never include the URL, and no HTTP library logs it.
- **Pairing:**
  1. Settings → Telegram → Pair: `POST /api/telegram/pair` returns a one-time code (valid 10 minutes, one at a time).
  2. The owner sends `/start <code>` to the bot.
  3. The engine stores that chat id (`telegram_chat_id`, already read by Settings) and confirms in the chat.
  - Wrong or expired codes get one generic reply; after 5 wrong codes the pairing is cancelled.
  - Once paired, updates from any other chat or user are dropped without a reply. Unpair
    (`POST /api/telegram/unpair`) clears the chat id.
- **Polling thread:** started with the engine when a token is saved. Long poll (about 50 s); network errors back
  off (5 s doubling to 5 min) and show as a problem on the dashboard's status line, like other sources. The update
  offset is stored, so a restart neither replays nor loses commands.
- **Replies:** HTML built by code: every text through `html.escape`, links only `http(s)` with a host and at most
  500 characters, hosts shown as punycode, link previews off (an email's sender would choose the preview).
  Messages are split between items under 3,800 UTF-16 units (Telegram's limit is 4,096).
  - `/today`: the same counts and top items as the dashboard's Today.
  - `/deadlines`: open opportunities with a deadline in the next 7 days, soonest first.
  - `/urgent`: urgent emails of the last days (the dashboard's urgent window), sender and subject only.
  - `/status`: last good sync, engine problems, spend this month against the cap.
- **Alerts:** a scheduler job every 5 minutes, after a sync can have landed. A `telegram_alerts` table (new
  migration) records each email or opportunity already alerted, so nothing is sent twice, and an alert is marked
  only after Telegram accepts it. Not paired or no token: the job does nothing.
- **Isolation:** the bot never calls the AI and never passes email text to anything that acts. Commands are a fixed
  table matched exactly; nothing in a message or an email can choose what code runs.
- **Errors:** 429 waits `retry_after` once; 400 with HTML falls back to plain text; 403 (the owner blocked the
  bot) stops alerts and shows "press Start in Telegram" in Settings.

## Left to the builder

- Reply wording and layout, button layout.
- Back-off numbers within the ranges above.
- Whether `/today` reuses the overview code directly or a shared query.
