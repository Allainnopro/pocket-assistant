# M8 part a, Gmail labels and archiving: design (short)

Date: 2026-12-25. First part of M8 from the Jarvis plan in `CLAUDE.md`. Decided by the owner on 2026-12-25: junk is
archived **only when the owner taps**, never by itself.

M8 is four separate projects, each with its own spec and release, in this order (my proposal): **8a** labels and
archiving, **8b** AI-written briefings and the higher caps, **8c** calendar through Apps Script, **8d** reply drafts.
8a comes first because it builds the locked-down write access that 8d needs.

## Intent

Gmail itself shows how Jarvis sorted each email, and the inbox can be cleared of junk in one step from the app. In
the last month about 4 in 10 emails were social or promo, and almost none of those asked for anything.

## Goals

- **Labels, automatic.** Every sorted email from the last 30 days gets one label under `Jarvis/`: Study, Uni admin,
  Hackathons, Jobs, Scholarships, Uni news, Uni mass mail, Social, Promos or Accounts. Unsorted mail gets none. If the
  sorting changes, the old `Jarvis/` label is swapped for the new one. The owner's own labels are never touched.
- **Clear junk, by tap.** The Emails page's **Other** tab gets a **Clear junk** button. It opens a list of the junk
  that is in the inbox right now, all ticked; the owner unticks anything to keep and presses **Archive 23**.
- **Junk means** Social or Promos from the last 30 days, except an email that is urgent, asks for something, is
  starred in Gmail, or tried to instruct the AI. Uni mass mail and Accounts are not junk: most uni mass emails
  ask for something.
- **Honest results.** The engine reads the labels back after the change and reports how many really left the inbox.

```
Clear junk                                            x
18 newsletters and social emails in your inbox.
They stay in All Mail, under their Jarvis label.

[x] LinkedIn       You appeared in 4 searches     24 Dec
[x] Facebook       Someone commented on a post    24 Dec
[ ] Coursera       Your certificate is ready      23 Dec

                                Cancel   [ Archive 17 ]
```

## Non-goals

- Archiving without a tap, from Telegram, or of anything that is not junk.
- An Undo button: the list is shown first, and an archived email is one click away under its label in Gmail.
- Deleting, marking read, starring, moving to spam, sending; drafts (8d).
- A setting to turn labels off or rename them.

## Approaches

- **A. IMAP with a second, narrow allow-list (in the settled plan, chosen):** uses the saved App Password and the code
  we have. Google does not limit the password, so our gate is the only limit.
- **B. The Gmail API with a "modify" permission:** Google would enforce part of the limit, but it brings back the
  weekly sign-in the owner dropped on 2026-11-03, and that permission still allows moving mail to the bin.
- **C. Gmail's own filters:** no code, but they cannot use Jarvis's sorting.

## Design notes

- **The write gate** (`gmail_imap.py`). The mail check keeps today's read-only connection, unchanged. A second kind of
  connection, opened only for a label change, may also send `SELECT` and one form of `UID STORE`:
  - add or remove a label from the fixed list of ten `Jarvis/` names;
  - remove `\Inbox`.

  Anything else is refused before it reaches Gmail. That covers flags such as `\Deleted`, `EXPUNGE`, `CLOSE`, and the
  `\Trash` and `\Spam` labels, which would move an email to the bin or spam. `smtplib` stays banned.
- **Labelling job.** It looks every 5 minutes for emails whose written label differs from their current kind, and
  connects only if there are any. The label written is kept in a new `mail_items` column (migration v15), saved only
  after Gmail accepted it. Emails still waiting for the AI are skipped. It does nothing while the mail check reports a
  problem, so a refused password is not tried twice as often.
- **Finding an email.** We store Gmail's message id, not the IMAP number a change needs, so the writer looks the
  number up on the same connection.
- **Two endpoints, paired devices only.** `GET /api/emails/junk` asks Gmail what is in the inbox now;
  `POST /api/emails/archive` takes message ids, works the junk list out again itself, and refuses any id not on it.
  Neither is a bar command or a Telegram command. An engine started with `--dev` refuses both and never labels.
- **Untrusted email text.** An email can at worst influence which of ten fixed labels it gets, or appear in the junk
  list for the owner to untick. No email text can name a label or cause an archive.
- **First step: a live test on one email** the owner chooses, run once on the VM: add `Jarvis/Social`, remove
  `\Inbox`, read the labels back, check it in Gmail. Google's page (checked 2026-12-25) documents adding a label this
  way, but neither removing one nor whether a missing label is created. If removing fails, this design comes back to
  the owner before anything is built on it.
- **Tests.** The fake Gmail learns `SELECT` and `STORE`. The gate is tested on what it must refuse, one case per
  forbidden command and label. The live test is not automated.
- **`CLAUDE.md`.** The read-only hard rule is replaced by: read-only except the two label changes above, archive only
  after the owner's tap, never delete, expunge or send.

## Limits

- Anyone with a paired computer can archive junk, as they can already read the dashboard.
- Gmail groups emails into conversations. One stays in the inbox while any email in it is still there.
- The app's Emails page keeps listing archived mail: it shows what arrived, not what is in the inbox.
