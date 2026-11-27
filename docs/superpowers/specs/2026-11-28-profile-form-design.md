# Profile form: edit preferences without touching TOML

**Status:** design agreed with the owner in conversation on 2026-11-28. This spec is waiting for the owner's review.
**Builds on:** M5 (`2026-11-26-m5-cloud-engine-design.md` §8.5: `GET`/`PUT /api/profile/text` and the raw editor in Settings).

## 1. Why

In the M5 click-through the owner judged the raw `profile.toml` editor unusable for anyone, themselves included: "I wouldn't even look at this and start changing my profile." They want to pick and type their preferences the way other apps allow, with the app writing `profile.toml` in the background. The engine is on a VM now, so the dashboard is the only practical place to edit the profile.

### Success criteria

| Measure | Target |
|---|---|
| Changing any preference | Possible without seeing TOML |
| A change reaches the rankings | Saved within ~1 s of the last edit; re-ranked by the engine's existing watcher within 30 s |
| A refused change | Shown with the engine's reason; nothing half-saved |
| A profile edited by hand in TOML | Still loads in the form; values it can't show as levels are kept until changed |

## 2. Decisions (owner's choices unless marked)

| # | Decision | Why |
|---|---|---|
| P1 | **Keyword weights as simple levels:** *a little / some / a lot*, saved as ±5 / ±15 / ±30. Rejected: sliders, number boxes. | Understandable without knowing the scoring. |
| P2 | **Layout B: four tabs (About you · Location · Keywords · Advanced), toggle pills, autosave (no Save button).** Rejected: one long page with a Save button. | Feels like phone settings. |
| P3 | **Keywords as a chip cloud; clicking a chip opens a small popover** with its level, its other spellings ("also matches") and Remove. Rejected: one row per keyword. | Compact; details on demand. |
| P4 | **Approach A: a structured profile API; the engine writes the file.** Rejected: building TOML in the browser (new JS library, duplicated rules); one endpoint per field (8 routes, edits can interleave). | The engine stays the single owner of the profile rules; no new dependencies. |

## 3. Approaches

| | A. Structured API (chosen) | B. TOML built in the browser | C. Per-field endpoints |
|---|---|---|---|
| How | `GET`/`PUT /api/profile` as JSON; engine serializes TOML and validates with `load_profile` | Form produces TOML text, sends it to `PUT /api/profile/text` | `PATCH /api/profile/<field>` per control |
| Costs | A small TOML writer + tests in Python | A new npm TOML library; rules in two places | ~8 routes; concurrent saves can leave a mix |

## 4. Goals

1. Settings' profile area becomes a tabbed form with autosave, as below.
2. `GET /api/profile` returns the profile as JSON; `PUT /api/profile` replaces it, validated by the engine with the same rules `load_profile` applies today.
3. The engine writes `profile.toml` from the structured profile (a small writer for this fixed layout), atomically, under the existing write lock, and publishes `profile_changed`.
4. The raw `profile.toml` editor stays, under **Advanced**, unchanged in behaviour.
5. Three small M5 follow-ups ride along (§7).

## 5. Non-goals

- Changing the scoring itself, the kinds list, or `config.toml` settings.
- Keeping hand-written comments in `profile.toml` once the form saves: the form owns the file from then on (the raw editor still works for people who want comments).
- Undo/history of profile versions.
- Suggesting interests or keywords automatically (could come with M8's AI features).

## 6. Anti-goals

- A save that changes the file in a way the form didn't show (e.g. rounding an untouched keyword's weight).
- Two copies of the profile rules that can disagree (the dashboard must not re-implement validation beyond simple UI limits).
- Autosave hammering the engine (one request per typed character) or racing (an older save landing after a newer one).
- Losing an edit silently when the engine is offline or refuses it.

## 7. How it works

### 7.1 The profile as JSON

```json
{
  "level": "student",
  "interests": ["machine learning", "LLM apps"],
  "open_to": ["hackathon", "ideathon", "competition", "internship", "uni_notice"],
  "home": "HCMC",
  "outside_home": -30,
  "remote_ok": "vietnam",
  "keywords": [
    {"word": "AI", "weight": 15},
    {"word": "HCMC", "weight": 10},
    {"word": "Senior", "weight": -30}
  ],
  "aliases": {"HCMC": ["Hồ Chí Minh", "Saigon"]},
  "filter": {"drop_sender_domains": [], "drop_subject_patterns": [], "drop_promotions": false}
}
```

- **Weights travel as numbers.** Positive weight = boost, negative = penalty. The levels are a UI mapping: ±5 / ±15 / ±30. A keyword whose stored weight isn't one of those (e.g. HCMC +10 from a hand edit) is *shown* as the nearest level and *sent back unchanged* unless the owner changes that chip (anti-goal: no silent rewrites).
- **Aliases are one list per word**, exactly like the file's `[aliases]` table (my call). A word that is both the home city and a keyword (HCMC in the owner's profile) has one shared list; the form shows the same list on the home field and on the keyword chip, and editing either edits it.
- **Orphan aliases are dropped by the writer** (my call): when a keyword is removed or home is cleared, its spellings go with it, so a save can never fail on "[aliases] match no keyword". Renaming the home city carries its spellings to the new name. Keyword chips aren't renamed: remove and add.
- **Values the form can't show as a pill are kept** (my call, the same rule everywhere): an odd weight (±10, ±100), an odd `outside_home`, or a `level` that isn't one of the four (shown as an extra selected pill with its own text) round-trip unchanged until the owner picks something else.
- **Last save wins between devices** (my call): single user, whole-profile `PUT`, no version field. The other device refetches on `profile_changed` when it has no pending edits.
- **The writer quotes every TOML key and string** (my call), so keywords like `C++` or `TP.HCM` and Vietnamese text are always valid.
- `kinds` for the "Show me" pills come from the engine (`OPPORTUNITY_KINDS`), included in the `GET` response as `"all_kinds": [...]` so the dashboard never hard-codes them (my call).

