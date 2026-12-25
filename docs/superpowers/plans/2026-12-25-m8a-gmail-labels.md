# M8 part a, Gmail labels and archiving: implementation plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Every sorted email gets one `Jarvis/` label in Gmail by itself, and the owner can archive the junk in the inbox from the app with one tap.

**Architecture:** `gmail_imap.py` gains a second connection type, `LabelWriter`, whose gate also passes an exact list of label changes; the mail check keeps its read-only one. A new engine job writes labels. Two API routes list the junk live from Gmail and archive it. The Emails page gets a dialog.

**Tech Stack:** Python 3.11 (`imaplib`), FastAPI, SQLite, React + TanStack Query. No new dependency.

**Spec:** `docs/superpowers/specs/2026-12-25-m8a-gmail-labels-design.md`

## Global Constraints

- The only writes that may reach Gmail: `UID STORE <uids> +X-GM-LABELS ("<name>")` and `-X-GM-LABELS ("<name>")` for the ten names below, and `UID STORE <uids> -X-GM-LABELS (\Inbox)`. UIDs are digits and commas only, never a range.
- The ten names, by kind: study `Jarvis/Study`, uni_admin `Jarvis/Uni admin`, hackathon `Jarvis/Hackathons`, jobs `Jarvis/Jobs`, scholarship `Jarvis/Scholarships`, news_events `Jarvis/Uni news`, uni_mass `Jarvis/Uni mass mail`, social `Jarvis/Social`, promo `Jarvis/Promos`, accounts `Jarvis/Accounts`. `unsorted` has none.
- Never sent: `EXPUNGE`, `CLOSE`, `APPEND`, `COPY`, `MOVE`, `DELETE`, any `FLAGS` change, `\Trash`, `\Spam`. `smtplib` stays banned.
- Labels and junk cover the last **30 days**. The label job runs every **5 minutes**. The junk list holds at most **200** emails, so the archive request stays under the API's 4,096-byte body limit.
- Junk: shown kind `social` or `promo`, status not `new`, not urgent, `needs_action = 0`, `injection_flag = 0`, in the inbox now, not starred in Gmail.
- Archiving happens only through `POST /api/emails/archive`. No bar command, Telegram command or job may call it.
- The repo is public: no real subject, sender, address or mailbox count in code, tests, docs or commits.
- `README.md` holds an uncommitted line of the owner's. Never commit it.
- Commit trailer: `Co-Authored-By: Claude Opus 5.6 <noreply@anthropic.com>`.

## Review Focus

1. Gmail accepts the change but an email stays in the inbox: the answer and the app say how many really left (Task 4, Task 5).
2. The connection drops halfway through labelling: the next run finishes the rest and repeats nothing harmful (Task 3).
3. An email starred in Gmail after the list was opened is not archived (Task 4).
4. More than 200 junk emails: the newest 200 are listed, and archiving all of them fits in one request (Task 4).
5. The owner removes a `Jarvis/` label by hand in Gmail: it is not put back (Task 3).

---

### Task 1: The live test on one email

Nothing is built until this passes. It changes one real email, so it runs only after the owner has sent themself an email with the subject **Jarvis label test** and said to go ahead.

**Files:** a throwaway script in the scratchpad, not committed.

- [ ] **Step 1: Write the script.** It stops unless exactly one email matches.

```python
import re
from pathlib import Path

from assistant import gmail_imap
from assistant.config import load_config
from assistant.file_keyring import install_for

cfg = load_config(Path("/var/lib/pocket-assistant/config.toml"))
install_for(cfg)
with gmail_imap.open_mailbox(cfg) as box:
    refs = box.search('subject:"Jarvis label test" in:inbox newer_than:2d', 5)
    assert len(refs) == 1, f"expected one test email, found {len(refs)}"
    uid, conn = str(refs[0].uid), box._conn
    lines = [re.match(rb"\(([^)]*)\)\s+\S+\s+(.+)$", gmail_imap._meta_of(x) or b"") for x in conn.list()[1]]
    folder = next(m.group(2).decode() for m in lines if m and rb"\All" in m.group(1).split())
    assert conn.select(folder)[0] == "OK"
    print("before ", conn.uid("FETCH", uid, "(X-GM-LABELS)"))
    print("add    ", conn.uid("STORE", uid, "+X-GM-LABELS", '("Jarvis/Social")')[0])
    print("labels ", conn.uid("FETCH", uid, "(X-GM-LABELS)"))
    print("archive", conn.uid("STORE", uid, "-X-GM-LABELS", r"(\Inbox)")[0])
    print("labels ", conn.uid("FETCH", uid, "(X-GM-LABELS)"))
```

