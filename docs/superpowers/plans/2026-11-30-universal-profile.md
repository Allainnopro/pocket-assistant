# Universal Profile Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** The profile fits anyone: several levels, a big interest catalogue, 19 formats, and several homes picked from a world place list, with "at home / elsewhere / abroad" worked out at scoring time.

**Architecture:** The engine's profile gains `levels` and `homes`; extraction stores absolute place facts (`mode`, `country`, `region`, `home`) instead of `location_scope`; `rank.location_weight` derives the relative place from the current homes. One migration rebuilds `opportunities` (new kind list, place columns, old tags mapped). The dashboard ships static lists (`app/src/data/`) and one new search control.

**Tech Stack:** Python 3.12, FastAPI, SQLite, pytest · React 19, TypeScript, Vitest, Tailwind/shadcn `components/ui`, `lucide-react` · GeoNames data (CC-BY 4.0).

**Spec:** `docs/superpowers/specs/2026-11-30-universal-profile-design.md`

## Global Constraints

- The 9 existing kinds keep their exact spelling. New list, in this order: `hackathon, ideathon, competition, case_competition, internship, job, job_fair, scholarship, fellowship_grant, award, conference, seminar, workshop_course, exchange, volunteering, mentorship, startup_program, uni_notice, other`.
- `MODES = ("on_site", "remote", "hybrid", "unknown")`; hybrid scores as on-site.
- `REMOTE_SCOPES = ("anywhere", "home_countries", "no")`.
- Home weight: whole number 0..100. Keyword weights unchanged (±1..100). Level UI values: `BOOST = [5, 15, 30]` ("a little / some / a lot").
- Country codes: ISO 3166-1 alpha-2, uppercase; `""` only for an old home whose country couldn't be told.
- The owner's migrated profile and data must score exactly as before (same numbers).
- The system prompt stays byte-identical for the same profile (sorted JSON).
- No new npm or pip dependencies. No network calls from the app for lists.
- UI rule: a selected option looks clearly selected, also when disabled in the dark theme (reuse `ToggleButton` from `Pills.tsx`).
- Free text: added only from an explicit `Add "…"` suggestion row; Enter never adds half-typed text (Enter on a highlighted row picks it).
- `places.json` ≤ 2 MB raw; GeoNames attribution visible in the Location tab.
- Secrets/privacy rules in `CLAUDE.md` unchanged; nothing about the owner (emails, addresses) goes into fixtures beyond what tests already use.
- After any API model change: `assistant api-schema`, then `npm run gen:api` in `app/`.
- Commit messages end with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.

## Review Focus

1. **The owner's real old-shape `profile.toml`** (as in `profile.example.toml`: `level`, `home = "HCMC"`, `[boost] HCMC = 10`, `remote_ok = "vietnam"`, HCMC aliases) loads, saves back through the form, and every stored opportunity keeps its score. → Task 1 and Task 3 tests.
2. **Accents in search:** "sai gon" finds Ho Chi Minh City (via its alternative "Sài Gòn"), "da nang" finds "Đà Nẵng", "ho chi" finds Ho Chi Minh City. → Task 5 test.
3. **Speed:** typing in the place search over ~30k entries never scans with regexes per keystroke; the index is built once, results capped at 8. → Task 5 test (index built once; a query over the full file returns in < 50 ms in Vitest).
4. **Duplicates:** picking an interest, level or place already chosen (any case/accent) does nothing. → Task 6 and Task 8 tests.
5. **Bad AI place values:** `country` like `"Vietnam"`, `"vn "`, `""`; `home` not among the profile's homes; `mode` hybrid. Normalised (`"VN"` from `"vn "`, otherwise None) with no retry and no crash. → Task 2 test.

---

### Task 1: Profile shape: levels, homes, remote scopes (engine)

**Files:**
- Modify: `src/assistant/profile.py`
- Modify: `profile.example.toml`
- Test: `tests/test_profile.py`

