import { screen, within } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { expect, test } from "vitest"
import { briefing } from "@/test/fixtures"
import { engine, renderApp } from "@/test/renderApp"

const SPEND = {
  days: [
    { day: "2026-11-02", cost_usd: 0.75, calls: 2, input_tokens: 3000, output_tokens: 400 },
    { day: "2026-11-03", cost_usd: 0.125, calls: 1, input_tokens: 1000, output_tokens: 200 },
  ],
  month_usd: 0.875,
  monthly_soft_cap_usd: 5,
}
const ITEMS = {
  weeks: [
    { week_start: "2026-11-02", by_kind: { hackathon: 3, internship: 1 }, by_source: { devpost: 3, linkedin: 1 } },
    { week_start: "2026-11-09", by_kind: { job: 2 }, by_source: { linkedin: 2 } },
  ],
}

function render(briefings: unknown[] = []) {
  return renderApp("/reports", engine({
    "/api/reports/spend": SPEND,
    "/api/reports/briefings": { briefings },
    "/api/reports/items": ITEMS,
    "/api/opportunities": { tab_total: 0, total: 0, items: [] },
    "/api/emails": { items: [], truncated: false },
  }))
}

test("the month's spend reads against the cap", async () => {
  render()
  expect(await screen.findByText("$0.88 of $5.00 this month")).toBeInTheDocument()
  expect(screen.getByRole("progressbar", { name: "Monthly budget used" })).toHaveAttribute("aria-valuenow", "18")
  expect(screen.getByText("4,000 tokens in · 600 out")).toBeInTheDocument()
})

test("no briefings shows the empty line", async () => {
  render()
  expect(await screen.findByText("No briefings yet. The first one comes at 07:30.")).toBeInTheDocument()
})

test("a past briefing's row says when and how it went, and opens to its words and items", async () => {
  render([briefing({ kind: "evening", created_at: "2026-11-15T17:30:00+00:00", sent_at: null, reason: "the AI budget for today is used up",
                     opening: "Old words." })]) // 00:30 on Monday in HCMC
  const row = (await screen.findByText("Evening wrap-up · 00:30")).closest("summary") as HTMLElement
  expect(within(row).getByText("Mon 16 Nov")).toBeVisible()
  expect(within(row).getByText("Not sent yet")).toBeVisible()
  expect(within(row).getByText("Template: the AI budget for today is used up")).toBeVisible()
  // read aloud or copied, the parts must not run together
  expect(row.textContent).toBe("Mon 16 Nov Evening wrap-up · 00:30 Not sent yet Template: the AI budget for today is used up")
  const words = screen.getByText("Old words.")
  expect(words).not.toBeVisible()
  await userEvent.click(row)
  expect(words).toBeVisible()
  expect(screen.getByRole("link", { name: "HCMC AI Hackathon 2026" })).toHaveAttribute("href", "/opportunities?tab=all&id=12")
  expect(screen.getByText("Confirm your seat")).toBeVisible()
})

test("a delivered briefing with AI words says Sent and gives no reason", async () => {
  render([briefing()])
  expect(await screen.findByText("Sent")).toBeInTheDocument()
  expect(screen.queryByText(/Template:/)).toBeNull()
})

test("items per week list each week's kinds and sources", async () => {
  render()
  const kinds = await screen.findByRole("table", { name: "Items per kind each week" })
  expect(within(kinds).getByRole("columnheader", { name: "Hackathon" })).toBeInTheDocument()
  const firstWeek = within(kinds).getByRole("row", { name: /Mon 2 Nov/ })
  expect(within(firstWeek).getAllByRole("cell").map((c) => c.textContent)).toEqual(["3", "1", "0"])
  const sources = screen.getByRole("table", { name: "Items per source each week" })
  expect(within(sources).getByRole("row", { name: /Mon 9 Nov/ })).toHaveTextContent("2")
})
