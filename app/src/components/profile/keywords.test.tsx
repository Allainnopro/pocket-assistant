import { fireEvent, render, screen, within } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { useState } from "react"
import { expect, test } from "vitest"
import type { ProfileFormData } from "@/api/useProfileForm"
import type { TabProps } from "./AboutTab"
import { KeywordsTab } from "./KeywordsTab"
import { LocationTab } from "./LocationTab"

const FORM: ProfileFormData = {
  level: "student", interests: [], open_to: [], home: "HCMC", outside_home: 0, remote_ok: "anywhere",
  keywords: [{ word: "AI", weight: 15 }, { word: "HCMC", weight: 10 }, { word: "Senior", weight: -30 }],
  aliases: { HCMC: ["Saigon"], AI: ["artificial intelligence"] },
  filter: { drop_sender_domains: [], drop_subject_patterns: [], drop_promotions: true }, all_kinds: [],
}

const Both = (p: TabProps) => <><KeywordsTab {...p} /><LocationTab {...p} /></>

function Harness({ tab: Tab, initial, onForm }: { tab: (p: TabProps) => React.ReactNode; initial: ProfileFormData; onForm: (f: ProfileFormData) => void }) {
  const [form, setForm] = useState(initial)
  return <Tab form={form} disabled={false} update={(change) => setForm((f) => { const next = change(f); onForm(next); return next })} />
}
function show(tab: (p: TabProps) => React.ReactNode = KeywordsTab) {
  let latest = FORM
  render(<Harness tab={tab} initial={FORM} onForm={(f) => { latest = f }} />)
  return { form: () => latest, user: userEvent.setup() }
}

test("boost and penalty clouds show each keyword with its level label", () => {
  show()
  expect(screen.getByRole("button", { name: "AI · some" })).toBeTruthy()
  expect(screen.getByRole("button", { name: "HCMC · some" })).toBeTruthy()
  expect(screen.getByRole("button", { name: "Senior · a lot" })).toBeTruthy()
})

const word = () => screen.getByLabelText("New keyword")
const pick = (user: ReturnType<typeof userEvent.setup>, name: string) => user.click(screen.getByRole("button", { name }))

test("the add step starts at Boost + some, both visibly selected", () => {
  show()
  expect(screen.getByRole("button", { name: "Boost" }).getAttribute("aria-pressed")).toBe("true")
  expect(screen.getByRole("button", { name: "some", pressed: true })).toBeTruthy()
})

test("Add is disabled until a word is typed", async () => {
  const { form, user } = show()
  const add = screen.getByRole("button", { name: "Add" })
  expect(add).toBeDisabled()
  await user.type(word(), "  ")
  expect(add).toBeDisabled()
  await user.type(word(), "Python")
  await user.click(add)
  expect(form().keywords.at(-1)).toEqual({ word: "Python", weight: 15 })
  expect((word() as HTMLInputElement).value).toBe("")
})

test("a Penalty word at 'a lot' is stored as -30", async () => {
  const { form, user } = show()
  await user.type(word(), "Finance")
  await pick(user, "Penalty")
  await pick(user, "a lot")
  await user.click(screen.getByRole("button", { name: "Add" }))
  expect(form().keywords.at(-1)).toEqual({ word: "Finance", weight: -30 })
})

test("Enter in the word box also adds, but not while an IME is composing", () => {
  const { form } = show()
  fireEvent.change(word(), { target: { value: "Sài Gòn" } })
  fireEvent.keyDown(word(), { key: "Enter", isComposing: true })
  expect(form().keywords).toHaveLength(3)
  fireEvent.keyDown(word(), { key: "Enter" })
  expect(form().keywords).toHaveLength(4)
})

test("Boost and Penalty each have a help bubble that opens on focus", async () => {
  const { user } = show()
  await user.tab()
  screen.getByRole("button", { name: "What is Boost?" }).focus()
  expect((await screen.findAllByText(/Type words you want ranked higher/))[0]).toBeTruthy()
  screen.getByRole("button", { name: "What is Penalty?" }).focus()
  expect((await screen.findAllByText(/Type words you want ranked lower/))[0]).toBeTruthy()
})

test("chips show their kind", () => {
  show()
  expect(screen.getByRole("button", { name: "AI · some" }).getAttribute("data-kind")).toBe("boost")
  expect(screen.getByRole("button", { name: "Senior · a lot" }).getAttribute("data-kind")).toBe("penalty")
})

test("a word already in the other cloud is refused with the reason", async () => {
  const { form, user } = show()
  await user.type(word(), "ai{Enter}")
  expect(screen.getByRole("alert").textContent).toBe("ai is already a keyword")
  expect(form().keywords).toHaveLength(3)
})

test("the popover changes level, edits spellings, and removes the keyword", async () => {
  const { form, user } = show()
  await user.click(screen.getByRole("button", { name: "AI · some" }))
  await user.click(within(screen.getByRole("dialog")).getByRole("button", { name: "a lot" }))
  expect(form().keywords[0]).toEqual({ word: "AI", weight: 30 })
  await user.type(screen.getByLabelText("Also matches"), "ML{Enter}")
  expect(form().aliases.AI).toEqual(["artificial intelligence", "ML"])
  await user.click(screen.getByRole("button", { name: "Remove keyword" }))
  expect(form().keywords.map((k) => k.word)).toEqual(["HCMC", "Senior"])
  expect(form().aliases).toEqual({ HCMC: ["Saigon"] })
})

test("an off-scale weight is kept unless its level pill is clicked", async () => {
  const { form, user } = show()
  await user.click(screen.getByRole("button", { name: "HCMC · some" }))
  expect(form().keywords[1].weight).toBe(10)
  await user.click(within(screen.getByRole("dialog")).getByRole("button", { name: "some" }))
  expect(form().keywords[1].weight).toBe(15)
})

test("HCMC's spellings are the same list as on the Location tab; removing HCMC keeps them", async () => {
  const { form, user } = show(Both)
  await user.click(screen.getByRole("button", { name: "HCMC · some" }))
  const [popover, location] = screen.getAllByLabelText("Also matches")
  await user.type(popover, "TP.HCM{Enter}")
  expect(form().aliases.HCMC).toEqual(["Saigon", "TP.HCM"])
  expect(location.closest("div")?.parentElement?.textContent).toContain("TP.HCM")
  await user.click(screen.getByRole("button", { name: "Remove keyword" }))
  expect(form().keywords.map((k) => k.word)).toEqual(["AI", "Senior"])
  expect(form().aliases.HCMC).toEqual(["Saigon", "TP.HCM"])
})

test("Escape or a click outside closes the popover and focus returns to the chip", async () => {
  const { user } = show()
  const chip = screen.getByRole("button", { name: "AI · some" })
  await user.click(chip)
  expect(screen.getByRole("dialog")).toBeTruthy()
  await user.keyboard("{Escape}")
  expect(screen.queryByRole("dialog")).toBeNull()
  expect(document.activeElement).toBe(chip)
  await user.click(chip)
  await user.click(document.body)
  expect(screen.queryByRole("dialog")).toBeNull()
})