### 7.2 The engine

- `GET /api/profile` (any paired device): reads `profile.toml` with `load_profile` and returns the JSON above plus `all_kinds`. A broken file gives 422 with the parser's message (the Advanced raw editor is how to fix it).
- `PUT /api/profile` (any paired device): body is the JSON above (pydantic model, shape and type checks). The engine turns it into TOML text with a new pure function `profile_toml(profile_dict) -> str` (fixed section order: `[me]`, `[location]`, `[boost]`, `[penalize]`, `[aliases]`, `[filter]`; proper string escaping), then saves it **through the same staged-write path as `PUT /api/profile/text`**: write `profile.toml.new`, validate with `load_profile`, `os.replace`, under the same lock, then publish `profile_changed`. One save path, one set of rules (my call).
- Errors: 400 with the `load_profile` message (e.g. a keyword in both boost and penalize), 422 for shape errors, 413 if the produced text exceeds the existing 64 KB limit.
- Test: for every valid profile, `load_profile(profile_toml(p))` round-trips to the same `Profile` (property-style over a few hand-built profiles plus `profile.example.toml`).

### 7.3 The form (dashboard, Settings)

```
Settings › Profile
[ About you ] [ Location ] [ Keywords ] [ Advanced ]           Saved ✓
```

- **About you:** level as four pills (student / intern / fresher / junior); interests as tags (type + Enter, × to remove); "Show me" toggle pills for `all_kinds`.
- **Location:** home city text plus its "also matches" tags; Remote pills *Anywhere / Vietnam only / No remote*; Outside home pills *Don't mind (0) / Prefer home (−30) / Home only (−100)* (a stored value that isn't one of these is shown as the nearest and kept unless changed — same rule as weights) (my call).
- **Keywords:** (the home city's chip, when it is also a keyword, shares its spellings with the Location tab) two chip clouds, *Boost — show these higher* and *Penalty — show these lower*, each with "+ add". Clicking a chip opens a popover: level pills (a little / some / a lot), "also matches" tags, *Remove keyword*. Adding a keyword that already exists in the other cloud is refused in the UI with the reason (the engine would refuse it too).
- **Advanced:** the filter (blocked sender domains as tags, subject phrases as tags, a "Skip Gmail's Promotions tab" toggle) and the existing raw `profile.toml` editor.
- **Autosave:** each change updates the form at once and schedules one `PUT` ~1 s after the last edit (debounced). Only the newest save may land: an in-flight save is followed by one more if edits happened meanwhile (no overlapping requests). Status in the top right: *Saving… / Saved ✓ / Couldn't save: <reason>*. A refused save keeps the owner's values on screen with the reason; the next edit retries.
- **Offline:** all controls disabled (`useOnline()`), like other actions. Unsaved edits aren't kept across a reload (my call: autosave leaves a ~1 s window, and nothing can be edited offline).
- **Another device saved:** on `profile_changed`, the form refetches only if it has no pending edits.
- **Duplicate keywords:** the UI does a simple case-insensitive check across both clouds; the engine's accent-folding check is the authority and its 400 message is shown if the UI misses one (my call).
- **Raw editor and form:** switching to Advanced flushes pending form edits first; a raw save triggers `profile_changed`, so the form tabs refetch (my call).

### 7.4 Ride-along M5 follow-ups

- `assistant set-key` prints "Saved to Windows Credential Manager" on Linux; say "saved to <secrets.json path>" there.
- `deploy/README.md` recovery: browser SSH needs a temporary rule allowing Google's range `35.235.240.0/20` on tcp:22, not "your IP".
- `deploy/README.md`: document the sudoers drop-in Tailscale SSH needs (`/etc/sudoers.d/90-tailscale-ssh`, `NOPASSWD`), since Google's passwordless sudo doesn't apply over Tailscale SSH.

## 8. Testing

- Python: `profile_toml` round-trip (including the shared HCMC home/keyword aliases, quoted keys like `C++`, Vietnamese text); `GET /api/profile` shape and `all_kinds`; `PUT` good/bad (both-lists clash → 400, unknown kind → 400, bad shape → 422), atomic + `profile_changed`, untouched odd weights and odd level preserved, orphan aliases dropped.
- Dashboard: each tab edits and autosaves one debounced `PUT`; newest-save-wins (no overlap); refused save shows the reason and keeps values; offline disables controls; odd stored weight shown as nearest level and sent unchanged; `profile_changed` refetch only without pending edits; Advanced raw editor still works.
- A click-through like M5's against a dev engine before merge.

## 9. Left to the builder

- Component structure inside Settings (one file per tab is fine), the debounce helper, and popover implementation with existing UI components (check `components/ui` before adding anything; no new npm packages).
- Exact pydantic models and where the routes live (`api_admin.py` next to the text routes is the natural home).
