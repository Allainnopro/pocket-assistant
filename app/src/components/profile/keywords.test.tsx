import { fireEvent, render, screen } from "@testing-library/react"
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

test("adding a keyword starts at 'some' in its cloud", async () => {
  const { form, user } = show()
  await user.type(screen.getByLabelText("Add boost keyword"), " Python {Enter}")
  await user.type(screen.getByLabelText("Add penalty keyword"), "Unpaid{Enter}")
  expect(form().keywords.slice(-2)).toEqual([{ word: "Python", weight: 15 }, { word: "Unpaid", weight: -15 }])
})

test("Enter while an IME is composing doesn't add the keyword", () => {
  const { form } = show()
  const input = screen.getByLabelText("Add boost keyword")
  fireEvent.change(input, { target: { value: "Sài Gòn" } })
  fireEvent.keyDown(input, { key: "Enter", isComposing: true })
  expect(form().keywords).toHaveLength(3)
  fireEvent.keyDown(input, { key: "Enter" })
  expect(form().keywords).toHaveLength(4)
})

test("a word already in the other cloud is refused with the reason", async () => {
  const { form, user } = show()
  await user.type(screen.getByLabelText("Add penalty keyword"), "ai{Enter}")
  expect(screen.getByRole("alert").textContent).toBe("ai is already a keyword")
  expect(form().keywords).toHaveLength(3)
})

test("the popover changes level, edits spellings, and removes the keyword", async () => {
  const { form, user } = show()
  await user.click(screen.getByRole("button", { name: "AI · some" }))
  await user.click(screen.getByRole("button", { name: "a lot" }))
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
  await user.click(screen.getByRole("button", { name: "some" }))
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
