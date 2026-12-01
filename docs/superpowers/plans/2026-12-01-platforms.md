# Platforms for the command bar: implementation plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** `play` and `search` take an optional platform from one shared list, with YouTube and Google as defaults.

**Architecture:** One JSON list (`src/assistant/platforms.json`) is read by the engine (AI choices and validation), compiled into the laptop (link building) and imported by the bar (offline patterns). The AI picks a name; code builds and checks the link.

**Tech Stack:** Python/pydantic (engine), Rust/Tauri 2 (laptop), React/TypeScript (bar).

**Spec:** `docs/superpowers/specs/2026-12-01-platforms-design.md` (and the M6 part 1 spec it follows).

## Global Constraints

- Platforms and links exactly as the spec's table. Defaults: `play` → `youtube`, `search` → `google`; `translate`'s `to` defaults to `en` and matches `^[a-z]{2}(-[A-Z]{2})?$`.
- `play` allows `youtube`, `spotify`; `search` allows every platform whose kinds include `search` (`youtube`, `google`, `maps`, `translate`, `shopee`, `wikipedia`, `github`).
- Tool names: `play_youtube` → `play`, `web_search` → `search`. Both harmless. Old history rows keep old names.
- Query ≤ 200 chars, percent-encoded by code (existing `encode_query` in Rust, `encodeURIComponent` in TS, `quote` in Python).
- The model never supplies a link except via the engine's YouTube lookup (existing `check_youtube_url`). `spotify:search:` is the only non-web link, built by code, and only when Spotify is in the scanned app list.
- An unknown platform is refused with a message naming the known ones; never a guess.
- Commit trailer: `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.

## Review Focus

1. "on <word>" that is not a platform ("search pizza on the way") stays part of the query.
2. A platform name in other capitals ("on Spotify", "on GitHub") is accepted.
3. `spotify` when Spotify is not installed opens the website, never a `spotify:` link Windows can't handle.
4. Vietnamese text in a Shopee or Maps query survives encoding.
5. The model naming a platform not allowed for that tool (`play` on `maps`) is refused, not silently defaulted.

---

### Task 1: The list and the engine

**Files:**
- Create: `src/assistant/platforms.json`, `src/assistant/platforms.py`
- Modify: `src/assistant/commands.py`, `src/assistant/engine/api_commands.py`, `pyproject.toml` (`[tool.setuptools.package-data] assistant = ["platforms.json"]`)
- Test: `tests/test_platforms.py`, `tests/test_commands.py`, `tests/test_api_commands.py`

**Interfaces:**
- Produces `platforms.json`: `{"defaults": {"play": "youtube", "search": "google"}, "platforms": [{"name", "label", "kinds": ["play"|"search", ...], "web": "<template with {q} and, for translate, {to}>", "app"?: "spotify:search:{q}"}]}`.
- Produces `platforms.py`: `PLATFORMS: dict[str, Platform]`, `DEFAULTS: dict[str, str]`, `names_for(kind) -> list[str]`, `web_link(name, query, to="en") -> str`.
- `commands.py`: `PlayArgs {query, platform: str = "youtube"}`, `SearchArgs {query, platform: str = "google", to: str | None}` with validators against `names_for`; `ReplyArgs` gains nullable `platform`, `to`; `TOOLS` renames to `play`, `search`; `SYSTEM_PROMPT` lists platforms, defaults, and "if the owner names a platform not in the list, reply tool null and say which ones you know".
- `api_commands.py`: the YouTube lookup runs only when `tool == "play"` and platform is `youtube` (args keep `platform`).

- [ ] **Step 1: Write the failing tests:** `web_link` builds each spec link (`maps` with "chợ Bến Thành" percent-encoded; `translate` with `to="vi"`); `names_for("play") == ["youtube", "spotify"]`; every template has `{q}`; `parse_command` gives `("play", {"query": "Skyfall", "platform": "youtube"}, "harmless")` (the default is always filled in, so Rust never guesses); `play` on `maps` → ValueError; `search` `to="xx-yy"` → ValueError; engine: `play` on `spotify` → no YouTube lookup call; `play` on `youtube` → `url` added as today.
- [ ] **Step 2: Run** `pytest tests/test_platforms.py tests/test_commands.py tests/test_api_commands.py -q` → FAIL.
- [ ] **Step 3: Implement.** Platform comparisons are case-insensitive; stored lowercase.
- [ ] **Step 4: Run** `pytest -q` → pass (known test_parser failure aside).
- [ ] **Step 5: Commit** `Platforms: shared list; play and search take a platform`.

### Task 2: The laptop

**Files:**
- Modify: `app/src-tauri/src/tools.rs`
- Test: unit tests in `tools.rs`

**Interfaces:**
- Consumes: `platforms.json` via `include_str!("../../../src/assistant/platforms.json")`, parsed once (serde_json is already a dependency).
- Produces: `run_tool("play", {query, platform, url?})` — `youtube`: `url` checked by `check_youtube_url` (as today); `spotify`: app link if an app named "Spotify" is in `APPS`, else the web link. `run_tool("search", {query, platform, to?})` — the web link from the list. Ok lines: `Opened {label}` / `Searching {label} for {query}`.

- [ ] **Step 1: Write the failing tests:** a pure `platform_link(name, kind, query, to, spotify_installed) -> Result<String, String>`: each spec link; `spotify` with/without the app; unknown platform → Err listing names; `play` on `maps` → Err; `to` invalid → Err; every built web link passes `check_url`; old names `play_youtube`/`web_search` → Err "Unknown tool".
- [ ] **Step 2: Run** `cargo test` → FAIL. **Step 3: Implement.** **Step 4: Run** `cargo test` + `cargo clippy` → pass.
- [ ] **Step 5: Commit** `Tools: platform links for play and search`.

### Task 3: Offline patterns and docs

**Files:**
- Modify: `app/src/lib/patterns.ts`, `app/src/views/Bar.test.tsx`, `app/src/views/Settings.test.tsx` (fixture tool name only if it breaks), `CLAUDE.md` (no change unless Layout needs `platforms.json`), spec M6 §4 tool table rows
- Test: `app/src/lib/patterns.test.ts`

**Interfaces:**
- Consumes: the same JSON (`import platforms from "../../../src/assistant/platforms.json"`; if Vite refuses a file outside `app/`, add the folder to `server.fs.allow`).
- Produces: `matchPattern("play X on spotify")` → `{tool: "play", args: {query: "X", platform: "spotify"}}`; `play X` → `{tool: "play", args: {query, platform: "youtube", url: <YouTube search link>}}`; `search X on <platform>` → `{tool: "search", args: {query, platform}}`; `search X` → platform `google`.

- [ ] **Step 1: Write the failing tests:** Review Focus 1, 2 and 4 cases; unknown "on tiktok" stays in the query.
- [ ] **Step 2: Run** `npx vitest run src/lib/patterns.test.ts` → FAIL. **Step 3: Implement.** **Step 4: Run** `npm run verify` → pass.
- [ ] **Step 5: Commit** `Patterns: platforms offline`.
