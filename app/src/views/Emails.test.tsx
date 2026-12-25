import { onlineManager } from "@tanstack/react-query"
import { act, screen, waitFor, within } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { afterEach, expect, test, vi } from "vitest"
import { row } from "@/test/fixtures"
import { engine, location, renderApp } from "@/test/renderApp"

type Email = Record<string, unknown>
function email(id: string, more: Email = {}): Email {
  return { message_id: id, received_at: "2026-11-16T18:00:00+00:00", sender_name: "Phòng Đào tạo", subject: `Subject ${id}`,
           excerpt: "Lịch thi học kỳ 1 đã được cập nhật.", source: "university", kind: "news_events", urgent: false, badges: [], action_note: null,
           opportunity_count: 0, ...more }
}

function render(path: string, items: Email[], more: Record<string, unknown> = {}) {
  return renderApp(path, engine({
    "/api/emails": (url: URL) => ({ items: url.searchParams.get("section") === "other" ? [] : items, truncated: false }),
    "/api/opportunities": { tab_total: 0, total: 0, items: [] },
    ...more,
  }))
}

afterEach(() => {
  vi.useRealTimers()
  onlineManager.setOnline(true)
})

test("emails are grouped by Ho Chi Minh City day", async () => {
  vi.useFakeTimers({ now: new Date("2026-11-17T03:00:00Z"), shouldAdvanceTime: true }) // Tue 17 Nov, 10:00
  render("/emails", [
    email("a", { received_at: "2026-11-16T18:00:00+00:00" }), // 01:00 on the 17th in HCMC
    email("b", { received_at: "2026-11-16T08:00:00+00:00" }),
    email("c", { received_at: "2026-11-14T08:00:00+00:00" }),
  ])
  for (const day of ["Today", "Yesterday", "Sat 14 Nov"]) expect(await screen.findByRole("heading", { name: day })).toBeInTheDocument()
})

test("rows show the sender, subject and excerpt", async () => {
  render("/emails", [email("a", { subject: "Lịch thi học kỳ 1" })])
  const subject = await screen.findByText("Lịch thi học kỳ 1")
  const item = subject.closest("[data-row]") as HTMLElement
  expect(within(item).getByText("Phòng Đào tạo")).toBeInTheDocument()
  expect(within(item).getByText("Lịch thi học kỳ 1 đã được cập nhật.")).toBeInTheDocument()
  expect(within(item).getByRole("img", { name: "Uni news & events" })).toBeInTheDocument() // the dot, not a badge
})

test("the Other tab asks for section=other", async () => {
  const { calls } = render("/emails", [email("a")])
  await screen.findByText("Subject a")
  await userEvent.click(screen.getByRole("tab", { name: "Other" }))
  await waitFor(() => expect(calls.some((c) => new URL(c.url).searchParams.get("section") === "other")).toBe(true))
  expect(await screen.findByText("No other email in the last 7 days.")).toBeInTheDocument()
})

test("the reading pane shows the note, the opportunities found and Open in Gmail", async () => {
  render("/emails?id=m1", [email("m1", { badges: ["opportunity", "needs_action"] })], {
    "/api/emails/m1": { ...email("m1", { subject: "Confirm your seat", badges: ["opportunity", "needs_action"], action_note: "Reply by Friday" }),
                        opportunities: [row(5, { title: "HCMC AI Hackathon 2026" })], gmail_url: "https://mail.google.com/mail/#all/m1" },
  })
  const pane = await screen.findByRole("complementary", { name: "Confirm your seat" })
  expect(within(pane).getByText("Reply by Friday")).toBeInTheDocument()
  expect(within(pane).getByRole("link", { name: /HCMC AI Hackathon 2026/ })).toHaveAttribute("href", "/opportunities?tab=all&id=5")
  expect(within(pane).getByRole("link", { name: /Open in Gmail/ })).toHaveAttribute("href", "https://mail.google.com/mail/#all/m1")
})

test("Esc closes the pane and Enter opens the selected email", async () => {
  const { router } = render("/emails", [email("a"), email("b")], { "/api/emails/a": { ...email("a"), opportunities: [], gmail_url: "https://mail.google.com/mail/#all/a" } })
  await screen.findByText("Subject b")
  await userEvent.keyboard("j{Enter}")
  expect(location(router)).toBe("/emails?id=a")
  await screen.findByRole("complementary", { name: "Subject a" })
  await userEvent.keyboard("{Escape}")
  expect(location(router)).toBe("/emails")
})