- [ ] **Step 2: Run it** on the VM: `ssh … 'sudo -u pocket /opt/pocket-assistant/.venv/bin/python -' < script`.
  Expected: both `STORE` answers `OK`; the middle line shows `Jarvis/Social`; the last line no longer shows `\Inbox`.
- [ ] **Step 3: The owner checks Gmail:** the email is gone from the inbox, still in All Mail, and `Jarvis/Social` appears in the sidebar.
- [ ] **Step 4: Decide.**
  - All as expected: go on to Task 2.
  - Adding failed only because the label doesn't exist: tell the owner, and with their OK add `CREATE`, limited to the ten names, to the gate in Task 2.
  - Archiving failed: stop and go back to the owner with the design.

### Task 2: The write gate

**Files:**
- Modify: `src/assistant/email_kinds.py` (add `GMAIL_LABELS` after `GREY`), `src/assistant/gmail_imap.py` (`Mailbox._send`, `_open_all_mail`, `open_mailbox`, module docstring), `tests/fake_imap.py`
- Test: `tests/test_gmail_imap.py`

**Interfaces:**
- Produces:
  - `email_kinds.GMAIL_LABELS: dict[str, str]` (kind to label name, as in Global Constraints)
  - `gmail_imap.open_label_writer(cfg: Config) -> LabelWriter`
  - `class LabelWriter(Mailbox)` with `add_label(uids: list[int], label: str) -> None`, `remove_label(uids: list[int], label: str) -> None`, `archive(uids: list[int]) -> None`; it inherits `search(query, limit) -> list[MailRef]`, whose refs carry the current labels
  - `FakeImap(may_write=True)`: allows `SELECT` and applies `STORE`; `refuse_store: set[int]` leaves those UIDs unchanged while still answering `OK`; `fail_on_store: int | None` raises `OSError` on the n-th `STORE` (counted from 1), once

- [ ] **Step 1: Teach the fake Gmail to write.** `select(readonly=False)` fails the test unless `may_write`; it records `SELECT <folder>`. `uid("STORE", …)` fails the test unless the folder was opened with `SELECT`, then adds or removes the label on `FakeMessage.labels`. An `X-GM-RAW` query containing `in:inbox` finds only messages with `\Inbox`.
- [ ] **Step 2: Write the failing tests.**

```python
def test_the_writer_adds_and_removes_our_labels_and_archives(cfg, fake):
    fake.may_write = True
    with open_label_writer(cfg) as box:
        box.add_label([5, 6], "Jarvis/Uni admin")
        box.remove_label([6], "Jarvis/Uni admin")
        box.archive([5])
        labels = {r.uid: r.labels for r in box.search("newer_than:31d", 10)}
    assert f"SELECT {ALL_MAIL}" in fake.commands
    assert labels[5] == ("Jarvis/Uni admin",) and labels[6] == ("Work",)


@pytest.mark.parametrize("command, args", [
    ("UID STORE", ("5", "+FLAGS", r"(\Deleted)")),
    ("UID STORE", ("5", "+X-GM-LABELS", r"(\Trash)")),
    ("UID STORE", ("5", "+X-GM-LABELS", r"(\Spam)")),
    ("UID STORE", ("5", "+X-GM-LABELS", r"(\Inbox)")),
    ("UID STORE", ("5", "+X-GM-LABELS", '("Work")')),
    ("UID STORE", ("5", "-X-GM-LABELS", '("Work")')),
    ("UID STORE", ("5", "-X-GM-LABELS", r"(\Inbox \Starred)")),
    ("UID STORE", ("5", "X-GM-LABELS", '("Jarvis/Study")')),  # would replace every label
    ("UID STORE", ("1:*", "-X-GM-LABELS", r"(\Inbox)")),  # would empty the inbox
    ("EXPUNGE", ()), ("CLOSE", ()), ("APPEND", ()), ("CREATE", ("Work",)), ("DELETE", ("Work",)),
    ("UID COPY", ("5", "INBOX")), ("UID MOVE", ("5", "[Gmail]/Trash")),
])
def test_the_writer_refuses_every_other_change(cfg, fake, command, args):
    fake.may_write = True
    with open_label_writer(cfg) as box:
        sent = list(fake.commands)
        with pytest.raises(PermissionError):
            box._send(command, *args)
        assert fake.commands == sent


@pytest.mark.parametrize("command, args", [
    ("SELECT", (ALL_MAIL,)), ("UID STORE", ("5", "+X-GM-LABELS", '("Jarvis/Study")'))])
def test_the_mail_check_still_cannot_write(cfg, fake, command, args):
    fake.may_write = True
    with open_mailbox(cfg) as box, pytest.raises(PermissionError):
        box._send(command, *args)


def test_every_kind_but_unsorted_has_its_own_gmail_label():
    assert set(GMAIL_LABELS) == set(KINDS) - {"unsorted"}
    assert len(set(GMAIL_LABELS.values())) == 10
    assert all(name.startswith("Jarvis/") and name.isascii() and "&" not in name for name in GMAIL_LABELS.values())
```

