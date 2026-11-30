# Owner feedback from the profile-form click-through (2026-11-30)

## A. Fix in this PR (UI only)
1. Selected state must be clearly visible on every pill, chip and toggle (colour fill / greyed-out vs selected), and must stay visible when the engine is offline and controls are disabled. Rule for all future option buttons.
2. Adding a Boost/Penalty keyword is a short step: type the word → choose Boost or Penalty and a little / some / a lot → click Add/Register. No automatic "some".
3. A small "?" icon next to Boost and Penalty; hovering (and keyboard focus) shows an explanation bubble: what the section does, and that the user types their own keywords.

## B. Universal profile (new feature, needs its own spec)
- "Universal options": not IT/AI-only. Every choice becomes a searchable list with a free-text "other" entry.
- Level: multiple levels at once (e.g. university student + intern + junior). Search box with live suggestions as you type (Google-style), but adding is by clicking an item in the list, not Enter. Engine impact: Profile.level is a single string used in prompts/scoring.
- Interests: a large catalogue of popular interests across fields, broad but specific (Computer Science → IT, AI, web development, app development…; Business → Entrepreneurship, Accounting, Finance, Marketing…; Design → Art, Fashion, Graphic Design…), searchable and scrollable; choice of catalogue is the builder's research call.
- Show me: same list idea for the kinds of content the user wants to see (e.g. business content too). Engine impact: OPPORTUNITY_KINDS is the extraction model's enum.
- Home: big searchable database of countries, states, cities and provinces. Keep "also matches". Engine impact: home matching and remote_ok "vietnam".
- Outside home and Remote: fine as they are, apart from A1.
