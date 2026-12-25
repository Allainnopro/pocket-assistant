# CLAUDE.md: Pocket Assistant

Project memory for Claude Code. Read this before every task.

## What this is
A single-user personal assistant. The engine runs on a Google Cloud VM (reached only over Tailscale); Allain's PC and laptop are viewers (the Tauri app):
1. **Opportunity Radar**: finds and ranks hackathons, ideathons, competitions, jobs, internships.
2. **Inbox Butler**: triages Gmail, including university Outlook mail auto-forwarded to Gmail.
3. **Companion**: an original tsundere chibi on the desktop (Tauri 2), plus a Telegram bot for the phone. Text only, no voice.

Budget: LLM soft cap $10/month and $1.50/day in config.toml; the hard backstop is the Anthropic Console workspace limit (set it to $15). Owner is a solo developer and AI student.

**The goal is bigger than email.** The owner wants a Jarvis-like all-rounder assistant: laptop control, driving Claude Code, Telegram remote control, a living desktop mascot, and 24/7 background work. Email and the opportunity radar are only the first part. Read "The Jarvis plan" below before planning any milestone, and keep each milestone pointed at it.

## The Jarvis plan (settled with the owner 2026-11-26; do not drop these)
- **M6 Telegram + desktop agent.**
  - Two-way Telegram, locked to the owner's account.
  - Remote mode is switched on and off per machine, on the machine itself.
  - Remote scope is Claude Code plus harmless actions; destructive actions stay laptop-only.
  - Every remote action is shown on the laptop, and Telegram messages hide sensitive email content.
  - The laptop stays awake only while remote mode or a Claude Code session is active.
  - Desktop agent: a global hotkey command bar, plus click-the-mascot chat.
  - Direct Windows tools come first (open apps, folders, URLs, YouTube, search, arrange windows). Screenshot computer use runs only on explicit request, with a daily cap.
  - Confirmations are tiered: harmless actions run instantly, changes ask first, and destructive actions always need an explicit confirm.
  - Notifications follow presence: the mascot if the owner is at a PC, otherwise Telegram; urgent items go to both.
  - Reports: morning briefing, evening wrap-up, Claude Code task reports, weekly review.
- **M7 Claude Code.**
  - It runs on the owner's Pro/Max subscription, not the API key.
  - Jarvis drives Claude Code CLI sessions in a visible terminal, never by typing into the desktop app.
  - It rewrites the request into a clearer prompt and shows it before sending.
  - Permission requests are relayed to Telegram.
  - Sessions started remotely are restricted to the project folder, with deny rules for delete, install, registry and network upload.
- **M8 Mail writes + briefings.**
  - Narrow IMAP writes, through a second allow-list: add and remove only our ten Jarvis/ labels and archive (remove the Inbox label). These are live (8a) and have replaced the read-only hard rule. APPEND of drafts is future work (8d). Never delete, expunge or send; `smtplib` stays banned.
  - Calendar through a user-owned Apps Script web app, called with a shared secret.
  - AI-written briefings, event lines, mascot chat and reply drafts.
  - Caps: soft $10/month, hard $15 in the Console, $1.50/day.
  - The email-reading agent is fully isolated from laptop control, Claude Code and remote commands.
- **M9 Mascot.**
  - An original tsundere character, from a bought pre-made Live2D model. A spike in the Tauri transparent window comes first, with sprites as the fallback.
  - She glides with a bounce along the taskbar, follows the most recently used machine, and stays on top but goes quiet in fullscreen and during screen sharing.
  - Tsundere strength drops as urgency rises: plain facts first for urgent items.
  - English with a light anime flavour, without Vietnamese words.
  - Idle lines are pre-written; Claude writes her lines only for real events.
  - Urgent and important items, reminders and Claude Code requests always get a bubble. Idle chatter is capped at about 3 a day.
