# Spotify plays by itself: design (short)

Date: 2026-12-01. Follows the platforms design (`2026-12-01-platforms-design.md`), whose non-goal this lifts.

## Intent

"play Skyfall on Spotify" should start the song, and "play my Chill playlist on Spotify" the playlist, not just
open the search. The owner has Spotify Premium for good (owner, 2026-12-01).

## Facts this rests on (Spotify developer docs, checked 2026-12-01)

- A personal app in development mode works when the app owner has Premium; up to 5 allow-listed users.
- Sign-in: Authorization Code with PKCE (no client secret). Redirect URIs must be `https` or a loopback IP
  (`http://127.0.0.1:<port>/...`; `localhost` is refused). Access tokens last 1 hour; the refresh token lasts 6 months
  from sign-in and refreshing does not extend it.
- `PUT /v1/me/player/play` (scope `user-modify-playback-state`, Premium only) with `uris` (tracks) or `context_uri`
  (playlist) and an optional `device_id`; `GET /v1/me/player/devices` (`user-read-playback-state`) lists open devices.
- `GET /v1/search` returns at most 10 items; `GET /v1/me/playlists` (`playlist-read-private`) lists the owner's playlists.

## Goals

- `play … on spotify` finds the item on the engine and starts it on the computer the command came from.
- Songs by default; with the word "playlist", the owner's own playlists first (name match), then public playlists.
- One-time sign-in from the VM's terminal; Settings shows Spotify as connected and when to sign in again.
- Without a Spotify sign-in, or when anything fails, today's behaviour stays: the app opens on the search.

## Non-goals

- Queues, skip, volume, shuffle (the media keys already pause/skip).
- Playing on the phone or a speaker (2b can call the same endpoint later).
- Albums and podcasts.

## Approaches

- **A. The engine does the Spotify part (chosen).** It holds the sign-in, searches, and starts playback on the
  laptop's Spotify; the laptop only opens the app first. Telegram can use the same path in 2b.
- B. The laptop does it in Rust: a sign-in per computer, the secret on both, more Rust, no Telegram.
- C. Search only and open the exact track: no sign-in, but Spotify shows the track without playing it.

## Design

- **Sign-in:** `assistant spotify login` on the VM.
  1. It prints a Spotify link (PKCE, scopes `user-modify-playback-state user-read-playback-state
     playlist-read-private user-read-private`, redirect `http://127.0.0.1:8888/callback`).
  2. The owner opens it in the laptop's browser and approves; the browser lands on a page that doesn't load.
  3. The owner pastes that page's address into a hidden prompt. The engine checks `state`, trades the code for
     tokens and stores the refresh token in the vault (new kind `spotify`) and the sign-in date in `state`.
  - The app's client id (not a secret with PKCE) goes in `config.toml` under `[spotify] client_id`.
- **Finding it:** the command flow already looks up YouTube videos on the engine; `play` on `spotify` does the same
  with Spotify search and adds `uri` (`spotify:track:<22 chars>` or `spotify:playlist:<22 chars>`) and a display
  name to the args. No sign-in or no match: no `uri`, and `say` tells why, like YouTube.
- **Playing:**
  1. The laptop (`run_tool`) checks the `uri` shape and opens it in the Spotify app (`spotify:` link, only when the
     app is installed, as today), so the app is running.
  2. The bar then calls `POST /api/spotify/play {uri, device}` with this computer's name (a small Tauri command).
  3. The engine waits up to about 10 s for that device to appear in Spotify's device list (matched by name, or the
     only open computer), then starts playback there. The bar's result line says "Playing … on Spotify" or why not.
- **Tokens:** access token kept in memory and refreshed when it expires; a new refresh token in a reply replaces
  the stored one. An expired sign-in shows in Settings and `/status` ("sign in to Spotify again").
- **Settings:** a Spotify row: not set up (the command to run), connected (sign in again by `<date>`), or expired.
- **Safety:** the model never writes the `uri`: code builds it from Spotify's answer, and Rust re-checks its shape.
  The token never reaches logs or API output (same rules as the Telegram token).

## Left to the builder

- How names are matched (case- and accent-insensitive "contains" is enough).
- The exact retry timing while the app starts.