**Interfaces:**
- Produces:
  - `@dataclass(frozen=True) class Home: name: str; country: str; weight: int; area: str = "city"` (`area` in `("city", "region", "country")`, from the place list; old converted homes are `"city"`).
  - `Profile` fields: `levels: tuple[str, ...]` (replaces `level`), `homes: tuple[Home, ...]` (replaces `home`), `remote_ok` in `REMOTE_SCOPES`. Keep `spellings(keyword)`. Add `Profile.home_names -> tuple[str, ...]` property.
  - `profile_dict(profile) -> dict` keys: `levels, interests, open_to, homes: [{name, country, weight, area}], outside_home, remote_ok, keywords, aliases, filter`.
  - `profile_toml(data) -> str` writes `[me] levels = [...]` and one `[[location.homes]]` table per home (keys `name, country, weight, area`), after `[location]`'s scalar keys.

- [ ] **Step 1: Write the failing tests** in `tests/test_profile.py`:
  - `test_old_shape_converts`: old text `[me] level = "student"`, `[location] home = "HCMC"`, `remote_ok = "vietnam"`, `[boost] HCMC = 10, AI = 15`, `[aliases] HCMC = ["Saigon"]` → `levels == ("student",)`, `homes == (Home("HCMC", "VN", 10, "city"),)`, `remote_ok == "home_countries"`, `"HCMC" not in boost`, `aliases["HCMC"] == ("Saigon",)`.
  - `test_old_home_without_vietnam_has_blank_country`: `home = "Paris"`, `remote_ok = "anywhere"` → `homes[0].country == ""`, weight 0.
  - `test_new_shape_loads`: two `[[location.homes]]` (HCMC VN 10 city; Sydney AU 5 city) → order kept; `home_names == ("HCMC", "Sydney")`.
  - `test_refuses`: (each a `ConfigError`) both `level` and `levels`; empty `levels`; duplicate home names by fold ("Sydney"/"sydney"); a home name also in `[boost]`; country `"vn"` or `"VNM"`; weight `-1` or `101`; area `"town"`; `remote_ok = "vietnam"` together with `homes` (old value only allowed in the old shape).
  - `test_aliases_may_name_a_home`: `[aliases] Sydney = [...]` with Sydney a home → loads.
  - `test_round_trip`: `load_profile(write(profile_toml(profile_dict(p)))) == p` for the new two-home profile and for the converted old one.

- [ ] **Step 2: Run** `pytest tests/test_profile.py -q` → new tests FAIL.

