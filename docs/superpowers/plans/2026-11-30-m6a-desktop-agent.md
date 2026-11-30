# M6 Part 1: Desktop Agent Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A global hotkey opens a command bar bottom-right; the owner types a request in plain English; the engine on the VM turns it into one validated tool call; the laptop runs it (harmless at once, changes after a confirm).

**Architecture:** Engine: a pure `commands.py` (tool table, schema, prompt, validation), a `youtube.py` lookup, a `commands` table and `api_commands.py` routes, all AI through the existing `call_logged` path. Tauri: a hidden second window (`bar`) shown by `tauri-plugin-global-shortcut`, and a Rust `tools` module that runs each tool with strict argument checks. Dashboard: a `/bar` route, offline patterns, Settings (hotkey, apps refresh) and a history list.

**Tech Stack:** Python 3.12, FastAPI, SQLite, pydantic, stdlib `urllib` · Tauri 2 (Rust), `windows` crate for Win32 · React 19, TypeScript, Vitest.

**Spec:** `docs/superpowers/specs/2026-11-30-m6a-desktop-agent-design.md` (§12 settles the builder questions and overrides earlier wording).

## Global Constraints

- Tool names, tiers and args exactly as spec §4: `play_youtube` (harmless, `query` ≤ 200), `open_website` (harmless, `url` http/https; bare domain → `https://`), `web_search` (harmless, `query`), `open_app` (harmless, `name`), `open_folder` (harmless, `folder`), `find_file` (harmless, `query`), `media` (harmless, `action` ∈ play_pause, next, previous, volume_up, volume_down, mute), `arrange_windows` (change, `left`+`right` or `minimise_all: true`), `close_app` (change, `name`).
- One tool per command. The model sees only the owner's text and the tool table. Its reply is one JSON object `{tool, args, say}` or `{tool: null, say}`, validated on the engine and again in Rust.
- Command text ≤ 500 chars. AI timeout 10 s. Purpose `command`, non-essential. Any cap → `{offline: "capped"}`.
- YouTube: Data API `search.list`, `part=snippet`, `type=video`, `maxResults=1`, timeout 5 s, stdlib `urllib` (no new pip dependency). Key kind `youtube`: starts `AIza`, 39 chars. Missing key/quota/error → open `https://www.youtube.com/results?search_query=<q>` and say why.
- Rust never runs a shell string or an executable path from the model; URLs only http/https; folders only known folders or existing absolute directories; files only from the last `find_file` results; close = `WM_CLOSE`, never kill.
- Hotkey default `Ctrl+Alt+Space`, stored per machine in the tray app's settings file. Registration failure is shown in Settings, never silent.
- Bar: created hidden at start, shown + focused by the hotkey, hides on Esc, blur, or after a harmless run. Nothing runs without Enter.
- Command history kept 90 days.
- Verify Tauri plugin versions/APIs against current docs before adding (CLAUDE.md); pin exact versions like the existing `Cargo.toml` entries.
- UI rule: selected options look clearly selected, also when disabled in the dark theme; no `lamp` colour outside `lamp-allowlist.test.ts`.
- Commit messages end with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`. After API model changes: `assistant api-schema`, then `npm run gen:api` in `app/`.

## Review Focus

1. **Shell-looking input** ("open notepad & del C:\\x", "close `rm -rf`"): treated as a name that matches nothing; nothing executes. → Task 5 tests.
2. **Vietnamese/Unicode in queries** ("Để Ai Cần"): URL-encoded correctly in YouTube, search and fallback URLs. → Task 2 and Task 7 tests.
3. **VM goes away mid-command** (fetch fails after Enter): the bar falls back to patterns once, says why, never runs twice. → Task 7 test.
4. **Enter pressed twice / held:** exactly one engine request and one tool run per command. → Task 7 test.
5. **Model returns a tool not in the table, extra args, or a change tool disguised as harmless:** refused on the engine (tier comes from the table, never from the model). → Task 1 test.

---

### Task 1: Command schema, prompt and validation (engine, pure)

**Files:**
- Create: `src/assistant/commands.py`
- Modify: `src/assistant/costs.py` (`PURPOSES` gains `"command"`)
- Test: `tests/test_commands.py`

**Interfaces:**
- Produces:
  - `TOOLS: dict[str, Tool]` where `Tool = (tier: Literal["harmless","change"], args model: type[BaseModel], description: str)`; the nine tools of the Global Constraints.
  - `class CommandReply(BaseModel)`: `tool: str | None`, `args: dict`, `say: str` (≤ 160 chars, shortened like extraction's `_shorten`).
  - `SYSTEM_PROMPT: str` (fixed text; lists tools, says "one tool only; if none fits, tool null and a short reason").
  - `command_request(text: str, model: str) -> LlmRequest` (purpose `command`, `max_tokens` 300, `timeout_s` 10, `output_schema` from `CommandReply` via `llm.output_schema`).
  - `parse_command(text: str) -> Proposal` raising `ValueError` on anything invalid, where `Proposal = (tool: str | None, args: dict, tier: str | None, say: str)`; tier always from `TOOLS`, never from the reply.

- [ ] **Step 1: Write the failing tests:** each tool's valid args round-trip with its table tier; unknown tool → ValueError; extra arg key → ValueError (`extra="forbid"` per args model); `open_website` with `javascript:` or `file:` → ValueError, `example.com` → `https://example.com`; `query` 201 chars → ValueError; `arrange_windows` with neither pair nor `minimise_all` → ValueError; `{tool: null, say}` → Proposal with tool None; a reply claiming `"tier": "harmless"` for `close_app` still yields `change` (Review Focus 5); `command_request` purpose `command`, system == `SYSTEM_PROMPT` byte-identical across calls, user turn == the text; text > 500 → ValueError before any request; `costs.is_essential("command") is False`.
- [ ] **Step 2: Run** `.venv/Scripts/python -m pytest tests/test_commands.py -q` → FAIL.
- [ ] **Step 3: Implement** `commands.py` and the purpose.
- [ ] **Step 4: Run** the test → PASS; full `pytest -q` → pass.
- [ ] **Step 5: Commit** `Commands: tool table, prompt and validation`.