test("an email that addressed the assistant is flagged in alert red", async () => {
  render("/emails", [email("a", { badges: ["addressed_ai"] })])
  const badge = await screen.findByText("Addressed the assistant")
  expect(badge.closest("[data-badge]")).toHaveClass("text-alert")
})

test("a truncated window says so", async () => {
  render("/emails", [], { "/api/emails": { items: [email("a")], truncated: true } })
  expect(await screen.findByText("Showing the newest 500 in this window.")).toBeInTheDocument()
})

test("no emails in the window shows the empty state", async () => {
  // Review Focus 3
  render("/emails", [])
  expect(await screen.findByText("No important email in the last 7 days.")).toBeInTheDocument()
})

test("a failed load says so instead of a blank list, and Try again loads it", async () => {
  let fail = true
  render("/emails", [email("m1", { subject: "Confirm your seat" })], {
    "/api/emails": () => (fail ? Response.json({ detail: "busy" }, { status: 500 }) : { items: [email("m1", { subject: "Confirm your seat" })], truncated: false }),
  })
  expect(await screen.findByText("Couldn't load this from the engine.")).toBeInTheDocument()
  fail = false
  await userEvent.click(screen.getByRole("button", { name: "Try again" }))
  expect(await screen.findByText("Confirm your seat")).toBeInTheDocument()
})

test("j and k bring the selected email into view", async () => {
  const scrolled = vi.spyOn(Element.prototype, "scrollIntoView")
  render("/emails", [email("a"), email("b")])
  await screen.findByText("Subject b")
  await userEvent.keyboard("jj")
  expect(scrolled.mock.contexts.at(-1)).toBe(document.querySelector('[data-row="b"]'))
  expect(scrolled).toHaveBeenLastCalledWith({ block: "nearest" })
  scrolled.mockRestore()
})

test("each row shows its kind's dot, and the legend lists the kinds in view", async () => {
  render("/emails", [email("a", { kind: "jobs" }), email("b", { kind: "study", urgent: true })])
  await screen.findByText("Subject b")
  expect(within(document.querySelector('[data-row="a"]') as HTMLElement).getByRole("img", { name: "Jobs & internships" })).toBeInTheDocument()
  expect(within(document.querySelector('[data-row="b"]') as HTMLElement).getByRole("img", { name: "Urgent · Subjects & program" })).toBeInTheDocument()
  const legend = screen.getByRole("list", { name: "Kinds" })
  expect(within(legend).getAllByRole("listitem").map((item) => item.textContent)).toEqual(["Subjects & program", "Jobs & internships"])
})

test("the email pane names the kind beside the subject", async () => {
  render("/emails?id=a", [email("a", { kind: "scholarship" })],
         { "/api/emails/a": { ...email("a", { kind: "scholarship" }), opportunities: [], gmail_url: "https://mail.google.com/mail/#all/a" } })
  const pane = await screen.findByRole("complementary", { name: "Subject a" })
  expect(within(pane).getByText("Scholarships")).toBeInTheDocument()
  expect(within(pane).getByRole("img", { name: "Scholarships" })).toBeInTheDocument()
})

const JUNK = ["a", "b", "c"].map((id) => email(`j${id}`, { kind: "promo", sender_name: `Shop ${id}`, subject: `Deal ${id}` }))
const junkAnswers = (more: Record<string, unknown> = {}) => ({ "/api/emails/junk": { items: JUNK, truncated: false }, ...more })
const junkCalls = (calls: Request[]) => calls.filter((c) => new URL(c.url).pathname === "/api/emails/junk")

async function openJunk(answers: Record<string, unknown> = junkAnswers()) {
  const app = render("/emails?section=other", [], answers)
  await userEvent.click(await screen.findByRole("button", { name: "Clear junk" }))
  return { ...app, dialog: await screen.findByRole("dialog", { name: "Clear junk" }) }
}

test("Clear junk is on Other only, and Gmail is not asked until it is pressed", async () => {
  const { calls } = render("/emails", [email("a")], junkAnswers())
  await screen.findByText("Subject a")
  expect(screen.queryByRole("button", { name: "Clear junk" })).not.toBeInTheDocument()
  await userEvent.click(screen.getByRole("tab", { name: "Other" }))
  await screen.findByRole("button", { name: "Clear junk" })
  expect(junkCalls(calls)).toHaveLength(0)
})