- [ ] **Step 3: Run** `.venv/Scripts/python -m pytest -q tests/test_gmail_imap.py`. Expected: FAIL, `open_label_writer` not defined.
- [ ] **Step 4: Implement.** `LABEL_CHANGES: frozenset[tuple[str, str]]` holds every allowed `(operation, label list)` pair exactly as sent; the gate checks membership, so nothing is parsed. `Mailbox` gets two class attributes that `LabelWriter` overrides: its allowed commands, and the command that opens All Mail (`EXAMINE` or `SELECT`). `open_mailbox` and `open_label_writer` share one private opener.
- [ ] **Step 5: Run** the whole suite: `.venv/Scripts/python -m pytest -q --deselect tests/test_parser.py::test_unreadable_header_makes_to_me_unknown_not_false`. Expected: all pass.
- [ ] **Step 6: Commit** `Gmail: a second connection that may only change Jarvis labels and archive`.

### Task 3: The labelling job

**Files:**
- Create: `src/assistant/engine/labels.py`, `tests/test_labels.py`
- Modify: `src/assistant/store.py` (migration v15), `src/assistant/engine/runtime.py` (`Engine.__init__` takes `label_writer: Callable[[], LabelWriter]`; `run_engine` passes `lambda: gmail_imap.open_label_writer(cfg)`; the job joins the `if not dev` list), `tests/test_store.py`, `tests/test_engine_runtime.py`

**Interfaces:**
- Consumes: `open_label_writer`, `LabelWriter`, `GMAIL_LABELS` (Task 2); `KIND_SQL` from `api_emails.py`; `_gmail_trouble` from `jobs.py`.
- Produces: `labels.LABEL_EVERY = timedelta(minutes=5)`, `labels.LabelJob(store, writer, log)` called with `now`; column `mail_items.gmail_label TEXT` (the label last written, NULL when none).

- [ ] **Step 1: Write the failing tests** in `tests/test_labels.py`, on a real `Store` and a `FakeImap(may_write=True)` behind `open_label_writer`, so the gate is part of the test. Emails are added with `add_mail` and given a kind by setting `rule_kind`, `rule_sure = 1` and `status = 'extracted'`.
  - `test_a_sorted_email_gets_its_label_once`: a `study` email gains `Jarvis/Study`, `gmail_label` is saved, its own label `Work` is still there, and a second run signs in zero times.
  - `test_a_new_kind_swaps_the_label`: `gmail_label = 'Jarvis/Promos'` and kind now `jobs` leaves only `Jarvis/Jobs`.
  - `test_a_kind_that_became_unsorted_loses_its_label`.
  - `test_waiting_unsorted_and_old_mail_is_left_alone`: status `new`, kind `unsorted`, and an email 31 days old cause no sign-in.
  - `test_nothing_is_tried_while_the_mail_check_has_a_problem`: with state `last_check_error = 'auth_lost'`, no sign-in.
  - `test_a_dropped_connection_is_finished_next_time`: two labels due, `fail_on_store = 2`; the job returns without raising, the first is saved, and the next run writes the second.
  - `test_a_label_removed_by_hand_is_not_put_back`: after a run, delete the label on the fake; the next run signs in zero times.
  - `test_an_email_gone_from_gmail_is_not_looked_for_again`: no such message on the server; `gmail_label` is saved and the next run signs in zero times.
  - `test_a_tripped_gate_is_not_hidden`: a writer raising `PermissionError` makes the job raise it.
  - In `tests/test_store.py`: `test_v15_adds_the_gmail_label`, in the style of the v14 test.
  - In `tests/test_engine_runtime.py`: the existing `--dev` job list assertion still holds, and a normal engine has a `labels` job.