### Task 2: YouTube lookup and key

**Files:**
- Create: `src/assistant/youtube.py`
- Modify: `src/assistant/vault.py` (`SECRETS["youtube"]`), `src/assistant/cli.py` if `set-key` lists kinds
- Test: `tests/test_youtube.py`, `tests/test_vault.py`

**Interfaces:**
- Produces: `find_video(query: str, key: str, fetch: Callable[[str, float], bytes] = _urlopen) -> Video | None` with `Video = (video_id: str, title: str)`; raises `YouTubeError(reason: str)` on HTTP/quota/parse errors. `watch_url(video_id) -> str`, `search_url(query) -> str`.

- [ ] **Step 1: Write the failing tests:** request URL has `part=snippet`, `type=video`, `maxResults=1`, the key and the query URL-encoded (query "Để Ai Cần B-Ray" encodes as UTF-8 percent-escapes) (Review Focus 2); fake fetch returning one item → `Video`; empty items → None; HTTP 403 quota → `YouTubeError("quota")`; bad JSON → `YouTubeError`; `video_id` not matching `^[A-Za-z0-9_-]{11}$` → None; `watch_url`/`search_url` exact strings; vault accepts `AIza` + 35 more chars and refuses others; `redact` hides an `AIza…` key.
- [ ] **Step 2: Run** → FAIL. **Step 3: Implement** (timeout 5 s). **Step 4: Run** → PASS.
- [ ] **Step 5: Commit** `YouTube lookup and key`.

### Task 3: Commands table, store and API