// Before the tests that toast "Archived": toasts outlive a test.
test.each([
  [409, "The junk list changed. Open it again."],
  [503, "Can't reach Gmail right now. Try again in a minute."],
])("a %i on archiving shows the engine's sentence and claims nothing", async (status, detail) => {
  const { dialog } = await openJunk(junkAnswers({ "/api/emails/archive": () => Response.json({ detail }, { status }) }))
  await userEvent.click(await within(dialog).findByRole("button", { name: "Archive 3" }))
  expect(await within(dialog).findByRole("alert")).toHaveTextContent(detail)
  expect(screen.queryByText(/Archived \d/)).not.toBeInTheDocument()
  expect(screen.getAllByText(detail)).toHaveLength(1) // told in the dialog, not in a toast too
})

test("the dialog starts with everything ticked, and archives only what stays ticked", async () => {
  const { dialog, calls } = await openJunk(junkAnswers({ "/api/emails/archive": { archived: 2, kept: 0 } }))
  expect(await within(dialog).findByText("3 newsletters and social emails in your inbox. They stay in All Mail, under their Jarvis label.")).toBeInTheDocument()
  expect(within(dialog).getByText("Shop a")).toBeInTheDocument()
  expect(within(dialog).getByText("Deal a")).toBeInTheDocument()
  for (const box of within(dialog).getAllByRole("checkbox")) expect(box).toBeChecked()
  expect(within(dialog).getByRole("button", { name: "Archive 3" })).toBeEnabled()
  expect(within(dialog).queryByText("Showing the newest 200.")).not.toBeInTheDocument()
  await userEvent.click(within(dialog).getByRole("checkbox", { name: "Deal b" }))
  await userEvent.click(within(dialog).getByRole("button", { name: "Archive 2" }))
  await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument())
  const sent = calls.find((c) => c.method === "POST")!
  expect(await sent.clone().json()).toEqual({ message_ids: ["ja", "jc"] })
  expect(screen.getByText("Archived 2")).toBeInTheDocument()
})

test("with nothing ticked there is nothing to archive", async () => {
  const { dialog } = await openJunk()
  for (const box of await within(dialog).findAllByRole("checkbox")) await userEvent.click(box)
  expect(within(dialog).getByRole("button", { name: "Archive 0" })).toBeDisabled()
})

test("an email that stayed in the inbox is said so, as an alert", async () => {
  const { dialog } = await openJunk(junkAnswers({ "/api/emails/archive": { archived: 1, kept: 1 } }))
  await userEvent.click(await within(dialog).findByRole("button", { name: "Archive 3" }))
  await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument())
  expect(screen.getByRole("alert")).toHaveTextContent("Archived 1. 1 stayed in your inbox.")
})

test.each([
  ["the engine's refusal", () => Response.json({ detail: "This engine isn't connected to Gmail." }, { status: 503 }), "This engine isn't connected to Gmail."],
  ["an unreachable engine", () => { throw new TypeError("Failed to fetch") }, "Couldn't reach the engine"],
])("a list that fails to load shows %s", async (_name, answer, sentence) => {
  const { dialog, calls } = await openJunk({ "/api/emails/junk": answer })
  expect(await within(dialog).findByRole("alert")).toHaveTextContent(sentence)
  expect(junkCalls(calls)).toHaveLength(1)
  expect(within(dialog).queryByRole("button", { name: /^Archive/ })).not.toBeInTheDocument()
})

test("an empty list says so, after Gmail has been asked", async () => {
  let answer!: (body: unknown) => void
  const { dialog } = await openJunk({ "/api/emails/junk": () => new Promise((resolve) => { answer = resolve }) })
  expect(await within(dialog).findByText("Asking Gmail…")).toBeInTheDocument()
  answer({ items: [], truncated: false })
  expect(await within(dialog).findByText("No junk in your inbox.")).toBeInTheDocument()
})

test("a truncated list says these are the newest 200", async () => {
  const { dialog } = await openJunk({ "/api/emails/junk": { items: JUNK, truncated: true } })
  expect(await within(dialog).findByText("Showing the newest 200.")).toBeInTheDocument()
})

