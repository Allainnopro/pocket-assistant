# M6 part 1: the desktop agent (command bar + laptop control)

**Status:** design agreed with the owner in conversation on 2026-11-30. Waiting for the owner's review.
**Builds on:** M5 (engine on the VM, PC and laptop as viewers over Tailscale), the Jarvis plan in `CLAUDE.md` (M6). **Part 2** (two-way Telegram, remote mode, reports) gets its own spec after this one.

## 1. Why

The owner wants a Jarvis-like assistant; email and the radar were only the first part. The first thing they want to say to it, at the laptop: *"open YouTube and play me Để Ai Cần by B-Ray"*. M6 part 1 makes that work: a hotkey opens a small bar, the owner types a request in their own words, and the laptop does it.

### Success criteria

| Measure | Target |
|---|---|
| "play me <song> by <artist>" | The video page opens and starts in the default browser, within ~3 s of Enter |
| The first-week tool list (§4) | Each works from free-form English phrasing |
| A change (close an app, arrange windows) | Never happens without the owner pressing Enter on a confirm |
| VM unreachable | The bar still handles the simple patterns ("open X", "play X", "search X") and says the AI is offline |
| Cost | Every AI call is logged in the engine's ledger and obeys the existing caps |

## 2. Decisions (owner's choices unless marked)

| # | Decision | Why |
|---|---|---|
| D1 | **Desktop agent first**, Telegram is part 2. | The owner's first use is at the laptop. |
| D2 | **"Play" really plays:** the first matching video is found with the **YouTube Data API** (official, free quota) and opened as `youtube.com/watch?v=…` in the **default browser**. Rejected: opening search results (one click short); scraping YouTube pages (fragile, against terms). | "Play me" should play. |
| D3 | **Web search opens the search page only.** "Go and find out" (Claude reads pages and answers) moves to M8 with the AI features. | Smaller M6; web pages are untrusted and need an isolated, tool-less answering step. |
| D4 | **The bar sits bottom-right**, growing up from the taskbar beside where the mascot will live (mockup option B). Rejected: centre (Spotlight-style), slim top pill. | Feels like talking to her; stays out of the middle of the work. |
| D5 | **Approach A: the engine understands, the laptop acts.** The bar sends the text to the engine on the VM; Haiku turns it into one tool call; the laptop runs it. Rejected: the laptop calling Claude directly (second key, outside the ledger), patterns only (not Jarvis-like). | One cost ledger and caps; keys stay on the VM; Telegram reuses the same path. |
| D6 | **The first tool set is §4's table** (owner: "everything looks like what I would do in my first week"). | |
| D7 | **Hotkey `Ctrl+Alt+J`** (was `Ctrl+Alt+Space`, see §13 item 14), changeable in Settings. *(My call: `Alt+Space` clashes with PowerToys Run and the window menu; `Ctrl+Space` with input-language switching for Vietnamese typing.)* | |

## 3. Approaches

| | A. Engine understands, laptop acts (chosen) | B. Laptop calls Claude | C. Patterns only |
|---|---|---|---|
| Understanding | Haiku tool call on the VM | Haiku from the laptop | Fixed regexes |
| Cost control | Existing ledger + caps | Outside the ledger | Free |
| Offline | Patterns fallback | Works offline | Works offline |
| Telegram later | Same path | Needs its own | Too rigid |

## 4. The first tool set