**Files:**
- Modify: `src/assistant/store.py` (`_v11_commands`, store methods)
- Create: `src/assistant/engine/api_commands.py`
- Modify: `src/assistant/engine/api_deps.py` (`ApiContext.llm`), `src/assistant/engine/api.py` (router), `src/assistant/engine/runtime.py` (pass the engine's `VaultLLM`)
- Modify: `app/src/api/openapi.json`, `app/src/api/schema.d.ts` (regenerated)
- Test: `tests/test_store.py`, `tests/test_api_commands.py`

**Interfaces:**
- Consumes: Task 1 `command_request`, `parse_command`; Task 2 `find_video`, `watch_url`, `search_url`, `YouTubeError`; `llm.call_logged`, `costs.CapReached` (check its exact name in `costs.py`/`store.py`).
- Produces:
  - Table `commands(id, created_at, device_id, text, tool, args, tier, status CHECK IN ('proposed','ok','refused','failed','cancelled','none'), detail, llm_call_id)`; `Store.add_command(...) -> int`, `Store.set_command_outcome(id, status, detail)`, `Store.recent_commands(limit) -> list[Row]`, purge of rows older than 90 days in the existing daily housekeeping.
  - `POST /api/commands` body `{text}` → `{id, tool, args, tier, say}` | `{id, tool: null, say}` | `{offline: "capped" | "error", say}`. For `play_youtube` the engine adds `args.url` (watch URL, or search URL with `say` explaining the fallback).
  - `POST /api/commands/{id}/outcome` body `{status: ok|refused|failed|cancelled, detail}`.
  - `GET /api/commands?limit=50` → rows newest first.

- [ ] **Step 1: Write the failing tests:** v11 migration creates the table on a v10 db; FakeLLM reply → stored `proposed` row + response; refusal (`tool: null`) → status `none`; invalid reply → `{offline: "error"}` and a logged `invalid` LLM call; cap reached → `{offline: "capped"}` with no LLM call; LLM timeout/unreachable → `{offline: "error"}`; play_youtube with fake lookup found → `args.url` watch URL; lookup error → search URL + reason in `say`; outcome endpoint updates status; unknown id → 404; device auth required (reuse the existing auth test helpers); text 501 chars → 422; history newest first.
- [ ] **Step 2: Run** → FAIL. **Step 3: Implement**; regenerate the API schema. **Step 4: Run** `pytest -q` → pass.
- [ ] **Step 5: Commit** `Commands API: propose, record outcome, history`.

### Task 4: Bar window and global hotkey (Tauri)

**Files:**
- Modify: `app/src-tauri/Cargo.toml` (`tauri-plugin-global-shortcut`, exact pinned version), `app/src-tauri/src/lib.rs`, `app/src-tauri/src/settings.rs`
- Create: `app/src-tauri/capabilities/bar.json`
- Modify: `app/src-tauri/tauri.conf.json` (the `bar` window: hidden, frameless, transparent, always on top, skip taskbar, ~420×320)
- Add npm: `@tauri-apps/plugin-global-shortcut` only if the JS side needs it (prefer registering in Rust)
- Test: Rust unit tests in `settings.rs`

**Interfaces:**
- Produces Rust commands: `get_hotkey() -> String`, `set_hotkey(combo: String) -> Result<(), String>` (re-registers; error text if taken), `hide_bar()`. The bar window label is `bar`, its URL the dashboard's `/bar` route (Task 7). On hotkey: position the bar bottom-right of the current monitor's work area (12 px margin), show, focus.

- [ ] **Step 1: Spike** the transparent always-on-top window showing/hiding by hotkey on Windows; note any focus quirk and the fix in the report.
- [ ] **Step 2: Write the failing tests:** hotkey saved/loaded from the settings file (default `Ctrl+Alt+Space` when absent); invalid combo string refused; window position maths (work area + size → bottom-right with margin).
- [ ] **Step 3: Implement**; capabilities for `bar` include core, the global-shortcut permission and the bar's needed commands.
- [ ] **Step 4: Run** `cargo test` (in `app/src-tauri`) and `npm run verify` → pass.
- [ ] **Step 5: Commit** `Bar window and global hotkey`.

### Task 5: Rust tools, part 1 (URLs, folders, apps, media)

**Files:**
- Create: `app/src-tauri/src/tools.rs`
- Modify: `app/src-tauri/src/lib.rs` (register `run_tool`, `refresh_apps`), `app/src-tauri/Cargo.toml` (`windows` crate features needed, pinned)
- Test: unit tests in `tools.rs`

**Interfaces:**
- Consumes: the tool table (names/args) from the Global Constraints.
- Produces: `run_tool(tool: String, args: serde_json::Value) -> Result<String, String>` (Ok = a short line for the toast; Err = refusal/failure reason). Part 1 handles `play_youtube` (opens `args.url` after checking it starts `https://www.youtube.com/`), `open_website`, `web_search`, `open_folder`, `open_app`, `media`. `refresh_apps() -> usize` (rescans Start Menu `.lnk` files). Others return Err("not yet") until Task 6.

- [ ] **Step 1: Write the failing tests:** URL check (http/https only; `javascript:`, `file:`, `C:\` refused); search URL encoding of Unicode; folder: known names resolve, `../` or a nonexistent path refused; app matching over a fixture list of shortcut names ("code" → "Visual Studio Code" when unique; ambiguous → Err listing candidates; "notepad & del x" → no match, Err) (Review Focus 1); media action list exhaustive, unknown → Err.
- [ ] **Step 2: Run** `cargo test` → FAIL. **Step 3: Implement** (opener plugin for URLs/folders/shortcuts; `SendInput` media keys). **Step 4: Run** → PASS.
- [ ] **Step 5: Commit** `Tools: websites, search, YouTube, folders, apps, media`.

### Task 6: Rust tools, part 2 (find file, windows, close)

**Files:**
- Modify: `app/src-tauri/src/tools.rs`, `app/src-tauri/src/lib.rs` (`open_found`)
- Test: unit tests

**Interfaces:**
- Produces: `find_file` returns up to 8 results as JSON lines `name\tpath` in Ok (the bar parses it) and stores them; `open_found(index: usize) -> Result<(), String>` opens only a stored result; `arrange_windows` and `close_app` match running windows by process executable (via the shortcut target map from Task 5), then title; both return the matched window titles.

- [ ] **Step 1: Write the failing tests:** search returns ≤ 8, respects a 2 s budget (inject a slow walker), `open_found(9)` → Err; halves maths for a monitor work area (left/right rects); window matching over a fixture of (exe, title) pairs ("spotify" matches `Spotify.exe` whose title is a song name); close sends `WM_CLOSE` via an injected sender (no kill path exists in the code).
- [ ] **Step 2: Run** → FAIL. **Step 3: Implement** (builder's choice for file search per spec §10, documented in the report). **Step 4: Run** → PASS.
- [ ] **Step 5: Commit** `Tools: find file, arrange windows, close app`.

### Task 7: The bar UI and offline patterns

**Files:**
- Create: `app/src/views/Bar.tsx`, `app/src/lib/patterns.ts`
- Modify: `app/src/router.tsx` (`/bar` route outside the dashboard layout)
- Test: `app/src/views/Bar.test.tsx`, `app/src/lib/patterns.test.ts`

**Interfaces:**
- Consumes: Task 3 API (`POST /api/commands`, outcome), Task 4 `hide_bar`, Task 5–6 `run_tool`, `open_found` (Tauri `invoke`), the existing auth/connection hooks.
- Produces: `patterns.ts` `matchPattern(text: string) -> {tool, args, say} | null` covering `play <x>` → `play_youtube` with `args.url` = YouTube search URL, `open <x>` → `open_app`/`open_folder`/`open_website` (domain-like → website; known folder → folder; else app), `search <x>` → `web_search`, `volume up|down`, `mute`, `pause|play` → `media`.

- [ ] **Step 1: Write the failing tests:** Enter sends exactly one request even if pressed twice (Review Focus 4); harmless proposal runs `run_tool` once, posts outcome `ok`, shows the toast line, calls `hide_bar`; change proposal shows "Close Spotify?" confirm, Enter runs, Esc posts `cancelled`; `tool: null` shows `say` and runs nothing; fetch failure → patterns used once with "AI offline" note (Review Focus 3); `offline: "capped"` → patterns with "AI paused (spending cap)"; no pattern match offline → message, nothing runs; `find_file` results listed, clicking one calls `open_found(i)`; pattern URLs encode "Để Ai Cần" (Review Focus 2); the bar's selected row/confirm button look selected per the UI rule.
- [ ] **Step 2: Run** → FAIL. **Step 3: Implement.** **Step 4: Run** `npm run verify` → pass.
- [ ] **Step 5: Commit** `Command bar UI with offline patterns`.

### Task 8: Settings and history in the dashboard

**Files:**
- Modify: `app/src/views/Settings.tsx` (+ test), and the history's home (builder's call: a Settings section or Today card)
- Test: the matching `*.test.tsx`

**Interfaces:**
- Consumes: Task 3 `GET /api/commands`; Task 4 `get_hotkey`/`set_hotkey`; Task 5 `refresh_apps`.

- [ ] **Step 1: Write the failing tests:** hotkey shows the current combo; recording a new one calls `set_hotkey`; a refusal shows the error text; "Refresh app list" shows the count; YouTube connection row shows set/not set (from `/api/settings` if exposed there — add a `youtube` connection flag beside `anthropic` in `api_overview.py` with an engine test); history lists text, tool, outcome, time, newest first.
- [ ] **Step 2: Run** → FAIL. **Step 3: Implement.** **Step 4: Run** `pytest -q` and `npm run verify` → pass.
- [ ] **Step 5: Commit** `Settings: hotkey, apps, YouTube key; command history`.

### Task 9: Docs and deploy notes

**Files:**
- Modify: `CLAUDE.md` (roadmap M6 line: part 1 done when merged; Layout: `commands.py`, `youtube.py`, `tools.rs`), `deploy/README.md` (set the YouTube key on the VM: `sudo -u pocket … assistant set-key youtube`; where to create the key: Google Cloud Console → APIs & Services → enable "YouTube Data API v3" → Credentials → API key, restricted to that API), the spec (§13 rulings made during the build)

- [ ] **Step 1: Edit.** **Step 2: Run** `pytest -q` and `npm run verify`; paste counts. **Step 3: Commit** `Docs: desktop agent`.
