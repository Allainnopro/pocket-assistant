# M6 part 2c: presence routing and template reports: design (short)

Date: 2026-12-02. Follows 2a (Telegram chat and alerts) and 2b (remote mode). Settled in the Jarvis plan:
notifications follow presence (at a PC: there; otherwise Telegram; urgent: both), and reports (morning briefing,
evening wrap-up, weekly review). AI-written reports are M8; Claude Code task reports are M7.

## Intent

The owner gets told where they are: on the PC they're using, or on the phone when away. Three short reports
sum up the day and the week without opening the dashboard.

## Goals

- **Presence (my call):** each app reports, about once a minute, whether this machine had keyboard or mouse input in
  the last 5 minutes (Windows `GetLastInputInfo`: a time, never what was typed). The owner is "at a PC" when a
  device reported input within the last 5 minutes; that PC is the one with the latest input.
- **On-PC alert (owner's choice, 2026-12-02): the bar pops up** bottom-right with the line and hides after about
  8 s. It shows **without taking focus**, so typing elsewhere isn't interrupted. The M9 mascot's bubble replaces it.
- **Routing:**
  - urgent email → PC (if present) **and** Telegram;
  - deadline alert and reports → PC if present, otherwise Telegram.
  - Quiet hours 23:00–07:00 hold deadline alerts and reports, as today.
- **Reports (template, from the database):**
  - **Morning briefing, 07:30:** deadlines today to +2 days, new top picks since yesterday's briefing, urgent and
    needs-action emails.
  - **Evening wrap-up, 21:30:** what came in today (new opportunities, urgent emails), tomorrow's deadlines, today's
    AI spend.
  - **Weekly review, Sunday 20:00:** the week's new opportunities by kind, starred and applied, next week's
    deadlines, the week's spend against the cap.
  - On Telegram: the full report. On the PC: one line ("Morning briefing: 2 deadlines, 3 new picks") that opens the
    dashboard's Today when clicked.
  - Each report is sent once (recorded); a missed time (engine down) is sent at the next check if still the same
    day (week for the weekly), and skipped otherwise.

## Non-goals

- AI-written wording (M8), the mascot (M9), Claude Code reports (M7).
- Changing report times from the dashboard (fixed times in this part; a config key later if wanted).

## Approaches

- **Presence by input idle time (chosen):** reflects the owner actually being there; cheap, no permissions.
- By the dashboard window being open or focused: misses an owner working in other apps.
- By the device being online (Tailscale): a PC left on while the owner is away still counts as "there".

## Design

- **Laptop:**
  - a Tauri command `idle_seconds` (GetLastInputInfo); the bar posts `POST /api/presence {active}` every 60 s;
  - a new `show_bar_quietly` that shows and positions the bar without `set_focus`;
  - the bar listens for `pc_alert` events for its own device and shows the line, with an "Open" action to Today
    for reports.
- **Engine:**
  - migration v14: `devices.active_at`;
  - `presence.at_pc(db, now) -> device | None`;
  - `deliver(db, bus, kind, pc_line, telegram_html, urgent)` publishes a `pc_alert` event and/or sends Telegram by
    the rules above. The alert job uses it;
  - a `reports` job every 5 minutes builds and delivers due reports, recorded in a `reports_sent(kind, period)`
    table so each goes once.

## Left to the builder

- Report wording and layout; how many items each section shows.