- **UI rule (all milestones):** a selected option must look clearly selected, including when disabled in the dark theme.
- **Out of v1:** reading chat apps, phone notifications, news, and voice (voice is v2).
- **Done 2026-11-30:** the "universal profile" (several levels, interest catalogue, 19 formats, several homes from a GeoNames place list; places stored as facts and judged against homes at scoring time), merged in PR #10 and live on the VM. Spec: `docs/superpowers/specs/2026-11-30-universal-profile-design.md`.
- **Done 2026-12-01:** app commands limited to their windows (AppManifest) and a CSP (PR #16); command-bar platforms (PR #15).
- **Done 2026-12-01:** M6 part 2a Telegram chat and alerts (PR #17), Spotify autoplay (PRs #18–#20).
- **Done 2026-12-02:** M6 part 2b remote mode (PR #22, spec `docs/superpowers/specs/2026-12-01-m6c-remote-mode-design.md`); 2c presence routing and template reports (spec `docs/superpowers/specs/2026-12-02-m6d-presence-reports-design.md`).
- **M7 split (owner, 2026-12-03):** 7a start Claude Code from the bar (spec `docs/superpowers/specs/2026-12-03-m7a-claude-code-design.md`), 7b from Telegram (permission relay, folder restriction, deny rules).
- **M8 split (2026-12-25):** 8a labels and archiving (spec `docs/superpowers/specs/2026-12-25-m8a-gmail-labels-design.md`), 8b AI-written briefings and the higher caps, 8c calendar through Apps Script, 8d reply drafts.
- **Done 2026-12-25:** M8 part a, labels and archiving, merged in PR #27 and live on the VM.
- **Next up:** M8 part b, AI-written briefings (spec `docs/superpowers/specs/2026-12-25-m8b-ai-briefings-design.md`). M7 part b is on hold since 2026-12-25: the owner is first trying Claude's own Remote Control from the phone. The M5 live checks are skipped for now by the owner's choice.

## How to work with the owner
- Explain every non-trivial change like a senior engineer teaching a student: what it does, why this design, what the tradeoff is. Keep it simple.
- Fix files directly rather than describing fixes.
- Verify library APIs and versions against current docs before using them; don't rely on memory for fast-moving packages (Tauri, Anthropic SDK, Telegram libs).
- Small, reviewable steps. Run tests after each step and show the result.

## Architecture (layers, each replaceable)
```
Collectors (scheduled) -> Brain pipeline -> Memory (SQLite) -> Faces (chibi, Telegram, daily digest)
```
- Brain pipeline: 1 rule pre-filter (free) -> 2 extract to JSON (cheap model) -> 3 dedupe -> 4 score vs profile -> 5 daily digest (stronger model).
- Python core: FastAPI + APScheduler (Phase 1+). n8n only if connectors get painful.
- `MailItem` (src/assistant/models.py) is the shape every layer speaks. Collectors convert raw formats once, at the edge.

## Layout
```
src/assistant/  models.py config.py gmail_imap.py gmail_message.py parser.py store.py cli.py
                commands.py (bar command to tool call) youtube.py (video search) engine/api_commands.py (command endpoints)
                platforms.json (where play/search go; shared with tools.rs and patterns.ts)
                notify.py (Telegram Bot API client, safe HTML) engine/telegram_bot.py (pairing, commands, polling)
                engine/telegram_alerts.py (urgent-email and deadline alerts)
                spotify.py (Spotify sign-in, find, play) engine/api_spotify.py (play endpoint, sign-in state)
                engine/remote.py (remote mode: target, queue, expiry) engine/api_remote.py (a device's remote flag)
                engine/presence.py (where the owner is; deliver by presence) engine/reports.py (briefings: facts, sending)
                engine/api_claude.py (Claude Code reports) engine/labels.py (Jarvis/ labels on sorted mail)
app/            the dashboard (React + Vite); app/src-tauri/ the desktop app (Tauri 2: tray, connects to the engine)
                app/src-tauri/src/tools.rs (the laptop tools and their confirms), settings.rs (per-machine hotkey)
                claude.rs (projects root and its folders, start in a console, Stop-hook report), autostart.rs (startup task)
app/src/        views/Bar.tsx (the hotkey command bar), lib/patterns.ts (offline command patterns)
                components/Shell.tsx (grouped sidebar: Inbox, Agent; Settings gear), views/Projects.tsx, views/Commands.tsx
                components/ClearJunk.tsx (Emails, Other tab: archive the ticked junk)
app/src/data/   bundled level, interest and place lists
scripts/build_places.py   rebuilds places.json from GeoNames (raw downloads in git-ignored scripts/.geonames/)
src/assistant/briefing.py   a briefing as saved, and the one AI call that writes its words
src/assistant/tsundere.md   character card (system prompt for briefings, later chat)
tests/                  offline tests, no network or account needed
```

## Commands
```
pip install -e ".[dev]"
pytest
assistant auth | sync --days 7 | list [--source X] | stats
```

## Hard rules (do not break)
- **Mail is read-only except two label changes, enforced in our code.** The owner chose an App Password over OAuth on 2026-11-03 to end the weekly sign-in, so Google no longer enforces read-only: the password has full mailbox access, and our code is the only limit. Only `gmail_imap` touches IMAP, through a command allow-list, and reads with `BODY.PEEK`. The mail check's `Mailbox` can only read, in a folder opened read-only. `gmail_imap.LabelWriter` may also send the changes in its exact list, `LABEL_CHANGES`: add or remove one of our ten `Jarvis/` labels, or remove `\Inbox` (archive). Archiving happens only through `POST /api/emails/archive`, after the owner's tap in the app, never from a bar command, Telegram command or job. The code never deletes, expunges or sends mail, never changes flags, and never imports `smtplib`. Any future action (calendar insert, draft reply) requires an explicit user click.
- **Prompt injection.** Email content is untrusted data. Wrap it as data in prompts; LLM outputs are JSON validated against a schema; no email text can trigger an action.
- **Secrets.** Tokens and the Gmail App Password in Windows Credential Manager via `keyring` on the computers, and in a `0600` `secrets.json` next to the database on the VM. Never write tokens, `credentials.json`, `config.toml`, `.env`, or `*.db` to git.
- **Privacy.** University mail contains other students' data. Store extracted fields + short snippets; purge `body_text` after extraction.
- **No scraping logged-in personal accounts** (Facebook, Instagram, LinkedIn). Platforms reach us through their email alerts. Threads only via its official API.
- **Cost.** Log every LLM call (model, tokens, cost) to SQLite. A monthly cap in config stops non-essential calls.
- **Companion is an original character.** No existing anime characters, no cloned voices.
- Keep `parser.py` pure (no network/DB) so it stays unit-testable.

## Roadmap
- [x] **M1: Engine.** Gmail over IMAP, parsing, extraction, ranking, SQLite, the always-on engine.
- [x] **M2: API.** Local API, paired devices over Tailscale, live events.
- [x] **M3: Dashboard.** React dashboard: Today, Opportunities, Emails, Reports, Settings.
- [x] **M4: Desktop app.** Tauri 2 tray app around the dashboard.
- [ ] **M5: Cloud engine** (code done; live move done 2026-11-28, issue #6; a few live checks still to record). The profile form (PR #9) follows it. The engine on a free Google Cloud VM; the PC and laptop are viewers (Connect screen, offline banner, profile editor in Settings); nightly backups downloaded by the keeper PC. Spec: `docs/superpowers/specs/2026-11-26-m5-cloud-engine-design.md`.
- [x] **M6: Telegram + desktop agent.** Part 1, the desktop agent (hotkey command bar, direct Windows tools, YouTube), is done: merged in PR #13 and live on the VM (2026-12-01). Spec: `docs/superpowers/specs/2026-11-30-m6a-desktop-agent-design.md`. Part 2 is done too, merged and live: 2a Telegram chat and alerts (PR #17, spec `docs/superpowers/specs/2026-12-01-m6b-telegram-chat-design.md`), 2b remote mode (PR #22), 2c presence routing and reports (PR #23).
- [ ] **M7: Claude Code.** Driving Claude Code, relaying its permission requests, remote mode. Part a (start Claude Code from the bar) is merged (PR #25) and live. Part b (from Telegram) is on hold since 2026-12-25.
- [ ] **M8: Mail writes + briefings.** Narrow Gmail writes (own labels, archive, drafts), calendar through Apps Script, AI briefings and drafts. 8a (labels and archiving) is merged (PR #27) and live; 8b (AI-written briefings) is built, not merged; 8c and 8d are not done.
- [ ] **M9: Mascot.** Live2D mascot (spike first; pixi-live2d-display needs PIXI v6) and chat.
- [ ] **M10: Installer.**

Each milestone gets its own spec.

## Design doc
Full technical design: https://claude.ai/code/artifact/6c471f65-33d2-4607-bb71-4f966ea3de60
