# Spotify plays by itself: implementation plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** `play … on spotify` finds the track or playlist on the engine and starts it on the computer the command came from.

**Architecture:** `spotify.py` (stdlib client: PKCE sign-in, token refresh, search, devices, play) lives on the engine. The command flow adds a checked `uri` to `play`/`spotify` args, like the YouTube lookup. The laptop opens the app on that `uri`, then the bar asks the engine (`POST /api/spotify/play`) to start it on this computer's Spotify device.

**Tech Stack:** Python stdlib (`urllib`, `hashlib`, `secrets`), FastAPI, Rust/Tauri 2, React.

**Spec:** `docs/superpowers/specs/2026-12-01-spotify-play-design.md`

## Global Constraints

- Hosts: `https://accounts.spotify.com/authorize`, `https://accounts.spotify.com/api/token` (form-encoded), `https://api.spotify.com/v1/...` only. No new dependency.
- PKCE: verifier 64 random URL-safe chars, challenge `base64url(sha256(verifier))` without padding, `code_challenge_method=S256`, random `state` checked on return. Redirect `http://127.0.0.1:8888/callback`. Scopes `user-modify-playback-state user-read-playback-state playlist-read-private user-read-private`. No client secret.
- Config: `[spotify] client_id` (32 hex chars). Vault kind `spotify`, entry `spotify-refresh-token`, `shows_ending=False`; state key `spotify_signed_in_at` (ISO UTC). Refresh token valid 6 months from sign-in; a refresh reply's new `refresh_token` replaces the stored one.
- URI shape (engine and Rust): `^spotify:(track|playlist):[A-Za-z0-9]{22}$`. Built by code from Spotify's answer; the model never supplies it.
- Finding: "playlist" (whole word, any case) in the query → owner's playlists (`/me/playlists`, up to 200) by folded-name contains, else `search type=playlist limit=1`; otherwise `search type=track limit=1`. Query words "my" and "playlist" are dropped for the match.
- Playing: `GET /me/player/devices` until a device whose name equals the given computer name (case-insensitive), or the only `type == "Computer"` device, appears; poll every 1 s, up to 10 s. Then `PUT /me/player/play?device_id=…` with `uris: [uri]` for a track or `context_uri` for a playlist.
- Errors never carry tokens, URLs or Spotify's raw text into logs, `say`, or API output (same pattern as `notify.call`: `raise SpotifyError(kind) from None`).
- No sign-in, no match, or any Spotify error: the command still works as today (app opens on the search) and `say` tells why.
- Commit trailer: `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.

## Review Focus

1. A pasted redirect address with a wrong `state`, an `error=access_denied`, or no `code` is refused and saves nothing.
2. Two computers with Spotify open: playback goes to the one that sent the command, never the other.
3. Spotify's app slow to start (device appears after 6 s) still plays; never appearing ends in a clear message after about 10 s, not a hang past the bar's 20 s timeout.
4. A sign-in older than 6 months, or a revoked one (`invalid_grant`), shows as expired in Settings and `/status`, and play falls back to the search.
5. A track name with quotes, `&` or Vietnamese text searches correctly (query encoded once).

---

### Task 1: The Spotify client and sign-in

**Files:**
- Create: `src/assistant/spotify.py`
- Modify: `src/assistant/vault.py` (kind `spotify`), `src/assistant/config.py` (`SpotifyConfig(client_id: str = "")`, `[spotify]` keys check), `config.example.toml`, `src/assistant/cli.py` (`assistant spotify login`)
- Test: `tests/test_spotify.py`, `tests/test_cli.py` (one case)

**Interfaces:**
- `class SpotifyError(Exception)`: `.kind: Literal["not_signed_in", "expired", "network", "refused", "no_device", "not_found", "rate_limited"]`.
- `login_link(client_id) -> tuple[str, str, str]` (url, verifier, state); `finish_login(client_id, pasted: str, verifier, state, *, post=…) -> str` (refresh token; refuses wrong state, `error=`, missing code).
- `class Spotify(client_id, refresh_token_loader, refresh_token_saver, *, opener=urlopen, clock=utc_now, sleep=time.sleep)`: `find(query) -> tuple[str, str] | None` (uri, display name), `play(uri, device_name) -> str` (the device name it played on).
- `valid_uri(uri) -> bool`.

- [ ] **Step 1: Failing tests:** `login_link` has S256 challenge matching the verifier, the scopes, redirect, state; `finish_login` refuses wrong state / `error=access_denied` / no code and posts `grant_type=authorization_code` with the verifier on success; an expired access token is refreshed once and a returned new refresh token is saved; `invalid_grant` → `expired`; `find("Skyfall Adele")` → track uri; `find("my Chill playlist")` matches the owner's playlist "Chill Vibes" before searching; no result → None; a quote/`&`/Vietnamese query is encoded once; `play` waits for the named device (appears on the 3rd poll) and PUTs `uris` for a track, `context_uri` for a playlist, with `device_id`; two computers → the named one; never appearing → `no_device` after 10 polls; errors never contain the token; vault accepts a refresh token shape; `assistant spotify login` without `[spotify] client_id` explains where to set it.
- [ ] **Step 2: Run** `pytest tests/test_spotify.py tests/test_cli.py tests/test_vault.py -q` → FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** `pytest -q` → pass (known `test_parser` failure aside).
- [ ] **Step 5: Commit** `Spotify: client and one-time sign-in`.

### Task 2: The engine: lookup, play endpoint, status

**Files:**
- Modify: `src/assistant/engine/api_commands.py` (play on spotify → `find`, adds `uri` and `name`), `src/assistant/engine/api_overview.py` (`SpotifyConnection{signed_in: bool, renew_by: str | None, expired: bool}`), `src/assistant/engine/telegram_bot.py` (`/status` line), `src/assistant/engine/api_deps.py` (`ApiContext.spotify: Spotify | None`), `src/assistant/engine/runtime.py` (build it when a client id is set, not in `--dev`)
- Create: `src/assistant/engine/api_spotify.py` (`POST /api/spotify/play {uri, device}` → `{played_on: str}`; 409 not signed in / expired, 404 no device or 502 Spotify trouble, each with a short `detail`)
- Regenerate: `app/src/api/openapi.json`, `schema.d.ts`
- Test: `tests/test_api_commands.py`, `tests/test_api_spotify.py`, `tests/test_api_overview.py`, `tests/test_telegram_bot.py`

**Interfaces:**
- Consumes: Task 1 `Spotify`, `SpotifyError`, `valid_uri`.
- `play` args for spotify become `{query, platform: "spotify", uri?, name?}`; `say` on fallback names the reason ("Spotify isn't signed in", "nothing found", "Spotify sign-in expired").

- [ ] **Step 1: Failing tests:** a play/spotify command with a fake `find` gets `uri` and `name`; no Spotify → no `uri` and the reason in `say`; YouTube path unchanged; the endpoint plays with a fake and returns the device, refuses a bad `uri` (422), maps each `SpotifyError` kind to its status; settings show signed in / renew-by (sign-in + 6 months) / expired; `/status` shows the Spotify line.
- [ ] **Step 2: Run** the four test files → FAIL. **Step 3: Implement.** Regenerate the contract.
- [ ] **Step 4: Run** `pytest -q` and `cd app && npm run check:api` → pass.
- [ ] **Step 5: Commit** `Spotify: find on the engine, play endpoint, status`.

### Task 3: The laptop and the bar

**Files:**
- Modify: `app/src-tauri/src/tools.rs` (`play` on spotify accepts `uri`: shape-checked, opened as the app link when Spotify is installed, else `https://open.spotify.com/{track|playlist}/{id}`), `app/src-tauri/src/lib.rs` (`machine_name` command: `COMPUTERNAME`), `app/src-tauri/build.rs` + `capabilities/bar.json` + the grants test (bar gets `machine_name`), `app/src/views/Bar.tsx` (after a successful `play` with a spotify `uri`: `POST /api/spotify/play {uri, device: machine_name}`; the result line becomes "Playing <name> on Spotify" or the engine's reason, keeping "Opened Spotify" as the fallback)
- Test: `tools.rs` unit tests, `lib.rs` grants test, `app/src/views/Bar.test.tsx`