test("opening it again asks Gmail again, with everything ticked", async () => {
  const { dialog, calls } = await openJunk()
  await userEvent.click(await within(dialog).findByRole("checkbox", { name: "Deal a" }))
  await userEvent.click(within(dialog).getByRole("button", { name: "Cancel" }))
  await userEvent.click(screen.getByRole("button", { name: "Clear junk" }))
  expect(await screen.findByRole("checkbox", { name: "Deal a" })).toBeChecked()
  expect(screen.getByRole("button", { name: "Archive 3" })).toBeInTheDocument()
  expect(junkCalls(calls)).toHaveLength(2)
})

test("offline, the dialog says so at once and nothing waits to be sent later", async () => {
  let down = false
  const answer = (body: unknown) => () => { if (down) throw new TypeError("Failed to fetch"); return body }
  const { dialog } = await openJunk({ "/api/emails/junk": answer({ items: JUNK, truncated: false }),
                                      "/api/emails/archive": answer({ archived: 3, kept: 0 }) })
  const button = await within(dialog).findByRole("button", { name: "Archive 3" })
  down = true
  act(() => onlineManager.setOnline(false))
  await userEvent.click(button)
  expect(await within(dialog).findByRole("alert")).toHaveTextContent("Couldn't reach the engine")
  await userEvent.click(within(dialog).getByRole("button", { name: "Cancel" }))
  await userEvent.click(screen.getByRole("button", { name: "Clear junk" }))
  expect(await within(await screen.findByRole("dialog")).findByRole("alert")).toHaveTextContent("Couldn't reach the engine")
})

test("while archiving, the ticks are locked and the button says so", async () => {
  const { dialog } = await openJunk(junkAnswers({ "/api/emails/archive": () => new Promise(() => {}) }))
  await userEvent.click(await within(dialog).findByRole("checkbox", { name: "Deal b" }))
  await userEvent.click(within(dialog).getByRole("button", { name: "Archive 2" }))
  expect(await within(dialog).findByRole("button", { name: "Archiving…" })).toBeDisabled()
  for (const box of within(dialog).getAllByRole("checkbox")) expect(box).toBeDisabled()
  expect(within(dialog).getByRole("checkbox", { name: "Deal a" })).toBeChecked()
  expect(within(dialog).getByRole("checkbox", { name: "Deal b" })).not.toBeChecked()
})

test("the list stays as ticked when everything else is refreshed", async () => {
  let items = JUNK
  const { dialog, calls, queryClient } = await openJunk({ "/api/emails/junk": () => ({ items, truncated: false }) })
  await userEvent.click(await within(dialog).findByRole("checkbox", { name: "Deal b" }))
  items = [...JUNK, email("jd", { subject: "Deal d" })]
  await act(() => queryClient.invalidateQueries()) // what a reconnected event stream does
  expect(junkCalls(calls)).toHaveLength(1)
  expect(within(dialog).getByRole("button", { name: "Archive 2" })).toBeInTheDocument()
})

// The last two leave toasts behind.
async function archiveThenClose() {
  let answer!: (response: unknown) => void
  const app = await openJunk(junkAnswers({ "/api/emails/archive": () => new Promise((resolve) => { answer = resolve }) }))
  await userEvent.click(await within(app.dialog).findByRole("button", { name: "Archive 3" }))
  await userEvent.click(within(app.dialog).getByRole("button", { name: "Cancel" }))
  return { ...app, answer: (response: unknown) => act(async () => answer(response)) }
}

test("a late success is told, and leaves a reopened dialog alone", async () => {
  const { answer } = await archiveThenClose()
  await userEvent.click(screen.getByRole("button", { name: "Clear junk" }))
  await screen.findByRole("button", { name: "Archive 3" })
  await answer({ archived: 3, kept: 0 })
  expect(await screen.findByText("Archived 3")).toBeInTheDocument()
  expect(screen.getByRole("dialog", { name: "Clear junk" })).toBeInTheDocument()
})

test("a failure after the dialog was closed is told in an alert toast", async () => {
  const { answer } = await archiveThenClose()
  await answer(Response.json({ detail: "Can't reach Gmail right now. Try again in a minute." }, { status: 503 }))
  const told = await screen.findAllByText("Can't reach Gmail right now. Try again in a minute.")
  expect(told).toHaveLength(1)
  expect(told[0].closest("[role=alert]")).not.toBeNull()
})