| Tool | Tier | What it does | Arguments (validated) |
|---|---|---|---|
| `play` (was `play_youtube`) | harmless | On `youtube` (default) the engine finds the top video (Data API `search.list`, `type=video`, `maxResults=1`) and the laptop opens its watch URL; on `spotify` the laptop opens the Spotify app's search, or the website if the app isn't installed. See `2026-12-01-platforms-design.md` | `query` (≤ 200 chars), `platform` |
| `open_website` | harmless | Opens a URL in the default browser | `url`: `http`/`https` only; a bare domain gets `https://` |
| `search` (was `web_search`) | harmless | Opens the platform's search link from `src/assistant/platforms.json` (default `google`; also youtube, maps, translate, shopee, wikipedia, github) | `query`, `platform`, `to` (translate only) |
| `open_app` | harmless | Starts an app found among the Start menu shortcuts (all-users and per-user Start Menu `.lnk` files) | `name`, matched on the laptop to a shortcut; no match → the bar says so |
| `open_folder` | harmless | Opens a folder in File Explorer | `folder`: a known folder (Downloads, Documents, Desktop, Pictures, Music, Videos, the repo) or an absolute path that exists |
| `find_file` | harmless | Shows up to 8 matching files in the bar; clicking one opens it | `query` (name words) |
| `media` | harmless | Play/pause, next, previous, volume up/down, mute | `action` from that list |
| `arrange_windows` | change (asks) | Snap two apps side by side, or minimise all | `left`, `right` app names, or `minimise_all` |
| `close_app` | change (asks) | Asks the app to close (like clicking ×); never force-kills | `name` of a running app |

- **Tiers:** harmless runs on Enter; a change shows a confirm in the bar ("Close Spotify?", Yes = Enter, No = Esc). The destructive tier exists in code but no M6 tool uses it.
- **Out of M6:** screenshot control, shutdown/restart, deleting or moving files, system settings, "ask and answer" (M8).

## 5. Goals

1. A **global hotkey** opens the command bar from anywhere; Esc closes it; nothing runs without Enter.
2. `POST /api/commands` on the engine: text in, **one tool call out** (tool, arguments, tier, a short human line to show), via Haiku tool use, logged and capped like every AI call.
3. The tray app runs the tool locally with **strict argument checks** and reports the outcome back to the engine.
4. A **history** of commands (text, tool, outcome, device, time) in the dashboard.
5. **Offline fallback patterns** on the laptop when the engine is unreachable or the AI is capped.
6. The **YouTube Data API key** is stored like the other keys (`assistant set-key youtube`, hidden prompt, `secrets.json` on the VM).

## 6. Non-goals

- Telegram, remote mode, reports, presence routing (part 2).
- Clicking the mascot to chat (M9: there is no mascot yet; the bar sits where she will be).
- Voice (v2), "ask and answer" (M8), screenshot computer use.
- Running tools on the PC from the laptop or vice versa (each machine runs its own bar).

## 7. Anti-goals

