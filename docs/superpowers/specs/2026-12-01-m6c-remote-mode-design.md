# M6 part 2b: remote mode: design (short)

Date: 2026-12-01. Follows 2a (`2026-12-01-m6b-telegram-chat-design.md`) and the desktop agent
(`2026-11-30-m6a-desktop-agent-design.md`). Approved by the owner 2026-12-01.

## Intent

From the phone, a normal message to the bot ("play Skyfall on Spotify", "open Downloads") runs on the laptop, the
same way the hotkey bar would, but only while remote mode is switched on at that laptop.

## Goals (settled in the Jarvis plan unless marked)

- Remote mode is switched on and off on the machine itself: a tray tick and the same switch in Settings, stored
  per machine.
- Remote scope: harmless tools only. Change-tier tools get "that needs a confirm at the laptop"; Claude Code is M7.
- Every remote action shows on the laptop: the bar appears with "From Telegram · <result>".
- The laptop stays awake only while remote mode is on (the screen may still turn off).
- The result goes back to the Telegram chat; a command no machine takes within 60 s expires and says so.
- Target (owner's call, 2026-12-01): the machine in remote mode; with two, the one seen most recently;
  "… on <paired name>" picks one.

## Non-goals

- Change-tier tools from Telegram with a confirm button; screenshots; machines with remote mode off.

## Approaches

- **A. The engine pushes the command over the existing live event stream to the bar window (chosen):** instant,
  reuses `/api/events` and the bar's checks (the bar is the only window allowed to run tools).
- B. The laptop polls the engine every few seconds: simpler, slower, costs battery.
- C. A web client in the Rust app: a new dependency, and it would skip the bar's checks.

## Design

- **Engine:**
  - Migration v13: `devices.remote_on` (0/1) and `commands.source` (`bar` or `telegram`).
  - `POST /api/remote {on}` (devices only) sets the caller's flag and returns `{device_id}`.
  - Telegram free text goes through the same AI step as `/api/commands`. A harmless proposal is stored as
    `proposed` with the target's `device_id` and `source = telegram`, and published as a `remote_command` event
    `{id, device_id, tool, args, say}`. The bot answers "Sent to <name>", or why not (no machine in remote mode,
    change tier, nothing fits, AI offline).
  - The outcome endpoint sends a Telegram command's result to the chat.
  - A job every 30 s fails Telegram commands still `proposed` after 60 s ("no answer from <name>") and tells the
    chat; a late outcome is then refused (409) as today.
- **Laptop:**
  - `remote.json` beside `hotkey.json`.
  - The tray tick "Remote mode" and the Settings switch call one Tauri command; while on, Rust holds
    `SetThreadExecutionState(ES_CONTINUOUS | ES_SYSTEM_REQUIRED)`.
  - The bar posts `/api/remote` at start and on every change. While on, it listens to `/api/events` and runs each
    `remote_command` for its own `device_id`: the same `run` path as typed commands, the bar shown with the
    "From Telegram" note, then the outcome posted.
- **History:** Settings marks Telegram commands ("from Telegram").
- **Safety:** remote mode is off by default and only the machine can turn it on; the tier comes from the engine's
  table and Rust re-checks the arguments; the bot only accepts the paired chat; no email text is involved.

## Left to the builder

- Wording, and how the bar shows the note.
