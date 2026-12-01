# Platforms for the command bar: design (short)

Date: 2026-12-01. Follows M6 part 1 (`2026-11-30-m6a-desktop-agent-design.md`). Small change.

## Intent

Commands get a *where*. When the owner names a place ("play Skyfall on Spotify", "search transformers on
GitHub"), the bar goes there. When they don't ("play Skyfall"), it uses a well-known free default for that
kind of task. People are not always specific, so the default matters as much as the named place.

## Goals

- `play` and `search` take an optional platform from a fixed list; each has a default.
- The list (owner's choice, 2026-12-01):

  | Platform | Used for | Link the laptop builds |
  |---|---|---|
  | `youtube` | play (default), video search | play: the found video, else `https://www.youtube.com/results?search_query={q}` |
  | `spotify` | play music when named | the Spotify app `spotify:search:{q}` if Spotify is in the app list, else `https://open.spotify.com/search/{q}` |
  | `google` | search (default) | `https://www.google.com/search?q={q}` |
  | `maps` | directions, places | `https://www.google.com/maps/search/?api=1&query={q}` |
  | `translate` | translate | `https://translate.google.com/?sl=auto&tl={to}&text={q}&op=translate` |
  | `shopee` | shopping | `https://shopee.vn/search?keyword={q}` |
  | `wikipedia` | look up a fact | `https://en.wikipedia.org/w/index.php?search={q}` |
  | `github` | code | `https://github.com/search?q={q}` |

- An unknown platform ("on TikTok") gets a plain refusal naming the known ones, never a guess.
- Offline patterns understand "play X on spotify" and "search X on <platform>" too.

## Non-goals

- Starting a Spotify song for you (needs the Spotify Web API, OAuth and Premium); the app opens on the search.
- Multi-step or complex commands (M7/M8).
- Reading the pages (M8 "ask and answer").

## Approaches

- **A. One platform list used by `play` and `search` (chosen).** The list is one JSON file in the repo; the
  engine reads it for the AI's choices, the laptop compiles it in to build links. The AI picks a name; code
  builds and checks the link. A new platform is one line.
- B. One tool per platform: simplest per tool, but 7 more tools lengthen every prompt and every new
  platform means code in three places.
- C. The engine builds the link and the laptop checks the host: fewer laptop changes, but a link partly
  written by the model is what the M6 design avoids.

## Design

- **The list:** `platforms.json` with, per platform, its kind (`play` or `search` or both) and link template.
  Python loads it; Rust embeds it with `include_str!`. A test on each side checks every template builds a
  link that passes the laptop's URL check, and that both sides read the same names.
- **Tools:** `play_youtube` becomes `play {query, platform?}` (default `youtube`, allowed `youtube`,
  `spotify`); `web_search` becomes `search {query, platform?, to?}` (default `google`, allowed: every
  search-kind platform). `to` is a language code for `translate` only (`^[a-z]{2}(-[A-Z]{2})?$`, default `en`).
  Both stay harmless tier. Old history rows keep their old tool names.
- **The AI prompt** lists the platforms and their defaults, so "how do I get to Ben Thanh market" becomes
  `search` on `maps`, and "play Skyfall" stays `play` on `youtube`.
- **YouTube lookup** (the found video) runs only for `play` on `youtube`; otherwise the engine adds nothing.
- **Laptop:** builds the link from the list and the query (percent-encoded as today), checks it, opens it.
  The `spotify:search:` link is the one non-web link allowed, and only when built by code for `spotify`.
- **Bar and history** need no new UI: the result line names the platform ("Searching Maps for …").

## Left to the builder

- Prompt wording; how patterns spot "on <platform>"; whether Wikipedia follows the query language.
