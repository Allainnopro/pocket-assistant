# M7 part a: start Claude Code from the bar: implementation plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** "claude: <task> in <project>" in the bar becomes a confirmed, clearer prompt that starts `claude` in a visible terminal in that project; each reply's end is reported by presence.

**Architecture:** The engine's command step gains a `claude_code {project, prompt}` tool, choosing only among project names the bar sends. Rust keeps the per-machine project list, previews and spawns `claude` in a new console with the auth variables removed and a one-session settings file whose `Stop` hook runs the app in hook mode, which posts Claude's last message to the engine for delivery.

**Tech Stack:** Python/FastAPI, Rust/Tauri 2 (`ureq =3.5.2`, new), React.

**Spec:** `docs/superpowers/specs/2026-12-03-m7a-claude-code-design.md`

## Global Constraints

- Projects: `projects.json` (`projects-dev.json` in debug) beside `hotkey.json`: `[{name, path}]`, ≤ 30, name `^[A-Za-z0-9._-]{1,40}$` unique (case-insensitive), path an existing local disk folder (same `is_disk_path` rule as `open_folder`).
- `claude_code` is change tier. `prompt` ≤ 4,000 chars, no control characters except newline and tab. The model never supplies a path: Rust maps the name.
- Spawn: `claude` resolved on PATH (`claude.exe`), args `[prompt, "--settings", <file>]` as a list (no shell), `current_dir` = the project folder, `CREATE_NEW_CONSOLE`, env without `ANTHROPIC_API_KEY`, `ANTHROPIC_AUTH_TOKEN`, `CLAUDE_CODE_OAUTH_TOKEN`. Not found → "Claude Code isn't installed: see deploy/README.md".
- Session settings file `%APPDATA%\PocketAssistant\claude-session.json`: `{"hooks": {"Stop": [{"hooks": [{"type": "command", "command": "\"<exe>\" --hook stop"}]}]}}`.
- Hook mode: `--hook stop` handled before Tauri starts; reads stdin JSON (`cwd`, `last_assistant_message`), maps `cwd` to a project name (or the folder's name), posts `{project, message}` (message ≤ 8,000 chars) to `POST /api/claude/report` with the saved key; always exits 0 within 10 s.
- Engine report: `deliver(pc_line="Claude finished in <project>: <first line>", telegram_html=<b>Claude finished in project</b> + esc(message capped at 1,500), urgent=False)`.
- Keep-awake while any spawned session runs (main-thread rule as in remote mode: use a counter updated on the main thread via `run_on_main_thread`).
- New Tauri commands (`get_projects`, `set_projects`): build.rs, both capabilities, grants test.
- Commit trailer: `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.

## Review Focus

1. A prompt containing quotes, `&`, `|`, `%VAR%` or newlines reaches Claude Code exactly, never interpreted by a shell.
2. The model naming a project not in the list, or a path, is refused before anything starts.
3. An `ANTHROPIC_API_KEY` set in the user's environment does not reach the session.
4. The engine down or slow: the Stop hook exits promptly and Claude Code carries on.
5. Two sessions running, one closes: the laptop stays awake until the last one ends.

---

### Task 1: The engine

**Files:**
- Modify: `src/assistant/commands.py` (`ClaudeArgs {project, prompt}` tier change; `command_request(text, model, projects=())` lists the names in the system prompt or says none are set up), `src/assistant/engine/api_commands.py` (`CommandIn.projects`), `src/assistant/engine/api_remote.py` or a new `api_claude.py` (`POST /api/claude/report`)
- Regenerate the API contract.
- Test: `tests/test_commands.py`, `tests/test_api_commands.py`, `tests/test_api_claude.py`

- [ ] **Step 1: Failing tests:** `claude_code` parses with tier change; a project not in the given names is refused (no tool, reason names the projects); no projects → the prompt says none are set up; prompt over 4,000 → ValueError; `/api/commands` passes `projects` to the request; the report endpoint delivers by presence (PC line with the first line, Telegram HTML escaped and capped), 403 for the owner login, 422 for an over-long message.
- [ ] **Step 2–4:** RED; implement; `pytest -q` and `npm run check:api` green.
- [ ] **Step 5: Commit** `Claude Code: the engine picks a project and rewrites the prompt; reports by presence`.

### Task 2: The laptop

**Files:**
- Create: `app/src-tauri/src/claude.rs` (project list load/save/validate; `session_settings(exe) -> String`; `spawn(project, prompt)`; `hook_stop(stdin) -> Option<(project, message)>` pure; the POST)
- Modify: `app/src-tauri/src/tools.rs` (`claude_code` in `run_tool`/`preview_tool`), `app/src-tauri/src/lib.rs` (hook mode before Tauri; `get_projects`/`set_projects`; keep-awake counter), `Cargo.toml` (`ureq = "=3.5.2"` with only the features needed: json + rustls or native-tls, checked against its docs), build.rs, capabilities, grants test
- Test: Rust unit tests

- [ ] **Step 1: Failing tests:** project validation (bad name, duplicate, missing folder, UNC path refused); the session settings JSON has the Stop hook with the quoted exe; the spawn's argument list keeps a prompt with `"`, `&`, `|`, `%PATH%`, newlines as one argument, and the env removes the three variables (test a pure `command_for(...) -> (program, args, cwd, removed_env)`); `preview_tool claude_code` shows folder and prompt, refuses an unknown project or a control character; `hook_stop` maps `cwd` to a project name and caps the message; grants include the new commands.
- [ ] **Step 2–4:** RED; implement; `cargo test --lib`, clippy green.
- [ ] **Step 5: Commit** `Claude Code: start a session in a visible terminal; report each reply`.

### Task 3: The bar and Settings

**Files:**
- Modify: `app/src/views/Bar.tsx` (send `projects` names with each command), `app/src/components/DesktopAgent.tsx` (Claude Code projects: list, add by path, remove; errors shown), tests
- Test: `app/src/views/Bar.test.tsx`, `app/src/views/Settings.test.tsx`

- [ ] **Step 1: Failing tests:** the bar posts `projects: ["pocket-assistant"]` from `get_projects`; a `claude_code` proposal goes through the confirm (preview text shown) and runs on Enter; Settings lists projects, adds one (calls `set_projects`), shows a refusal, removes one.
- [ ] **Step 2–4:** RED; implement; `npm run verify` green.
- [ ] **Step 5: Commit** `Bar and Settings: Claude Code projects`.

### Task 4: Docs

**Files:** `deploy/README.md` (install Claude Code CLI with the official Windows installer, checked against the docs; `claude` once to sign in with the subscription; `/status` shows the subscription; add projects in Settings; try it), `CLAUDE.md` (layout, roadmap).

- [ ] **Step 1:** Write; **Step 2:** suites green; **Step 3: Commit** `Docs: Claude Code from the bar`.