- [ ] **Step 3: Implement** in `profile.py`: `KEYS["me"] = {"level", "levels", "interests", "open_to"}`, `KEYS["location"] = {"home", "homes", "outside_home", "remote_ok"}`; old shape (`level` and/or `home`) converts as the tests say (country `"VN"` only when `remote_ok == "vietnam"`, else `""`; weight = the home's `[boost]` entry popped, else 0); `home` and `homes` together is an error. Error messages follow the file's existing style (say what to write instead). `known` aliases = boost ∪ penalize ∪ home names.

- [ ] **Step 4: Update callers** that read `profile.level` / `profile.home` so the suite imports: grep `\.level\b|\.home\b|remote_ok` in `src/` and `tests/`. Leave `rank.py` and `extraction.py` logic for Task 2, but make them compile (temporary: `profile.homes[0].name if profile.homes else ""` where `profile.home` was read) so the suite stays green.

- [ ] **Step 5: Update `profile.example.toml`** to the new shape (levels list, two-line comment on homes, `remote_ok = "home_countries"`, HCMC as a home with weight 10, HCMC removed from `[boost]`).

- [ ] **Step 6: Run** `pytest -q` → all pass (known 3.11-only `test_parser::test_unreadable_header…` aside).

- [ ] **Step 7: Commit** `Profile: several levels and homes; old profile.toml still loads`.

### Task 2: Formats and place facts in extraction and scoring (engine, pure)

**Files:**
- Modify: `src/assistant/models.py` (`OPPORTUNITY_KINDS`)
- Modify: `src/assistant/extraction.py` (`Item`, prompt, `system_prompt`, `to_opportunity`, `LOCATION_SCOPES` → `MODES`)
- Modify: `src/assistant/rank.py` (`Opportunity`, `merge`, `location_weight`, module docstring)
- Modify: `src/assistant/pipeline.py:294` (pass home names)
- Modify: `app/src/lib/kinds.ts`
- Test: `tests/test_extraction.py`, `tests/test_rank.py`, `tests/test_kinds_config.py` (or a new `tests/test_kinds_app.py`)

**Interfaces:**
- Consumes: Task 1 `Profile.homes`, `Home`, `home_names`.
- Produces:
  - `extraction.MODES`; `Item` fields `mode: Literal[MODES]`, `country: str | None`, `region: str | None` (≤120 chars, same `_shorten`), `home: str | None`; no `location_scope`.
  - `to_opportunity(item, email, flagged=False, homes: tuple[str, ...] = ()) -> Opportunity`: `home` kept only if in `homes`; `country` normalised `strip().upper()` and kept only if it matches `^[A-Z]{2}$`.
  - `rank.Opportunity` fields `mode, country, region, home` replace `location_scope` (same position order: after `location`).
  - `rank.location_weight(opp, profile) -> tuple[str, int] | None` per spec §7.4 rules 1–5.
  - `kinds.ts` `Kind` union and `KINDS` record cover all 19 kinds.

- [ ] **Step 1: Write the failing tests.**
  - `test_extraction.py`: `Item` refuses `location_scope`; `to_opportunity` normalises country (`"vn "`→`"VN"`, `"Vietnam"`→None, `""`→None) and drops a `home` not in `homes` (Review Focus 5); `system_prompt` JSON contains `"levels"` (list) and `"homes": [{"country": ..., "name": ...}]` and `"remote_ok"`, contains no `"level"`/`"home"` keys, and is byte-identical across two calls; prompt lists every kind in `OPPORTUNITY_KINDS` with a description line `- <kind>:`.
  - `test_rank.py`, with homes HCMC (VN, 10, city), Sydney (AU, 5, city), outside_home −30:
    - `home="Sydney"` on_site → `("at home (Sydney)", 5)`.
    - `home=None`, on_site, `location="Saigon office"`, HCMC alias "Saigon" → HCMC, 10.
    - on_site AU, Melbourne, no home → `("elsewhere in AU", -30)`.
    - on_site `country="ZZ"` → `("abroad", -30)`.
    - hybrid behaves like on_site (one case).
    - remote VN with `remote_ok="home_countries"` → None; remote None with `home_countries` → `("remote outside your home countries", -30)`; remote anything with `anywhere` → None; remote VN with `no` → `("remote", -30)`.
    - unknown mode, no text match → None.
    - country-area home `Home("Vietnam", "VN", 15, "country")`, on_site VN, location "Hanoi" → at home (Vietnam), 15.
    - region-area home `Home("New South Wales", "AU", 5, "region")`, on_site AU, `region="NSW"` with alias "NSW" → at home.
    - stale hint: `home="Berlin"` (not a home) on_site DE → abroad.
    - `outside_home = 0` → elsewhere/abroad return None.
    - `merge`: old unknown place + new on_site VN → takes new's four place fields together; old known place is kept.
  - Kinds consistency: parse the keys of `KINDS` in `app/src/lib/kinds.ts` (regex on `^\s+(\w+): \{ label`) and assert equal, in order, to `OPPORTUNITY_KINDS`.

- [ ] **Step 2: Run** `pytest tests/test_extraction.py tests/test_rank.py tests/test_kinds_config.py -q` → FAIL.

- [ ] **Step 3: Implement.**
  - `OPPORTUNITY_KINDS` = the Global Constraints list.
  - Prompt `# Kinds`: one line per kind; split today's lines so `seminar` = talks, info sessions, webinars; `conference` = multi-talk conferences and summits; `workshop_course` = hands-on workshops, bootcamps, courses; `case_competition` = business case challenges; `competition` = any other contest; `startup_program` = incubators, accelerators, pitch events; `scholarship` = scholarships (university or external); `fellowship_grant`, `award`, `exchange`, `volunteering`, `mentorship` as named; `other` = anything else worth acting on.
  - Prompt `# Fields`: replace `location_scope` with `mode`, `country` (ISO alpha-2 of the venue, or of the only country a remote role is open to; null for worldwide remote or unstated), `region` (state/province as written), `home` (one of the candidate's home names when the venue is in that home, else null). Rubric: "right for one of their levels".
  - `system_prompt` facts: `levels`, `interests`, `open_to`, `homes` (`[{"name", "country"}]`), `remote_ok`.
  - `location_weight`: rule order exactly as spec §7.4; a home matches (rule 1) in this order: valid `home` hint → first home whose spellings appear in `location` or `region` text (existing `_mentions`) → first `area == "country"` home with `country == opp.country`; only for `mode` on_site/hybrid/unknown (a remote item is never "at home"; my ruling: remote is judged by rule 2). Home weight 0 → None. Reasons: `at home (<name>)`, `elsewhere in <CC>`, `abroad`, `remote`, `remote outside your home countries`.
  - `score()`: skip keywords equal to any home name (today it skips `profile.home`).
  - `kinds.ts`: labels and distinct lucide icons for the 10 new kinds (check each icon name exists in the installed `lucide-react`).
  - Update `rank.py`'s module docstring paragraph on the location rule.

- [ ] **Step 4: Run** `pytest -q` and `cd app && npm test` → pass (store tests may still fail on the CHECK; if so, Task 3 fixes them: note which in the report and keep them failing only for the CHECK reason).

- [ ] **Step 5: Commit** `Formats: 19 kinds; places stored as facts and judged against the current homes`.

### Task 3: Database migration, store and opportunities API

**Files:**
- Modify: `src/assistant/store.py` (new `_v10_universal_places`, `MIGRATIONS`, `_save_opportunity` insert/update columns)
- Modify: `src/assistant/engine/api_opportunities.py` (`ROW_COLUMNS`, `OpportunityRow`)
- Modify: `src/assistant/cli.py:163,336` (print `mode`/`country` instead of `location_scope`)
- Modify: `app/src/api/openapi.json`, `app/src/api/schema.d.ts` (regenerated)
- Test: `tests/test_store.py`, `tests/test_opportunities.py`, `tests/test_api_opportunities.py`

**Interfaces:**
- Consumes: Task 2 `rank.Opportunity` fields, `MODES`, `OPPORTUNITY_KINDS`.
- Produces: `opportunities` columns `mode TEXT NOT NULL CHECK (mode IN (...MODES))`, `country TEXT`, `region TEXT`, `home TEXT`; no `location_scope`; `kind` CHECK = 19 kinds. `OpportunityRow` has `mode: str, country: str | None, region: str | None, home: str | None`.

- [ ] **Step 1: Write the failing tests.**
  - `test_store.py::test_v10_maps_old_scopes`: build a v9 database (migrate with `MIGRATIONS[:9]`), insert one row per old `location_scope`, migrate to latest; assert the mapping table in spec §7.4 exactly (`hcmc` → on_site/VN/`HCMC`; `vietnam_other` → on_site/VN/None; `remote_vietnam` → remote/VN/None; `remote_international` → remote/None/None; `abroad` → on_site/`ZZ`/None; `unknown` → unknown/None/None), all other columns, ids and `sightings`/`actions` rows unchanged, indexes `idx_opp_base` and `idx_opp_rank` exist.
  - `test_v10_scores_unchanged` (Review Focus 1): rows of every old scope scored with the OLD code's expected numbers for the owner's old profile (write those expected numbers into the test as constants, computed from today's `rank.py` before you change it in Task 2: run the current `score()` on `git show <Task-1 head>:src/assistant/rank.py` or compute by hand: relevance + HCMC 10 when hcmc, −30 for vietnam_other/abroad/remote_international under `"vietnam"`, 0 for remote_vietnam/unknown) equal the new code's scores with the converted profile.
  - Frozen-list test: the v10 CHECK texts equal `OPPORTUNITY_KINDS` and `MODES` (replace the old `LOCATION_SCOPES` check).
  - A new kind (`scholarship`) saves; API list rows carry `mode/country/region/home`.

- [ ] **Step 2: Run** the three test files → FAIL.

- [ ] **Step 3: Implement `_v10_universal_places`** with SQLite's table-rebuild procedure (sqlite.org/lang_altertable.html §7: create `opportunities_new`, `INSERT … SELECT` with `CASE location_scope …`, drop old, rename, recreate both indexes). Foreign keys are not enabled by the store, so it runs in the normal transactional `Migration`. Frozen text: write the kind and mode lists out literally. Append `Migration("v10: universal kinds and places", _v10_universal_places)`.

- [ ] **Step 4: Update** `_save_opportunity` insert/update, `opportunity_from_row` (works via dataclass fields), API row model, CLI prints. Regenerate: `assistant api-schema`, then `cd app && npm run gen:api`.

- [ ] **Step 5: Run** `pytest -q` and `cd app && npm run verify` → pass.

- [ ] **Step 6: Commit** `Migration v10: 19 kinds and place facts; old tags mapped, scores unchanged`.

### Task 4: Profile API carries levels and homes

**Files:**
- Modify: `src/assistant/engine/api_admin.py` (`ProfileFormIn`, `write_profile_form`)
- Modify: `app/src/api/openapi.json`, `app/src/api/schema.d.ts` (regenerated)
- Modify: `deploy/README.md` (update order note)
- Test: `tests/test_api_admin.py`

**Interfaces:**
- Consumes: Task 1 `profile_dict`/`profile_toml` shapes.
- Produces: `class HomeIn(BaseModel): name: str; country: str; weight: int; area: Literal["city","region","country"]`; `ProfileFormIn` fields `levels: list[str]`, `homes: list[HomeIn]` (replace `level`, `home`); `remote_ok: str`. `ProfileForm` keeps `all_kinds`.

- [ ] **Step 1: Write the failing tests:** GET returns `levels` and `homes` for an old-shape file (converted); PUT with two homes writes `[[location.homes]]` and GET returns them in order; home names are stripped and an alias key `" Sydney "` merges into `Sydney` (as today's home stripping); PUT with old `level`/`home` keys → 422 (an old viewer's save is refused with a clear message, spec "Old viewers"); PUT with a home also a keyword → 400 with `load_profile`'s message.

- [ ] **Step 2: Run** `pytest tests/test_api_admin.py -q` → FAIL.

- [ ] **Step 3: Implement**; strip each home name where today's code strips `home`. Regenerate the schema.

- [ ] **Step 4: `deploy/README.md`:** a short "Updating to the universal profile" note: run `deploy/update.sh` on the VM, then `sudo -u pocket … assistant rescore` once (belt and braces), then rebuild and copy both viewer apps; an old app shows a refused save on the Profile tab until then.

- [ ] **Step 5: Run** `pytest -q` → pass. (`npm run verify` may fail on the profile tabs' types; Tasks 6–8 fix them. Report which.)

- [ ] **Step 6: Commit** `Profile API: levels and homes`.

### Task 5: Bundled lists and offline search

**Files:**
- Create: `scripts/build_places.py`
- Create: `app/src/data/levels.json`, `app/src/data/interests.json`, `app/src/data/places.json`
- Create: `app/src/lib/search.ts`
- Test: `app/src/lib/search.test.ts`, `app/src/data/data.test.ts`
- Modify: `.gitignore` (raw GeoNames downloads, e.g. `scripts/.geonames/`)

**Interfaces:**
- Produces:
  - `levels.json`: `string[]` (~15, spec §7.2).
  - `interests.json`: `{ field: string; items: string[] }[]` (spec §7.2 fields, a few hundred items total).
  - `places.json`: `Place[]` where `type Place = { n: string; c: string; r?: string; a: "city" | "region" | "country"; p: number; alt?: string[] }` (`n` display name, `c` country code, `r` region name for cities, `p` population, `alt` ≤ 6 alternatives).
  - `search.ts`: `foldText(s: string): string` (NFD, strip combining marks, `đ/Đ`→`d`, lowercase); `type Entry<T> = { item: T; keys: string[] }`; `makeIndex<T>(entries: Entry<T>[], rank?: (t: T) => number): Index<T>`; `searchIndex<T>(index: Index<T>, query: string, limit = 8): T[]` — every query word must start a word in one of the item's folded keys; ties by `rank` descending, then shorter key; empty query → `[]`. `loadPlaces(): Promise<Index<Place>>` lazily `import("@/data/places.json")`, builds once, caches the promise. `placeLabel(p: Place, countries: Map<string, string>): string` → "City, Region, Country".

- [ ] **Step 1: Ask before downloading.** The controller confirms with the owner before the script first downloads from `https://download.geonames.org/export/dump/` (`countryInfo.txt`, `admin1CodesASCII.txt`, `cities15000.zip`, ~3 MB). Do not run it before that yes.

- [ ] **Step 2: Write `scripts/build_places.py`** (stdlib only: `urllib.request`, `zipfile`, `csv`, `json`): downloads into `scripts/.geonames/`, writes `app/src/data/places.json` per the `Place` shape: countries (`a: "country"`, population from countryInfo), admin1 (`a: "region"`), cities (`a: "city"`, `r` from admin1). `alt`: from the cities' alternatenames, Latin-script only, length ≥ 3, distinct after folding from `n` and each other, at most 6 (shortest first). Prints entry count and byte size; exits non-zero above 2,000,000 bytes. Run with `python -I scripts/build_places.py`.

- [ ] **Step 3: Write `levels.json` and `interests.json`** (builder's research call; plain strings, no duplicates within a field).

- [ ] **Step 4: Write the failing tests.**
  - `data.test.ts`: each file's shape; no duplicate `foldText` entries within `levels` and within each interest field; `places.json` byte size ≤ 2,000,000; has `{n:"Vietnam", a:"country", c:"VN"}` and a city with `c:"VN"` whose `alt` contains "Sài Gòn" or "Saigon".
  - `search.test.ts` (Review Focus 2, 3): `foldText("Đà Nẵng") === "da nang"`; over the real places index, `"sai gon"`, `"ho chi"` both return Ho Chi Minh City first; `"da nang"` returns Đà Nẵng; `"syd"` returns Sydney before smaller Sydneys (population rank); `loadPlaces()` called twice returns the same index (built once); a query over the full index takes < 50 ms (`performance.now()`); results never exceed the limit.

- [ ] **Step 5: Implement `search.ts`**; run `cd app && npm test` → pass.

- [ ] **Step 6: Commit** `Bundled level, interest and place lists with accent-blind search` (include `places.json` and the script; not the raw downloads).

### Task 6: `SearchList` control

**Files:**
- Create: `app/src/components/profile/SearchList.tsx`
- Test: `app/src/components/profile/searchList.test.tsx`

**Interfaces:**
- Consumes: Task 5 `foldText`.
- Produces:
  ```ts
  type Suggestion = { value: string; label: string; group?: string }
  function SearchList(props: {
    label: string; placeholder?: string; disabled: boolean
    suggest: (query: string) => Suggestion[]       // caller searches (sync)
    chosen: string[]                                // values already picked: shown as ticked, picking again does nothing
    onPick: (s: Suggestion) => void
    allowFree?: boolean                             // adds an `Add "<text>"` row; onPick gets { value: text, label: text }
  }): JSX.Element
  ```
  Chips are rendered by the caller, not by `SearchList`.

- [ ] **Step 1: Write the failing tests:** typing shows suggestions (grouped headings when `group` is set); clicking one calls `onPick` and clears the box; ArrowDown + Enter picks the highlighted row; Enter with nothing highlighted does nothing (no free text added); `allowFree` shows `Add "Underwater basket weaving"` last and picking it calls `onPick` with that text; a suggestion whose folded value is in `chosen` shows as selected (`aria-selected`/`data-selected`) and picking it doesn't call `onPick` (Review Focus 4); free text equal (folded) to a chosen value shows no Add row; disabled → input disabled; IME composition Enter ignored.

- [ ] **Step 2: Run** `cd app && npx vitest run src/components/profile/searchList.test.tsx` → FAIL.

- [ ] **Step 3: Implement** on the installed `Command` (`cmdk`) pieces in `components/ui/command.tsx` with `shouldFilter={false}` (the caller filters), list capped by the caller, max height scrollable.

- [ ] **Step 4: Run** the test → pass.

- [ ] **Step 5: Commit** `SearchList: pick from suggestions, explicit free-text row`.

### Task 7: About tab: levels, interests catalogue, formats

**Files:**
- Modify: `app/src/components/profile/AboutTab.tsx`
- Modify: `app/src/components/profile/tabs.test.tsx`

**Interfaces:**
- Consumes: Task 4 `ProfileFormData` (`levels`, `open_to`, `all_kinds`), Task 5 data + `makeIndex/searchIndex`, Task 6 `SearchList`, `ToggleButton`, `TagInput`'s chip look (extract a small `Chips` component into `TagInput.tsx` and reuse it; `TagInput` keeps its behaviour for "also matches" and Advanced).

- [ ] **Step 1: Write the failing tests:** Levels: search "under" → pick "Undergraduate" → saved `levels` gains it; a free-text level is addable; removing the last level is blocked (button disabled, at least one level stays, matching the engine rule); an old value like "fresher" shows as its own chip. Interests: search "fin" shows Finance under its field heading; "Browse" shows every field with `ToggleButton`s, clicking toggles membership, selected ones look selected when disabled. Show me: search "schol" → Scholarship; chips use `KINDS` labels and icons; no free-text row.

- [ ] **Step 2: Run** → FAIL. **Step 3: Implement.** **Step 4: Run** `cd app && npm test` → pass.

- [ ] **Step 5: Commit** `About you: several levels, interest catalogue, 19 formats`.

### Task 8: Location tab: several homes from the place list

**Files:**
- Modify: `app/src/components/profile/LocationTab.tsx`
- Create: `app/src/components/profile/HomeChip.tsx`
- Modify: `app/src/components/profile/KeywordsTab.tsx:73` (drop the `f.home` alias special case: a home is never a keyword now)
- Modify: `app/src/components/profile/tabs.test.tsx`

**Interfaces:**
- Consumes: Task 4 `homes`, Task 5 `loadPlaces`, `placeLabel`, Task 6 `SearchList`, `BOOST`/`LEVEL_LABELS`/`nearest` from `lib/levels.ts`, the keyword chip popover pattern from `KeywordChip.tsx`.
- Produces: `HomeChip({ home, main, aliases, onChange, onAliases, onMakeMain, onRemove, disabled })`.

- [ ] **Step 1: Write the failing tests:**
  - Add step (same as keywords, owner feedback A2): search "sydney" → pick "Sydney, New South Wales, Australia" → choose a level → `Add` → `homes` gains `{name:"Sydney", country:"AU", area:"city", weight:<level>}` and `aliases.Sydney` = the place's `alt`; no level chosen → Add disabled.
  - Picking a place whose name (folded) is already a home → nothing added (Review Focus 4).
  - Chip popover: change level (weight shown as nearest level, unchanged until clicked, as keywords), edit "also matches", "Make main" moves it first, Remove drops it and its aliases.
  - First chip is marked "Main".
  - A home with `country === ""` shows "Pick this place again".
  - Remote pills: Anywhere / Only in my home countries / No → `anywhere` / `home_countries` / `no`.
  - Attribution text "Places: GeoNames (CC-BY 4.0)" with a link to geonames.org is visible.
  - The places file loads only when the Location tab opens (mock `loadPlaces`, assert not called before).

- [ ] **Step 2: Run** → FAIL. **Step 3: Implement.** **Step 4: Run** `cd app && npm run verify` → pass.

- [ ] **Step 5: Commit** `Location: several homes picked from the world place list`.

### Task 9: Docs and final checks

**Files:**
- Modify: `CLAUDE.md` (roadmap: "universal profile" done line under Next up; Layout: `app/src/data/`, `scripts/build_places.py`)
- Modify: `docs/superpowers/specs/2026-11-30-universal-profile-design.md` (record the rulings made during the build: `Home.area`, reason texts with country codes, remote never "at home")

- [ ] **Step 1: Edit the docs.**
- [ ] **Step 2: Run** `pytest -q` and `cd app && npm run verify` → pass; paste the counts in the report.
- [ ] **Step 3: Commit** `Docs: universal profile`.