- [ ] **Step 2: Run** `.venv/Scripts/python -m pytest -q tests/test_labels.py`. Expected: FAIL, no module `assistant.engine.labels`.
- [ ] **Step 3: Implement.** Compare each email's wanted label with `gmail_label` in Python; return before connecting when none differ. One `search("newer_than:31d", 5000)` gives UIDs and current labels. Go label by label: add it where missing, remove any other `Jarvis/` label those emails carry, then save `gmail_label` for that group and commit. A `_gmail_trouble` of `None` is re-raised; any other is logged and left for the next run.
- [ ] **Step 4: Run** the whole suite as in Task 2. Expected: all pass.
- [ ] **Step 5: Commit** `Engine: label sorted mail in Gmail every 5 minutes`.

### Task 4: The junk list and archiving

**Files:**
- Modify: `src/assistant/engine/api_emails.py`, `src/assistant/engine/api_deps.py` (`ApiContext.gmail` and `ApiContext.label_writer`, both `Callable | None = None`), `src/assistant/engine/runtime.py` (pass both, `None` with `--dev`), `tests/test_api_contract.py`, `app/src/api/openapi.json`, `app/src/api/schema.d.ts`
- Test: `tests/test_api_junk.py`

**Interfaces:**
- Consumes: `open_mailbox`, `open_label_writer` (Task 2); `EmailList`, `_row`, `MAIL_COLUMNS`, `KIND_SQL`, `URGENT_SQL` (already in `api_emails.py`).
- Produces:
  - `GET /api/emails/junk -> EmailList`, declared **before** `/api/emails/{message_id}`, on the read-only connection; `truncated` is true past 200
  - `POST /api/emails/archive` with `{"message_ids": [str, …]}` (1 to 200) `-> {"archived": int, "kept": int}`
  - errors: 409 `The junk list changed. Open it again.`; 503 `Can't reach Gmail right now. Try again in a minute.`; 503 `This engine isn't connected to Gmail.`