- **Anything changing on the laptop that the owner didn't confirm** (tier "change") or didn't type (no tool runs from engine-side data: only the owner's own text reaches the model).
- **A tool call doing more than its table row**: no shell strings, no arbitrary executables, no URLs other than http(s), no paths outside the checks.
- **Keys on the laptop** beyond the existing device key.
- **A bar that steals focus or lingers**: it closes after a harmless run; it never opens by itself.

## 8. How it works

### 8.1 Flow

```
Ctrl+Alt+Space → bar window (Tauri, transparent, always on top, bottom-right)
  type text, Enter
  → POST /api/commands {text}            (device key, over Tailscale)
      engine: caps check → Haiku with the tool schemas → one tool call
              play_youtube: engine calls the YouTube Data API → adds video_id + title
              → logs the command (status "proposed") → returns {id, tool, args, tier, say}
  ← bar shows `say` ("Play on YouTube: “Để Ai Cần · B-Ray”")
     harmless: run at once · change: confirm row, Enter = run, Esc = cancel
  → invoke Rust `run_tool(tool, args)` → checks args → acts → outcome
  → POST /api/commands/{id}/outcome {ok | refused | failed, detail}
  toast bottom-right ("▶ Playing …"); bar closes
```

- **One tool per command** in M6. A request needing two ("open Downloads and play lo-fi") gets the first and the bar says the rest wasn't done. *(My call: keeps confirms honest; chaining can come later.)*
- **The model may answer "can't do that"** (no tool fits); the bar shows its one-line reply.
- **The model never sees anything but the owner's text and the tool schemas.** No email, no web content, no file contents. Its output is validated against the tool schemas on the engine and again in Rust.

### 8.2 Engine

- **`POST /api/commands`** (device or local auth): body `{text}` (≤ 500 chars). Calls Haiku through the existing `call_logged` path with purpose `command` (non-essential: above the monthly soft cap it returns `{offline: "capped"}` and the bar uses patterns; the daily cap stops it like everything else). Returns `{id, tool, args, tier, say}` or `{say}` for a refusal.
- **`POST /api/commands/{id}/outcome`**: records `ok | refused | failed | cancelled` and a short detail.
- **`GET /api/commands?limit=`**: history for the dashboard.
- **Table `commands`** (new migration): id, created_at, device_id, text, tool, args JSON, tier, status, detail, llm_call_id. Kept 90 days *(my call)*.
- **YouTube:** `youtube` joins `vault.SECRETS` (shape: Google API keys start `AIza`, 39 chars). The lookup uses `httpx`/`urllib` (whatever the engine already uses for HTTP), timeout 5 s; no key or quota error → the bar falls back to opening the search page and says why.
- **Prompt:** a fixed system prompt listing the tools and the tier rules; the owner's text as the user turn. Byte-identical system prompt → cache hits.

### 8.3 Laptop (Tauri tray app)

- **Global shortcut:** `tauri-plugin-global-shortcut` (verify the current 2.x API and version against docs at build time, per `CLAUDE.md`).
- **Bar window:** a second webview window (same React app, its own route), frameless, transparent, always on top, bottom-right above the taskbar, ~420 px wide; it doesn't appear in the taskbar.
- **`run_tool`** (Rust command), per tool:
  - URLs: `tauri-plugin-opener` (already installed) after checking scheme.
  - Apps: scan the two Start Menu folders for `.lnk` files once at start (and on a "refresh" from Settings), fuzzy-match the name, open the shortcut with the opener.
  - Folders: known-folder lookup or an existing absolute directory, opened in Explorer.
  - Files: search by name words. *Left to the builder:* the Windows Search index (fast, everything indexed) or a bounded walk of the user's known folders (simpler; depth/time limits). Either way: ≤ 8 results, ≤ 2 s.
  - Media: Windows media virtual keys (`SendInput`).
  - Windows: Win32 to find the apps' top-level windows and position them left/right halves of the current monitor; minimise all via the shell.
  - Close: post `WM_CLOSE` to the app's top-level windows; no kill.
- **Offline patterns** (TypeScript, in the bar): `play <x>` → YouTube search page; `open <x>` → app, folder or website; `search <x>` → web search; `volume up/down`, `mute`, `pause`. Shown as "AI offline: using simple commands".

### 8.4 Dashboard

- **Settings:** the hotkey (record a new combination), "Refresh app list", the YouTube key status (set on the VM, like the others).
- **History:** a small list (newest first): time, text, what ran, outcome. Place: a section in Today or Settings, builder's call matching the existing look.

## 9. Testing

- **Engine:** command endpoint with a fake LLM (tool call → response shape; refusal; capped → offline; schema-invalid tool output → refused, logged); YouTube lookup with a fake HTTP client (found, none, quota error → search fallback); outcome recording; history; migration.
- **Rust:** argument checks per tool (bad scheme, missing folder, unknown app, shell metacharacters treated as text); app matching on a fixture of shortcut names; window maths for left/right halves.
- **Bar (Vitest):** Enter runs harmless; change shows confirm, Esc cancels and reports `cancelled`; offline patterns; no run without Enter.
- **Live check:** the owner's sentence plays the song; "close Notepad" asks first.

## 10. Left to the builder

- File search method (§8.3), fuzzy-matching method for app names, exact bar styling within the app's palette and the selected-state UI rule, where the history list sits.

## 11. Risks

- **Global hotkey conflicts** on the owner's machines: changeable in Settings; registration failure is shown, not silent.
- **Tauri window focus quirks** (transparent always-on-top windows on Windows): spike the bar window first.
- **App-name ambiguity** ("code" → VS Code or Visual Studio): the bar shows the matched shortcut name before running, and an unknown match never guesses an executable.
- **YouTube quota/key problems:** fallback to the search page, never a silent failure.

## 12. Settled after the builder check (my calls)

1. **No real tool-use blocks.** The shared `llm.py` path forces structured JSON output and no tools. The command call keeps that path: Haiku returns one JSON object `{tool, args, say}` (or `{tool: null, say}`) validated against a schema built from §4's table (one `args` shape per tool). "Tool call" in this spec means that object.
2. **Costs:** a new purpose `command` joins `costs.PURPOSES`, non-essential. Whatever `call_logged` reports for a cap (monthly soft or daily) maps to `{offline: "capped"}`; the bar then uses the patterns and says "AI paused (spending cap)".
3. **Fallback triggers:** engine unreachable, capped, or the AI call failing/timing out (10 s) → patterns, with a one-line reason. YouTube key missing or quota error → `play_youtube` opens the search page instead and says why.
4. **Bar window:** created hidden at app start (`visible: false`), shown and focused by the hotkey whether or not the dashboard is open; it takes keyboard focus when summoned (the anti-goal means it never opens or grabs focus by itself) and hides on Esc, on blur, or after a harmless run.
5. **Bar ↔ engine connection:** the bar is the same React app on its own route, so it uses the dashboard's existing connection code (address and device key, as the dashboard gets them today). The new window gets its own entry in the Tauri capabilities, with the global-shortcut permission.
6. **Hotkey storage:** per machine, in the tray app's local settings file (`settings.rs`), not in the engine profile.
7. **`find_file` results:** Rust keeps the last search's result paths; a separate `open_found(index)` command opens only one of those. The model never supplies a path to open.
8. **History privacy:** command text is the owner's own; it stays on the VM and in the dashboard. Part 2's Telegram rules (hide sensitive content) apply when it is shown there.
9. **Matching running apps** (`close_app`, `arrange_windows`): by process executable, using the Start-menu shortcut's target to map a friendly name ("Spotify" → `Spotify.exe`), then by window title as a fallback. The confirm row shows exactly which window(s) will be affected.

## 13. Rulings made during the build

1. **Reply schema:** `args` in the structured-output schema is one flat object of nullable optional fields (query, url, name, folder, action, left, right, minimise_all). A bare dict closes to an empty object under the schema transform, and a union of nine models risks structured-output limits. `parse_command` still re-validates the args per tool.
2. **`find_file` payload** is plain text lines `name<TAB>path`, not JSON: the simplest thing for the bar to parse.
3. **`open_found` reveals, not opens,** executables, scripts, shortcuts and similar types (exe, bat, cmd, ps1, vbs, msi, lnk, url, hta, reg, jar and others) in Explorer. `find_file` is harmless tier, so opening such a file would run code without a confirm.
4. **Folder paths** must be local disk paths: no UNC or device paths.
5. **Uninstaller shortcuts are not apps:** they cannot be launched by `open_app`.
6. **Change tools act only on the windows the confirm showed.** Identity is re-checked by window handle, process id and executable (not title, since a title such as a song name changes), and the preview expires after 60 seconds. A failed or stale preview is disarmed.
7. **The bar is chosen in `main.tsx`** by the exact route `#/bar`, so a browser tab cannot slip past the login gate.
8. **The "the repo" known folder from §4 was dropped:** it is not defined anywhere. Adding it later is one map entry.
9. **A successful run's line stays about 1.5 s** before the bar hides.
10. **Esc or blur cancels an in-flight command.**
11. **Long searches and previews run asynchronously,** so `find_file` cannot freeze the UI, and the search deadline is checked inside the directory loop.
12. **`commands.llm_call_id` is unused for now:** `CallResult` does not expose the ledger id, so the column stays empty.
13. **Store apps join the app list:** Microsoft Store apps (Notepad, Calculator, Store Spotify) have no `.lnk` in the Start Menu folders, so the scan also reads the Apps folder and adds entries whose id is a real app id (`Family_publisher!App`), opened through `shell:AppsFolder\<app id>`. A shortcut wins over a Store entry with the same name. Found live: `open notepad` failed before this.
14. **Default hotkey `Ctrl+Alt+J`:** the Claude desktop app already registers `Ctrl+Alt+Space` for its own quick-entry bar, so ours failed on any machine with Claude installed. A combo saved in Settings still wins.
