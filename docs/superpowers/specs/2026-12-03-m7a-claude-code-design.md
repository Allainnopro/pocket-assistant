# M7 part a: start Claude Code from the bar: design (short)

Date: 2026-12-03. Settled in the Jarvis plan (M7): Claude Code runs on the owner's Pro/Max subscription, in a visible
terminal (never by typing into the desktop app); the request is rewritten into a clearer prompt and shown before
sending; task reports. M7 is split (owner, 2026-12-03): **7a from the bar (this)**, 7b from Telegram (permission
relay, folder restriction and deny rules for remote sessions).

## Facts this rests on (Claude Code docs, checked 2026-12-02)

- `claude "<prompt>"` starts an interactive session with that first message; the working directory is the process's.
- An `ANTHROPIC_API_KEY` (or `ANTHROPIC_AUTH_TOKEN`, `CLAUDE_CODE_OAUTH_TOKEN`) in the environment silently wins over
  the subscription login, so the launcher removes them.
- `--settings <file>` applies to one session only; a `Stop` hook receives `last_assistant_message`, `cwd`,
  `session_id` on stdin.
- The subscription login stays on the laptop; the engine only passes messages.

## Goals

- **Projects (owner's choice):** a list in Settings → Desktop agent → Claude Code projects, per machine
  (`projects.json` beside `hotkey.json`): a name (the folder's name by default) and an existing local folder. Only
  these can be used.
- **Command:**
  - "claude: add a dark mode toggle in pocket-assistant" (or similar wording) becomes the new tool
    `claude_code {project, prompt}` in the same AI step, with `prompt` rewritten clearer. The bar sends its project
    names with each command, so the AI can only pick one of them.
  - It is a change-tier tool: the confirm shows the folder and the full rewritten prompt; Enter starts, Esc cancels.
- **Start:**
  - the app runs `claude "<prompt>" --settings <session file>` in a new console window (Windows Terminal when it is
    the default terminal), with the project folder as working directory and the three auth variables removed;
  - the session file holds only the `Stop` hook in 7a (the deny rules arrive with 7b, for remote sessions).
- **Awake:** the laptop stays awake while any session the app started is still running (it holds the process).
- **Report:**
  - the `Stop` hook runs the app in hook mode (`pocket-assistant.exe --hook stop`), which posts the project name and
    Claude's last message to the engine (`POST /api/claude/report`, the device key);
  - the engine delivers it by presence: the bar line "Claude finished in <project>: <first line>" at the PC,
    otherwise Telegram with the message (escaped, capped at about 1,500 characters).
- **Not installed:** without the `claude` program the bar says so, with the install hint.

## Non-goals

- Telegram-started sessions, permission relay, deny rules, folder restriction for remote use (7b).
- Typing into or driving the Claude desktop app; resuming old sessions; choosing models.

## Approaches

- **A. The app spawns `claude` itself in a new console and watches the process (chosen):** visible, the app knows
  when it ends (keep-awake), no shell string is built from model text (arguments are passed as a list).
- B. `wt.exe` with a command line: Windows Terminal opens it, but `wt` returns at once, so the app can't tell when the
  session ends; the prompt would travel inside a command line string.
- C. Headless `claude -p`: no visible terminal, against the plan.

## Design notes

- **Rust:** `projects.json` load/save, `get_projects`/`set_projects` commands (dashboard and bar); `claude_code` in
  `run_tool` and `preview_tool` (project must be in the list, folder must exist, prompt ≤ 4,000 chars, no
  control characters); `CREATE_NEW_CONSOLE` spawn; keep-awake while any child runs.
- **Hook mode:** `main` checks `--hook stop` before starting Tauri: read stdin JSON, load the saved engine address
  and key, POST, exit 0 whatever happens (a report must never block Claude Code). This adds the app's first HTTP
  client library (to be checked against current docs when planning).
- **Engine:** `claude_code` in the tool table; `/api/commands` accepts optional `projects: list[str]` (≤ 30 names,
  ≤ 40 chars); `POST /api/claude/report {project, message}` → `deliver`.

## Left to the builder

- The exact wording in the prompt for the AI's rewrite; the report layout.
