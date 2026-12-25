# M8 part b, AI-written briefings and higher caps: design (short)

Date: 2026-12-25. Second part of M8 (split in `2026-12-25-m8a-gmail-labels-design.md`). Decided by the owner on
2026-12-25: the AI writes **an opening plus a note under each opportunity**; code keeps writing everything else. Items
marked *(my call)* were not discussed and can be changed.

## Intent

A briefing should say what to do first and why an item matters, not only list it. Today the three reports (morning
07:30, evening 21:30, Sunday 20:00) are fixed templates. When the owner is at the PC they get one line, and the full
report is shown nowhere.

## Goals

- **Opening.** Two or three sentences on what matters most in this briefing.
- **Notes.** One short line under each opportunity, saying why it matters. Urgent emails get no note: the AI sees only
  their sender and subject, so a note would be a guess.
- **Exact facts.** Titles, dates, scores, links and counts are always written by code.
- **Readable on the PC.** The latest briefing of the day is on the Today page, past ones are on Reports.
- **Always arrives.** If the AI cannot be used, the briefing goes out as today's template, on time.
- **Higher caps.** $10 a month and $1.50 a day, with $15 a month in the Anthropic Console as the hard limit.

On Telegram (made-up example):

```
Morning briefing
Two deadlines, and one is tomorrow: do the AI hackathon first. Hmph, the other can wait until Sunday.

Deadlines (today to +2 days)
• AI Hackathon HCMC · devpost.com · due 2026-12-26 · 92
  Online, and it fits your Python work.
```

On the Today page, above the four number cards:

```
Morning briefing · 07:30
Two deadlines, and one is tomorrow: do the AI hackathon first. Hmph, the other can wait until Sunday.
> Show the 4 items
```

## Non-goals

- Her lines for single events, and chat with her: M9, with the mascot. Reply drafts: 8d.
- New briefing times, a setting to turn the AI off, or a button to write a briefing again.
- Notes that use anything beyond the facts already stored, such as reading an email's text again.

## Approaches

- **A. Opening plus notes (chosen by the owner):** says what comes first and why each item matters, and the facts stay
  exact. The message gets longer.
- **B. Opening only:** the smallest change, but the owner still opens each item to see why it matters.
- **C. The AI writes everything:** reads most naturally, but can get a date or a link wrong.

## Design notes

- **One flow.** Code gathers the facts into lists, asks the AI for the words, saves the finished briefing, then
  delivers it the way reports are delivered now. Telegram and the app both show the saved briefing.
- **Saved before it is sent.** If there is nowhere to send a briefing, the job tries again every 5 minutes. It must
  send the saved one, or each try would pay for a new AI call. A new table, `briefings` (migration v16), holds one
  row per kind and period. Rows are deleted after 90 days, like the command history, since they hold email subjects.
- **What the AI sees.** The facts code already shows, plus what is stored about each opportunity: organizer, place,
  who can apply, prize, and why it suits the owner. No links, no email text, no addresses. An opportunity or email
  that tried to instruct the AI is left out of the request, and still listed by code as it is now.
- **What the AI returns.** JSON checked against a schema: the opening, and notes keyed by item number. Code shortens
  long text, drops notes for unknown numbers, and makes anything that looks like a link or address unclickable. The
  AI has no tools, so the worst a hostile email can do is put an odd sentence in a briefing.
- **When the template is used.** A cap is reached, the call fails, times out (60 seconds) or is refused, the reply
  does not fit, or every list is empty. One try only, and no second model *(my call)*. Reports shows the reason.
- **Voice.** Light tsundere, English only. Code decides whether something is urgent (an urgent email, or a deadline
  today or tomorrow); then the opening states the plain fact first. The character card loses its line about mixing in
  Vietnamese and gains this rule. It moves from `character/` into the Python package, so the engine and later M9
  read the same file *(my call)*.
- **Model.** `claude-opus-5-5` at effort `low`, already in the config as `digest_model`. The config names stay, so the
  VM's file keeps working. Expected cost is $2 to $3.50 a month for about 65 briefings; this is an estimate until
  the live test below. Sonnet 5.5 costs half and needs only that one config line. The newer Opus 5.6 costs the same as
  5.5; staying on 5.5 needs no change to the price table *(my call)*.
- **The PC bubble** keeps its exact line of counts, and clicking it opens Today *(my call)*.
- **Reports page.** The "Digests" section, always empty, becomes "Briefings". Its table and endpoint are removed: the
  table has no rows on the VM, and it can hold only one row a day.
- **Long lists.** A Telegram message is split between items, never inside one: notes make that more likely.
- **Docs.** `CLAUDE.md` and `README.md` get the new caps and briefings.

## Order of the live steps

1. **A small paid test, before merging:** at most 6 real calls on made-up items, about $0.30 in total. The owner reads
   the results and says whether the voice is right, and the real cost replaces the estimate.
   It runs on the VM, because the AI key is only there, from a temporary copy: the live engine and the layout of its
   database stay as they are. The cost is recorded with the other AI calls.
2. **The owner checks that the Console limit is $15.** This comes before the VM's caps rise: if the Console limit were
   reached first, reading email would stop too.
3. **Deploy to the VM**, then change the two caps in its `config.toml`, only after the owner says yes.
4. **Rebuild the laptop app.**

## Tests

Offline, with the fake AI: the facts sent (no link, no flagged item), the words placed under the right items, every
template case above, one AI call across repeated deliveries, the urgent rule, and long messages. The app: the Today
card with and without AI words, and the Briefings list.

## Limits

- The opening can still be wrong in its own words, for example about which item comes first. The list under it is
  exact.
- Someone already at the PC at 07:30 gets no Telegram message, as now.
- The PC's app is still the old version (issue #11). It shows no briefings, and its Digests section stays empty.
- While the AI writes a briefing, the engine's other jobs wait, for 60 seconds at most.
- On Sunday the evening wrap-up replaces the weekly review on Today after 90 minutes. The review stays on Reports.
