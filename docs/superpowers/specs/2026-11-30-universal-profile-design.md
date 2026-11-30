# Universal profile: levels, interests, formats and places for anyone

**Status:** design agreed with the owner in conversation on 2026-11-30. Waiting for the owner's review.
**Builds on:** the profile form (`2026-11-28-profile-form-design.md`, merged in PR #9). Owner feedback: `docs/superpowers/notes/2026-11-30-profile-feedback.md` §B.

## 1. Why

The profile form works, but every choice in it assumes an IT/AI student in Ho Chi Minh City: four fixed levels, nine opportunity kinds, one home city, and a "Vietnam" remote option baked into the engine. The owner wants the profile to fit **anyone**: other people may run their own copy of Pocket Assistant later (owner, 2026-11-30: "Others might use it later, so go deep"). So the change goes through the engine, not just the form.

### Success criteria

| Measure | Target |
|---|---|
| A business or design student, anywhere in the world | Can describe themselves fully without free-typing everything: level(s), interests, formats and home(s) are all found in searchable lists |
| Something missing from a list | Can still be added as free text (except formats, §2 U3) |
| The owner's current profile and data | Move over automatically; rankings after the move match today's for the same items (same scores, same order) |
| Search in any list | Suggestions appear as you type, offline, with no network call |

## 2. Decisions (owner's choices unless marked)

| # | Decision | Why |
|---|---|---|
| U1 | **Each person runs their own copy** (own VM, Gmail, profile). No shared accounts. *(My assumption, stated to the owner, not contradicted.)* | Fits M10 installer; no multi-user work. |
| U2 | **Go deep:** location and kind changes reach the engine, the AI prompt and the database, not only the form. | Others may use it. |
| U3 | **Topics go in Interests; formats go in "Show me".** Interests: a big catalogue plus free text. Show me: a fixed universal list of formats plus "other"; users cannot invent formats. | The AI must answer from a known list; free-form labels would make ranking worse. |
| U4 | **Several homes, in order** (the first is the main one). Each home has its own weight and its own "also matches". | Students who live between countries (the owner: Sydney and HCMC). |
| U5 | **Approach A: the lists ship inside the app** as static data files. The engine keeps only the format list (it already sends it). | Instant offline search; no VM load; no third party sees typing. |
| U6 | **Several levels at once**, from a fixed universal list plus free text. Level goes to the AI only; scoring doesn't use it. *(Owner feedback §B; "AI only" is my call: it matches today.)* | e.g. "undergraduate + intern + junior". |
| U7 | **Adding from a list is by clicking (or arrow keys + Enter on) a suggestion**, Google-style live suggestions. Free text is added through an explicit "Add "…"" row at the end of the suggestions. *(Owner feedback §B; the "Add" row is my call.)* | Avoids half-typed entries being saved by Enter. |

## 3. Approaches

| | A. Lists in the app (chosen) | B. The engine serves the lists | C. Online place API |
|---|---|---|---|
| How | Static JSON in `app/src/data/`, searched in the browser | `GET /api/catalog/...` from the VM | Google Places / Nominatim |
| Gains | Instant, offline, no VM memory | One source; Telegram could reuse | Always current |
| Costs | ~1–2 MB more in the app; a list update needs an app build | VM has 1 GB RAM; each keystroke is a round trip; dead when the VM is offline | Keys, rate limits, typing sent to a third party |

## 4. Goals

1. **Level:** a list (several at once) from a universal level list plus free text.
2. **Interests:** a large, grouped, searchable catalogue across fields plus free text.
3. **Show me:** a widened fixed list of formats (§6.1), each with a label and an icon, in the engine, the AI prompt, the database and the app.
4. **Home:** one or more places picked from a bundled world place list (countries, states/provinces, cities), each with a weight and "also matches" (pre-filled with the place's common alternative names).
5. **Location rules become relative to the user's homes,** not to HCMC/Vietnam: the AI extracts absolute place facts and scoring works out "at home / elsewhere / abroad" from the current homes; `remote_ok` changes (§7.4).
6. **The owner's profile and database migrate automatically**, with rankings unchanged.
7. The existing UI rule holds for every new control: a selected item must look clearly selected, also when disabled in the dark theme.

## 5. Non-goals

- Multi-user accounts, sign-up, or sharing one engine between people.
- Changing the email kinds (`email_kinds.py`: study, uni_admin…), which are still university-flavoured. A later spec can widen them.
- Changing the engine's fixed timezone (`Asia/Ho_Chi_Minh` in `cli.py`/`TIMEZONE`) to follow the main home. Noted as a follow-up for other users.
- Translating the app or the lists into other languages (English only, as the Jarvis plan says).
- Re-extracting old emails with the new formats (costs money; old items keep their kind).
- Live updating of the lists from the internet.

## 6. Anti-goals

- **Rankings shifting for the owner after the migration** with no change on their side.
- **A list the user can't escape:** apart from formats, nothing they need is impossible to enter.
- **The app getting slow:** typing in any search box must not lag (search runs on a pre-built index, results capped).
- **Leaking typing or profile data** to any outside service.
- **Two definitions of the format list** that can disagree (engine, database CHECK, app labels).

## 7. How it works

### 7.1 Formats (`OPPORTUNITY_KINDS`)

The new list, in this order (the 9 existing values keep their exact spelling):

```
hackathon, ideathon, competition, case_competition, internship, job, job_fair,
scholarship, fellowship_grant, award, conference, seminar, workshop_course,
exchange, volunteering, mentorship, startup_program, uni_notice, other
```

- **Labels and icons** live in `app/src/lib/kinds.ts` (icons from the installed `lucide-react`, told apart by shape, never colour, as today). A test checks that `kinds.ts` and the engine list match, as today's test does for the database.
- **"Show me" in the form:** a searchable list of these formats with their labels (the engine already sends `all_kinds`; the labels come from `kinds.ts`).
- **The AI prompt** gets one short line per format, so it can tell close ones apart (e.g. *case_competition: business case challenges; competition: any other contest; startup_program: incubators, accelerators, pitch events*). Exact wording is the builder's.
- **The database:** `opportunities.kind` has a CHECK listing the kinds. A new migration rebuilds the table with the new list (SQLite cannot alter a CHECK). Existing rows keep their kind.
- `scholarship` exists as an email kind too; the two lists stay separate (email kinds describe the whole email, formats describe one item), as today.

### 7.2 Levels and interests

- **Profile shape:** `level` becomes `levels: list[str]` (at least one). The loader still accepts the old single `level = "student"` string and turns it into `["student"]`; the engine writes `levels` from then on.
- **AI prompt:** sends `levels` as a list. The rubric line "right for their level" becomes "right for one of their levels".
- **Level list** (`app/src/data/levels.json`, about 15): high-school student, undergraduate, postgraduate, PhD, intern, apprentice, fresh graduate, junior, mid-level, senior, lead/manager, career changer, freelancer, founder, returning to work. Final wording is the builder's; the old `student`, `intern`, `fresher`, `junior` values must still display sensibly (show them as typed).
- **Interest catalogue** (`app/src/data/interests.json`): grouped by field, broad but specific, a few hundred entries. It covers at least: computer science & IT, engineering, sciences, health & medicine, business, finance & accounting, marketing & media, design & arts, fashion, law & policy, education, social impact, environment, languages & humanities, sports, hospitality & tourism. Which entries is the builder's research call (owner feedback §B), from a broad public source such as university field-of-study lists. The profile still stores plain strings, so catalogue changes never break a profile.

### 7.3 Homes and places

**Profile shape** (in `profile.toml`, written by the engine):

```toml
[location]
outside_home = -30
remote_ok = "home_countries"             # anywhere | home_countries | no

[[location.homes]]
name = "HCMC"                            # the keyword used for matching; spellings in [aliases]
country = "VN"                           # ISO 3166-1 alpha-2
area = "city"                            # city | region | country
weight = 10                              # 0..100; was HCMC's [boost] weight

[[location.homes]]
name = "Sydney"
country = "AU"
area = "city"
weight = 5

[aliases]
HCMC = ["Ho Chi Minh City", "Hồ Chí Minh", "TP.HCM", "TPHCM", "Saigon", "Sài Gòn"]
Sydney = ["Sydney NSW"]
```

- A home can be a city, a state/province, or a whole country (`name = "Vietnam"`, `country = "VN"`).
- The **old shape still loads:** `home = "HCMC"` with `remote_ok = "vietnam"` and `[boost] HCMC = 10` becomes one home (HCMC, VN, weight 10), `remote_ok = "home_countries"`, and HCMC leaves `[boost]`. The country of an old home comes from the place list; if the loader can't tell, it uses `VN` only when `remote_ok` was `"vietnam"`, otherwise the profile loads with `country = ""` and the form asks the user to pick the place again. *(My call: the owner's file is the only old file that exists.)*
- **Names must be unique** across homes and must not also be a `[boost]`/`[penalize]` keyword. The JSON API sends homes as a list of `{name, country, weight}`; the form's popover per home matches the keyword chip popover (level and "also matches").

**Place list** (`app/src/data/places.json`, built once by a script from GeoNames, CC-BY 4.0, attribution shown under Settings › About or in the Location tab footer):
- All countries; first-level divisions (states, provinces); cities with population ≥ 15,000 (GeoNames `cities15000`).
- Each entry: display name, ASCII name, country code, division name, population (for ranking suggestions), and a short list of alternative names (capped, e.g. 6, Latin script plus the local script for the country's own language) to pre-fill "also matches".
- Target size ≤ 2 MB raw before compression; loaded lazily when the Location tab opens. The builder may trim (e.g. fewer alternative names) to meet the target.
- The build script and its source URL are committed (`scripts/build_places.py` or similar) so the list can be rebuilt; the downloaded raw GeoNames files are not committed.

### 7.4 Where an item is, and scoring

*(Changed after the builder check: places are stored as facts, and "at home / abroad" is worked out at scoring time. Tags judged against the homes at extraction time would go stale whenever the user adds or removes a home, and re-extraction costs money.)*

**The AI extracts absolute place facts** per item, replacing `location_scope`:

| Field | Meaning |
|---|---|
| `mode` | `on_site` · `remote` · `hybrid` · `unknown` (hybrid scores as on-site) |
| `country` | ISO 3166-1 alpha-2 of the venue, or of the country a remote role is limited to; null for worldwide remote or when not stated |
| `region` | State/province as written, or null |
| `home` | Which of the user's homes (by `name`) the venue is in, or null. The AI judges this (it knows "District 1" is in HCMC); a value that isn't a current home name is set to null (no retry) |

`location` (city or venue text, as written) stays as today.

**Scoring (`rank.location_weight`) derives the relative place from the current homes:**

1. **At home** (adds that home's weight), judged only for items that are not remote. When `mode` is unknown, the location/region text matching a home's spellings (`name` + aliases, the existing matcher) counts. When `mode` is on-site or hybrid, `home` naming a current home counts, as does a region-area home matched in the region text, or a country-area home whose country equals `country`. *(See §11 for why text matching is limited to unknown `mode`.)*
2. **Remote:** `remote` with `country` in the homes' countries → allowed by `home_countries` and `anywhere`; any other remote → allowed only by `anywhere`. Not allowed → `outside_home`.
3. **Elsewhere in a home country:** on-site, `country` in the homes' countries → `outside_home`, reason "elsewhere in Australia".
4. **Abroad:** on-site, any other known country → `outside_home`.
5. **Unknown** (`mode` unknown and no text match): no location weight, as today.

Because nothing relative is stored, **adding, removing or reordering a home just re-scores** (free, through the existing `profile_changed` watcher). Only the `home` hint can go stale; rule 1's text and country checks catch most of those cases.

**The prompt** lists the homes as `{name, country}` and `remote_ok`, sorted JSON so it stays byte-identical for the same profile (prompt caching).

**The database:** the rebuild migration (§7.1) drops the `location_scope` CHECK column in favour of `mode`, `country`, `region`, `home` columns, and maps old rows without reading `profile.toml`. Old tags meant HCMC/Vietnam literally:

| Old `location_scope` | `mode` | `country` | `home` |
|---|---|---|---|
| `hcmc` | on_site | VN | `HCMC` (the literal the tag meant) |
| `vietnam_other` | on_site | VN | null |
| `remote_vietnam` | remote | VN | null |
| `remote_international` | remote | null | null |
| `abroad` | on_site | `ZZ` (unknown foreign country: never a home country) | null |
| `unknown` | unknown | null | null |

Then every opportunity is re-scored. With the owner's migrated profile (home HCMC, VN), every old row lands in the same rule as before, so scores are unchanged (tested).

**An old-shape profile whose country can't be told** (only possible for a hand-written old file without `remote_ok = "vietnam"`) loads with `country = ""`: rules 1 (by `home` hint and text) still work, rules 2–3 never match it, and the form shows "Pick this place again" on that home.

**The opportunities API** swaps `location_scope` for `mode`, `country`, `region`, `home` (the dashboard reads `location_scope` only through the generated schema, nowhere in its views).

**Old viewers:** the profile JSON changes shape. No compatibility layer *(my call: one owner, two viewers)*; an old app build gets a clear refusal on save and the profile tab shows the engine's error until the app is updated. The deploy notes say: update the engine, then rebuild both viewers.

### 7.5 The form

The four tabs stay. What changes:

- **One new shared control, `SearchList`**: a search box with a capped suggestion list (about 8 visible, scrollable), keyboard navigable, chosen items shown as chips above it (removable), optional grouping headers (interests by field), and the "Add "…"" free-text row (U7). It replaces `TagInput` where a list exists. It uses the existing `components/ui` pieces (`Command` is already installed) and follows the selected-state UI rule.
- **About you:** Levels (`SearchList`), Interests (`SearchList`, grouped, plus a "Browse" mode that shows the whole catalogue by field, scrollable), Show me (`SearchList` over formats, no free text).
- **Location:** Homes as ordered chips (first = main; reorder by a "Make main" action in the chip popover, my call over drag-and-drop), added through a place `SearchList` that shows "City, State, Country"; the popover holds level (a little / some / a lot, as keywords), "also matches", Make main, and Remove. Remote becomes *Anywhere / Only in my home countries / No*. Outside home is unchanged.
- **Search** matches start-of-word, ignores case and accents (the engine's `fold` rule, re-done in TS for search only), and ranks places by population.

### 7.6 Migration order (owner's live VM)

1. Deploy the new engine (`deploy/update.sh`). On start, the database migration runs (rebuild + tag mapping + re-score).
2. The engine loads the old-shape `profile.toml` as described in §7.3; the first form save writes the new shape.
3. A test proves: the owner's old profile + a sample of old opportunities scores the same before and after (success criteria).
4. The keeper PC's nightly backup before the deploy is the rollback; the spec does not add a downgrade migration.

## 8. Testing

- **Engine:** loader accepts old and new shapes; old→new conversion; duplicate/clashing home names refused; prompt contains levels list and homes; `home` validation; `location_weight` for each rule × `remote_ok`, whole-country and state homes, a stale `home` hint, adding a home re-scores old items correctly; migration on a v-current fixture database (old tags mapped per the table, scores unchanged for the owner's profile).
- **Consistency tests:** engine kinds = database CHECK = `kinds.ts`; `mode` values = database CHECK.
- **App:** `SearchList` (suggest, click to add, keyboard, free-text row, no Enter-adds-typed-text, selected state visible when disabled); places search ranks by population and ignores accents ("sai gon" finds Sài Gòn via alternatives, "ho chi" finds Ho Chi Minh City); homes popover edits weight/aliases/main.
- **Data files:** a test checks each JSON file's shape and that `places.json` stays under the size target.

## 9. Left to the builder

- Exact level wording, interest catalogue entries and grouping, format descriptions for the prompt, icons per new format.
- The place-list build script details and trimming to the size target.
- Whether `SearchList` builds on `Command` or a lighter custom list, as long as the behaviour above holds.

## 10. Risks

- **AI place facts quality:** the `home` hint and `country` code come from the AI; a wrong country moves an item between "elsewhere" and "abroad". Text matching on home spellings is the backstop; check on the owner's real mail after deploy.
- **More formats can split hairs** (competition vs case_competition). The short descriptions per format are the main lever; "other" is acceptable.
- **App size:** places file ~1–2 MB; loaded lazily, but it ships in every build.
- **GeoNames names** may not match how emails write a place (e.g. "Saigon"); "also matches" stays editable.

## 11. Rulings made during the build

- `Home.area` (city | region | country) is stored per home. Without it the engine cannot tell a whole-country or state home from a city.
- Home-spelling text matching applies only when the AI's `mode` is unknown (as before). On-site and hybrid items count as at home through the AI's `home` hint, a region-area home matched in the region text, or a country-area home with the same country. Why: it keeps the owner's scores identical (the "scores unchanged" success criterion). Cost: after adding a new city home, old on-site items there count as "elsewhere" until seen again.
- A remote item is never "at home". Remote is judged only by Remote.
- Reason texts use country codes ("elsewhere in AU"), because the engine has no country names.
- The migration copies scores, which are equal by test. The deploy note runs `assistant rescore` once.
- The place list keeps countries, states/provinces and cities of 30,000 people or more, with alternative names only for cities of 100,000 or more (22,207 places, 1.79 MB). This meets the 2 MB target.
- Chosen search rows are marked `data-chosen` with a screen-reader ", already added", because cmdk owns `aria-selected` for its highlight.
- The form blocks a keyword equal to a home name and a home equal to a keyword (the engine rule), both by accent-blind name.
- The profile API's home model is named `ProfileHome`. An old app build's save gets a 422 naming the missing `levels`/`homes` fields.
