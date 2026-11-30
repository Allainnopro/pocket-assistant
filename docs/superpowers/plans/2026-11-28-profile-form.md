# Profile Form Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Replace the raw `profile.toml` editor in Settings with a tabbed, autosaving form (About you · Location · Keywords · Advanced), backed by a structured profile API where the engine writes the file.

**Architecture:** The engine gains `profile_dict()`/`profile_toml()` (Profile ⇄ JSON ⇄ TOML text) and `GET`/`PUT /api/profile`. The PUT turns JSON into TOML text and saves it through the same staged, locked, validated path as the existing `PUT /api/profile/text`. The dashboard gets one hook, `useProfileForm()`, which owns loading, local edits and debounced newest-wins autosave, plus four tab components. The raw editor moves under Advanced.

**Tech Stack:** Python 3.12 (FastAPI, pydantic, tomllib), React 19 + react-query + Vitest.

**Spec:** `docs/superpowers/specs/2026-11-28-profile-form-design.md`

## Global Constraints

- No new dependencies: no Python packages, no npm packages (a popover is built from existing `components/ui` pieces or a small positioned panel; no `@radix-ui/react-popover`).
- Levels: boost *a little / some / a lot* = **5 / 15 / 30**; penalty = **−5 / −15 / −30**. Outside home: *Don't mind / Prefer home / Home only* = **0 / −30 / −100**. Remote: *Anywhere / Vietnam only / No remote* = `"anywhere"` / `"vietnam"` / `"no"`. Level pills: `student`, `intern`, `fresher`, `junior`.
- A stored value with no matching pill is **shown as the nearest pill (or an extra selected pill for `level`) and sent back unchanged** until the owner picks another value.
- Aliases are one list per word (the file's `[aliases]` table). The writer drops aliases whose word is no longer a keyword or the home city. Renaming home carries its aliases to the new name.
- The writer quotes every TOML key and string. Section order: `[me]`, `[location]`, `[boost]`, `[penalize]`, `[aliases]`, `[filter]`.
- `PUT /api/profile`: 400 with `load_profile`'s message, 422 for a bad shape, 413 above the existing 65,536-byte text limit; success publishes `profile_changed`. Any paired device. Last save wins (no version field).
- Autosave: one `PUT` ~**1000 ms** after the last edit; never two requests in flight; edits made during a save trigger exactly one follow-up save. Status copy exact: `Saving…`, `Saved ✓`, `Couldn't save: <reason>`.
- Offline (`useOnline()` false): every form control disabled.
- Commit messages end with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.
- Checks: Python `.venv/Scripts/python -m pytest -q -p no:cacheprovider` (one known 3.11-only failure: `tests/test_parser.py::test_unreadable_header_makes_to_me_unknown_not_false`); dashboard `cd app && npm run verify`; after API changes `.venv/Scripts/assistant api-schema` then `cd app && npm run gen:api`.

## Review Focus

1. **The owner's real profile** (HCMC as both home and a +10 boost keyword with aliases; weights 10/15/20/30): opening the form and changing one unrelated thing must leave every other value in the file unchanged. Covered by Task 1 "round trip keeps odd weights and shared home aliases" and Task 3 "an untouched odd weight is sent back unchanged".
2. **Fast typing in tags or pills**: one request after the pause, never overlapping. Covered by Task 3 "edits during a save trigger one follow-up save".
3. **A refused save** (e.g. the same word in boost and penalty): the owner's values stay on screen with the engine's reason. Covered by Task 3 "a refused save keeps the values and shows the reason".
4. **Removing a keyword or clearing home that has aliases**: the save succeeds and the orphan aliases are gone. Covered by Task 1 "orphan aliases are dropped".
5. **Keywords with TOML-special characters or Vietnamese text** (`C++`, `TP.HCM`, `Sài Gòn`): saved and reloaded intact. Covered by Task 1 "special keys and Vietnamese round-trip".

---

### Task 1: Profile ⇄ JSON ⇄ TOML in the engine

**Files:**
- Modify: `src/assistant/profile.py`
- Test: `tests/test_profile.py`

**Interfaces:**
- Produces:
  - `profile_dict(profile: Profile) -> dict`, the spec's JSON shape: `level`, `interests`, `open_to`, `home`, `outside_home`, `remote_ok`, `keywords: [{"word", "weight"}]` (boosts then penalties, file order kept), `aliases: {word: [..]}`, `filter: {drop_sender_domains, drop_subject_patterns, drop_promotions}`.
  - `profile_toml(data: dict) -> str`: writes the TOML text; positive weights go to `[boost]`, negative to `[penalize]`; drops orphan aliases; quotes every key and string.

- [ ] **Step 1: Write the failing tests**

```python
def test_round_trip_keeps_odd_weights_and_shared_home_aliases(tmp_path):
    original = load_profile(ROOT / "profile.example.toml")
    text = profile_toml(profile_dict(original))
    (tmp_path / "profile.toml").write_text(text, encoding="utf-8")
    assert load_profile(tmp_path / "profile.toml") == original

def test_orphan_aliases_are_dropped(tmp_path):
    data = profile_dict(load_profile(ROOT / "profile.example.toml"))
    data["keywords"] = [k for k in data["keywords"] if k["word"] != "HCMC"]
    data["home"] = ""
    reloaded = _load(tmp_path, profile_toml(data))
    assert "HCMC" not in reloaded.aliases

def test_special_keys_and_vietnamese_round_trip(tmp_path):
    data = profile_dict(load_profile(ROOT / "profile.example.toml"))
    data["keywords"] += [{"word": "C++", "weight": 5}, {"word": "TP.HCM", "weight": -5}]
    data["aliases"]["TP.HCM"] = ["Sài Gòn"]
    reloaded = _load(tmp_path, profile_toml(data))
    assert reloaded.boost["C++"] == 5 and reloaded.penalize["TP.HCM"] == -5
    assert reloaded.aliases["TP.HCM"] == ("Sài Gòn",)

def test_sections_come_in_a_fixed_order():
    text = profile_toml(profile_dict(load_profile(ROOT / "profile.example.toml")))
    order = [text.index(s) for s in ("[me]", "[location]", "[boost]", "[penalize]", "[aliases]", "[filter]")]
    assert order == sorted(order)
```

- [ ] **Step 2: Run them to verify they fail.** Run: `.venv/Scripts/python -m pytest tests/test_profile.py -k "round_trip or orphan or special or fixed_order" -v`. Expected: FAIL with `ImportError: cannot import name 'profile_dict'`.
- [ ] **Step 3: Implement** `profile_dict` and `profile_toml` in `profile.py`. String escaping: TOML basic strings (`"` and `\` escaped, plus control characters as `\uXXXX`). An empty `[boost]`/`[penalize]`/`[aliases]` is written as an empty section.
- [ ] **Step 4: Run the full suite.** Run: `.venv/Scripts/python -m pytest -q -p no:cacheprovider`. Expected: all pass except the known 3.11 failure.
- [ ] **Step 5: Commit** (`git add src/assistant/profile.py tests/test_profile.py`; subject: `Write profile.toml from a structured profile`).

### Task 2: `GET` and `PUT /api/profile`

**Files:**
- Modify: `src/assistant/engine/api_admin.py`, `tests/test_api_contract.py` (`SPEC_ROUTES`), `app/src/api/openapi.json`, `app/src/api/schema.d.ts` (regenerated)
- Test: `tests/test_api_admin.py`

**Interfaces:**
- Consumes: `profile_dict`, `profile_toml` (Task 1); the existing `_writing` lock and the staged write in `write_profile`.
- Produces:
  - `GET /api/profile` → `ProfileForm` (the JSON shape plus `all_kinds: list[str]` = `OPPORTUNITY_KINDS`); 422 with the parser's message if the file is broken.
  - `PUT /api/profile` with `ProfileForm` minus `all_kinds` → 200 with the saved `ProfileForm`.
  - A shared helper `_save_profile_text(ctx: ApiContext, text: str) -> None` (raises the same HTTPExceptions as today), now used by both `PUT /api/profile/text` and `PUT /api/profile`.

- [ ] **Step 1: Write the failing tests**

```python
def test_get_profile_returns_the_form_and_all_kinds(tmp_path): ...   # level "student", all_kinds == list(OPPORTUNITY_KINDS)
def test_put_profile_saves_and_sends_profile_changed(tmp_path): ...  # change level -> file has level = "intern"; bus saw profile_changed
def test_put_profile_with_a_word_in_both_lists_is_refused(tmp_path): ...  # AI +15 and AI -5 -> 400, detail mentions both lists, file unchanged
def test_put_profile_with_a_bad_shape_is_422(tmp_path): ...           # weight "lots" -> 422
def test_put_profile_with_an_unknown_kind_is_400(tmp_path): ...       # open_to ["party"] -> 400
def test_put_profile_over_the_size_limit_is_413(tmp_path): ...       # 70,000 chars of interests -> 413
def test_get_profile_on_a_broken_file_is_422(tmp_path): ...          # profile.toml "level = [" -> 422 with the parser message
def test_text_and_form_saves_share_the_lock(tmp_path): ...            # the race test from Task 4 of M5, run against PUT /api/profile
```

- [ ] **Step 2: Run them to verify they fail.** Run: `.venv/Scripts/python -m pytest tests/test_api_admin.py -k "profile" -v`. Expected: the new ones FAIL with 404/405.
- [ ] **Step 3: Implement** the pydantic models (`Keyword{word: str, weight: int}`, `ProfileFilter`, `ProfileForm`), the two routes, and extract `_save_profile_text`. Then run `.venv/Scripts/assistant api-schema` and `cd app && npm run gen:api`.
- [ ] **Step 4: Run the checks.** Run: the Python suite and `cd app && npm run verify`. Expected: all pass; `schema.d.ts` lists `/api/profile`.
- [ ] **Step 5: Commit** (subject: `Serve and save the profile as structured data`).

### Task 3: `useProfileForm()`, the dashboard's profile state and autosave

**Files:**
- Create: `app/src/api/useProfileForm.ts`, `app/src/api/useProfileForm.test.tsx`, `app/src/lib/levels.ts` (+ tests in the same test file or `levels.test.ts`)
- Modify: `app/src/api/keys.ts` (`keys.profile`), `app/src/api/events.ts` (`profile_changed` also invalidates `keys.profile`)

**Interfaces:**
- Consumes: `GET`/`PUT /api/profile` (Task 2), `useOnline()`, `useAuth().client`.
- Produces:
  - `levels.ts`: `BOOST = [5, 15, 30]`, `PENALTY = [-5, -15, -30]`, `OUTSIDE_HOME = [0, -30, -100]`, `LEVEL_LABELS = ["a little", "some", "a lot"]`, and `nearest(value: number, options: number[]): number`.
  - `type ProfileFormData = components["schemas"]["ProfileForm"]` (from the regenerated `schema.d.ts`).
  - `useProfileForm(): { form: ProfileFormData | undefined; status: "idle" | "saving" | "saved" | { error: string }; update(change: (f: ProfileFormData) => ProfileFormData): void; flush(): Promise<void>; disabled: boolean }`. `update` changes local state at once and schedules the debounced save. `flush` saves pending edits now (used before opening Advanced).

- [ ] **Step 1: Write the failing tests** (fake timers, `test/fakeFetch`)

```tsx
test("one save about a second after the last edit", ...)            // 3 updates within 500 ms -> exactly 1 PUT after 1000 ms
test("edits during a save trigger one follow-up save", ...)        // PUT pending, 2 more updates -> after it resolves exactly 1 more PUT, never 2 in flight
test("a refused save keeps the values and shows the reason", ...)  // 400 {detail} -> form keeps edit; status.error == detail
test("an untouched odd weight is sent back unchanged", ...)        // GET has HCMC 10; edit level only -> PUT body still has HCMC 10
test("controls are disabled offline and nothing is sent", ...)     // useOnline false -> disabled true; update is a no-op
test("another device's save refreshes only without pending edits", ...)
test("nearest picks the closest option, ties to the larger magnitude", ...)  // nearest(10, BOOST) == 15; nearest(-20, PENALTY) == -30; nearest(-20, OUTSIDE_HOME) == -30
```
Ties in `nearest` go to the larger magnitude (10 → 15, −20 → −30). That's the spec's "nearest", made explicit.

- [ ] **Step 2: Run them to verify they fail.** Run: `cd app && npx vitest run src/api/useProfileForm.test.tsx`. Expected: FAIL, module not found.
- [ ] **Step 3: Implement** `levels.ts` and `useProfileForm.ts`. Use a ref for "in flight" and "dirty since last send"; a `setTimeout` debounce cleared on each update.
- [ ] **Step 4: Run the checks.** Run: `npm run verify`. Expected: all pass.
- [ ] **Step 5: Commit** (subject: `Keep the profile form's state and autosave it, newest edit wins`).

### Task 4: About you and Location tabs

**Files:**
- Create: `app/src/components/profile/Pills.tsx`, `app/src/components/profile/TagInput.tsx`, `app/src/components/profile/AboutTab.tsx`, `app/src/components/profile/LocationTab.tsx`, `app/src/components/profile/tabs.test.tsx`

**Interfaces:**
- Consumes: `useProfileForm()`, `levels.ts` (Task 3).
- Produces:
  - `Pills<T>({ options: {value: T; label: string}[]; value: T | T[]; onChange; multiple?: boolean; disabled })`, with `aria-pressed` on each pill;
  - `TagInput({ values: string[]; onChange; placeholder; disabled })`: Enter adds a trimmed non-empty tag, ignoring case-insensitive duplicates; × removes it.

- [ ] **Step 1: Write the failing tests**

```tsx
test("level pills; an unknown stored level shows as an extra selected pill", ...)
test("interests: Enter adds a tag, x removes it, duplicates ignored", ...)
test("show-me pills come from all_kinds", ...)
test("home spellings edit the shared aliases list; renaming home carries them", ...)
test("outside home shows the nearest pill for -20 and sends -20 back if untouched", ...)
```

- [ ] **Step 2: Run them to verify they fail.** Run: `npx vitest run src/components/profile/tabs.test.tsx`. Expected: FAIL.
- [ ] **Step 3: Implement** the four components with the existing `Button`/`Input` styles.
- [ ] **Step 4: Run the checks.** Run: `npm run verify`. Expected: PASS.
- [ ] **Step 5: Commit** (subject: `Profile form: About you and Location tabs`).

### Task 5: Keywords tab with chip popovers

**Files:**
- Create: `app/src/components/profile/KeywordsTab.tsx`, `app/src/components/profile/KeywordChip.tsx`, `app/src/components/profile/keywords.test.tsx`

**Interfaces:**
- Consumes: `Pills`, `TagInput` (Task 4); `useProfileForm()`, `levels.ts` (Task 3).

- [ ] **Step 1: Write the failing tests**

```tsx
test("boost and penalty clouds show each keyword with its level label", ...)   // AI · some, Senior · a lot
test("adding a keyword starts at 'some' in its cloud", ...)                     // +15 / -15
test("a word already in the other cloud is refused with the reason", ...)       // case-insensitive
test("the popover changes level, edits spellings, and removes the keyword", ...)
test("HCMC's spellings are the same list as on the Location tab", ...)
test("Escape or a click outside closes the popover", ...)
```

- [ ] **Step 2: Run them to verify they fail.** Run: `npx vitest run src/components/profile/keywords.test.tsx`. Expected: FAIL.
- [ ] **Step 3: Implement** the chip clouds and the popover. The popover is a small panel anchored under the chip, closing on Escape or an outside click, with focus moved into it for keyboard use.
- [ ] **Step 4: Run the checks.** Run: `npm run verify`. Expected: PASS.
- [ ] **Step 5: Commit** (subject: `Profile form: Keywords tab with chip popovers`).

### Task 6: Advanced tab and the Settings wiring

**Files:**
- Create: `app/src/components/profile/AdvancedTab.tsx`, `app/src/components/profile/ProfileForm.tsx`
- Modify: `app/src/views/Settings.tsx` (the profile section becomes `<ProfileForm/>`; the raw editor code moves into `AdvancedTab`), `app/src/views/Settings.test.tsx`

**Interfaces:**
- Consumes: everything above; the existing raw-editor behaviour and tests (Task 9 of M5).
- Produces: `ProfileForm`, using the existing `components/ui/tabs` (About you · Location · Keywords · Advanced) with the status text top-right.

- [ ] **Step 1: Write/move the failing tests**

```tsx
test("the four tabs render and the status shows Saving… then Saved ✓", ...)
test("opening Advanced flushes pending edits first", ...)
test("filter: blocked domains and subject phrases as tags; promotions toggle", ...)
test("the raw profile.toml editor still saves and shows parser errors", ...)   // existing tests, moved
```

- [ ] **Step 2: Run them to verify they fail.** Run: `npx vitest run src/views/Settings.test.tsx`. Expected: FAIL.
- [ ] **Step 3: Implement** and remove the old inline raw editor from `Settings.tsx`.
- [ ] **Step 4: Run all checks.** Run: `npm run verify`. Expected: PASS.
- [ ] **Step 5: Commit** (subject: `Settings: the profile becomes a tabbed form; raw file under Advanced`).

### Task 7: M5 follow-ups — DONE in PR #7 (merged 2026-11-28 by the PC session); skip

(Kept for the record.)

**Files:**
- Modify: `src/assistant/vault.py` (`saved_where() -> str`), `src/assistant/cli.py` (the three "Saved to Windows Credential Manager" lines and the `set-key` docstring use it), `deploy/README.md`, tests in `tests/test_file_keyring.py` or `tests/test_vault.py`

**Interfaces:**
- Produces: `saved_where() -> str`, returning `"Windows Credential Manager"` on win32, else the active `FileKeyring`'s path (`str(keyring.get_keyring().path)`).

- [ ] **Step 1: Write the failing test.** `test_set_key_on_linux_names_the_secrets_file` (POSIX-only skip as in M5): output contains `secrets.json` and not "Windows Credential Manager".
- [ ] **Step 2: Run it to verify it fails** (on Linux CI/Docker; on Windows it is skipped). Run: `.venv/Scripts/python -m pytest tests/test_file_keyring.py -v`.
- [ ] **Step 3: Implement**, and edit `deploy/README.md`:
  - firewall recovery: a temporary rule allowing source `35.235.240.0/20` on `tcp:22` (Google's browser-SSH range), deleted afterwards;
  - a "sudo over Tailscale SSH" step adding `/etc/sudoers.d/90-tailscale-ssh` with `<user> ALL=(ALL) NOPASSWD:ALL`, then `sudo chmod 440 …` and `sudo visudo -c`.
- [ ] **Step 4: Run the Python suite.** Expected: PASS.
- [ ] **Step 5: Commit** (subject: `Say where set-key saved on Linux; fix the VM recovery and sudo notes`).

### Task 8: Click-through before merge (owner and agent)

- [ ] Dev engine on a copy of `profile.example.toml` plus the debug app (as in M5's click-through). Change level, add and remove interests, toggle kinds, edit HCMC spellings from both tabs, add `C++`, try a duplicate across clouds, go offline, open Advanced.
- [ ] Check after each step: `profile.toml` reloads with `load_profile`, and only the edited values changed.