**Interfaces:**
- Consumes: Task 2 args and endpoint.
- `run_tool("play", {query, platform: "spotify", uri?, name?})`.

- [ ] **Step 1: Failing tests:** Rust: a valid track/playlist `uri` opens as given (installed) or as the web link (not installed); a bad `uri` (`spotify:artist:…`, wrong length, `https://…`) → Err; `uri` with `youtube` → Err; bar grants include `machine_name`, dashboard's don't. Bar: a spotify proposal with `uri` runs the tool, then posts `/api/spotify/play` with the machine name, then shows "Playing Skyfall on Spotify"; an engine 404 shows its reason; a proposal without `uri` doesn't post.
- [ ] **Step 2: Run** `cargo test --lib` and `npx vitest run src/views/Bar.test.tsx` → FAIL. **Step 3: Implement.**
- [ ] **Step 4: Run** `cargo test --lib`, `cargo clippy --all-targets -- -D warnings`, `npm run verify` → pass.
- [ ] **Step 5: Commit** `Spotify: the bar starts playback on this computer`.

### Task 4: Settings and docs

**Files:**
- Modify: `app/src/views/Settings.tsx` + test (Spotify row: not set up → `assistant spotify login` hint; signed in → "Connected · sign in again by <date>"; expired → alert + the same command), `deploy/README.md` ("Setting up Spotify": developer app, redirect URI, user allow-list, `[spotify] client_id`, restart, `spotify login`), `CLAUDE.md` (layout line)
- Test: `app/src/views/Settings.test.tsx`

- [ ] **Step 1: Failing tests:** the three states render their text and command.
- [ ] **Step 2: Run** `npx vitest run src/views/Settings.test.tsx` → FAIL. **Step 3: Implement.** **Step 4: Run** `npm run verify` → pass.
- [ ] **Step 5: Commit** `Settings: Spotify row; docs`.