- [ ] **Step 1: Write the failing tests**, with `api.app.state.ctx = replace(api.ctx, gmail=…, label_writer=…)` over one `FakeImap(may_write=True)`.
  - `test_junk_is_what_is_in_the_inbox_now`: of social and promo emails that are plain, already archived, starred in Gmail, urgent, asking for something, flagged, still `new`, and 31 days old, only the plain two are listed; `study`, `uni_mass` and `accounts` never are; no `SELECT` was sent.
  - `test_archiving_takes_only_the_ticked_ones_out_of_the_inbox`: two of three ids give `{"archived": 2, "kept": 0}`; the third still has `\Inbox`; the only `STORE` sent is `-X-GM-LABELS (\Inbox)`.
  - `test_an_id_that_is_not_junk_refuses_the_whole_request`: a `study` id beside a junk id is a 409 and no connection is opened.
  - `test_an_email_starred_since_the_list_opened_is_kept`: `{"archived": 1, "kept": 1}`.
  - `test_the_answer_counts_what_really_left`: with `refuse_store = {uid}`, `{"archived": 1, "kept": 1}`.
  - `test_two_hundred_emails_fit_in_one_request`: 201 junk emails list 200 with `truncated`; posting those 200 ids (16 characters each, as Gmail's are) answers 200, not 413.
  - `test_gmail_trouble_is_a_503_without_the_server_text`: an `OSError` and a refused password both give the fixed 503 text.
  - `test_a_dev_engine_refuses_both`, `test_both_need_a_password` (401).
  - Add both routes to `SPEC_ROUTES`.
- [ ] **Step 2: Run** `.venv/Scripts/python -m pytest -q tests/test_api_junk.py`. Expected: FAIL, 404 or 405.
- [ ] **Step 3: Implement.** One helper returns the database's junk rows, and both routes use it. The list then keeps the rows whose ref from `search("in:inbox newer_than:31d", 5000)` lacks `STARRED`. The archive route checks every id against the helper first, searches the same way on the writer, archives the matches, then searches again: `kept` is the requested ids still in the inbox, `archived` the rest.
- [ ] **Step 4: Regenerate the contract:** `.venv/Scripts/assistant api-schema`, then in `app/`: `npx openapi-typescript src/api/openapi.json -o src/api/schema.d.ts`.
- [ ] **Step 5: Run** the whole suite as in Task 2. Expected: all pass.
- [ ] **Step 6: Commit** `API: list the junk in the inbox and archive it on request`.

### Task 5: The Clear junk dialog

**Files:**
- Create: `app/src/components/ClearJunk.tsx`
- Modify: `app/src/views/Emails.tsx` (show it beside the Days menu when `section === "other"`), `app/src/api/keys.ts` (`junk: ["junk"]`)
- Test: `app/src/views/Emails.test.tsx`

**Interfaces:**
- Consumes: the two routes from Task 4; `Dialog`, `Button`, `toast`, `unwrap`, `clock`/`dayGroup`.
- Produces: `ClearJunk()`, no props.

- [ ] **Step 1: Write the failing tests.**
  - `Clear junk` shows on Other and not on Important; `/api/emails/junk` isn't called until it is pressed.
  - The dialog lists sender and subject, every checkbox (named by the subject) ticked, and the button reads `Archive 3`; unticking one makes it `Archive 2`, and the request body holds exactly the two ids.
  - Unticking all disables the button.
  - `{archived: 2, kept: 0}` closes the dialog and shows `Archived 2`; `{archived: 1, kept: 1}` shows the alert `Archived 1. 1 stayed in your inbox.`
  - A 503 or 409 shows the engine's own sentence in the dialog, and nothing says `Archived`.
  - An empty list says `No junk in your inbox.`; while loading it says `Asking Gmail…`.
  - Opening it a second time asks Gmail again, with everything ticked.
- [ ] **Step 2: Run** in `app/`: `npx vitest run src/views/Emails.test.tsx`. Expected: FAIL, no `Clear junk` button.
- [ ] **Step 3: Implement.** Text: `<n> newsletters and social emails in your inbox. They stay in All Mail, under their Jarvis label.` Keep the **unticked** ids in state, cleared on open. The query runs only while open, with `staleTime: 0`, `gcTime: 0` and `retry: false` (each try is a Gmail sign-in). Native checkboxes inside `<label>`; the list scrolls; the Archive button is disabled while a request runs.
- [ ] **Step 4: Run** in `app/`: `npm run verify`. Expected: exit 0.
- [ ] **Step 5: Look at it** in the browser at laptop width against `engine --dev` and a stubbed list: long subjects don't push the checkbox or button off screen, and ticked rows look clearly ticked in the dark theme.
- [ ] **Step 6: Commit** `Dashboard: clear junk from the inbox with one tap`.

### Task 6: Docs

**Files:** `CLAUDE.md` (the read-only hard rule, the layout, the M8 split, M6 and M7a done), `README.md` (lines 15 and 45), docstrings in `gmail_imap.py`, `gmail_feed.py`.

- [ ] **Step 1: Write.** The hard rule becomes: mail is read-only except two label changes, enforced in our code by `gmail_imap.LabelWriter`'s exact list; archiving only after the owner's tap; never delete, expunge or send; `smtplib` banned.
- [ ] **Step 2: Stage only our README lines** (`git apply --cached` with our hunks) and check that `git diff README.md` still shows the owner's own line.
- [ ] **Step 3: Run** the whole Python suite and `npm run verify`. Expected: both green.
- [ ] **Step 4: Commit** `Docs: Gmail label changes and the new mail rule`.

## After the last task

One review of the whole branch, a fix pass, then ask the owner before pushing. Shipping needs a deploy to the VM and a rebuild of the laptop app. The first run after the deploy labels the last 30 days of mail in one go.
