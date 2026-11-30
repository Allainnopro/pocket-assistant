import { cleanup, fireEvent, render, screen, within } from "@testing-library/react"
import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import userEvent from "@testing-library/user-event"
import { useState } from "react"
import { expect, test } from "vitest"
import type { ProfileFormData } from "@/api/useProfileForm"
import { AuthProvider, PASSWORD_KEY } from "@/api/auth"
import { keys } from "@/api/keys"
import { OnlineProvider } from "@/api/online"
import { fakeFetch } from "@/test/fakeFetch"
import { AboutTab } from "./AboutTab"
import { LocationTab } from "./LocationTab"
import { ProfileForm } from "./ProfileForm"

const FORM: ProfileFormData = {
  levels: ["student"], interests: ["machine learning"], open_to: ["hackathon"], homes: [{ name: "HCMC", country: "VN", weight: 10, area: "city" }], outside_home: -30, remote_ok: "home_countries",
  keywords: [{ word: "HCMC", weight: 10 }], aliases: { HCMC: ["Saigon"] },
  filter: { drop_sender_domains: [], drop_subject_patterns: [], drop_promotions: true }, all_kinds: ["hackathon", "job", "internship"],
}

/** A tab over real state, so the tests see what the form would hold after each edit. */
function Harness({ tab: Tab, initial, onForm }: { tab: typeof AboutTab; initial: ProfileFormData; onForm: (f: ProfileFormData) => void }) {
  const [form, setForm] = useState(initial)
  return <Tab form={form} disabled={false} update={(change) => setForm((f) => { const next = change(f); onForm(next); return next })} />
}
function show(tab: typeof AboutTab, initial: ProfileFormData = FORM) {
  let latest = initial
  render(<Harness tab={tab} initial={initial} onForm={(f) => { latest = f }} />)
  return { form: () => latest, user: userEvent.setup() }
}
const pressed = (name: string) => screen.getByRole("button", { name }).getAttribute("aria-pressed")

test("levels: search then pick adds a level, a typed one is addable, an old value shows as its own chip", async () => {
  const { form, user } = show(AboutTab, { ...FORM, levels: ["fresher"] })
  expect(screen.getByRole("button", { name: "Remove fresher" })).toBeInTheDocument()
  await user.type(screen.getByRole("combobox", { name: "Levels" }), "under")
  await user.click(screen.getByRole("option", { name: "undergraduate" }))
  expect(form().levels).toEqual(["fresher", "undergraduate"])
  await user.type(screen.getByRole("combobox", { name: "Levels" }), "gap year")
  await user.click(screen.getByRole("option", { name: 'Add "gap year"' }))
  expect(form().levels).toEqual(["fresher", "undergraduate", "gap year"])
})

test("the last level cannot be removed", async () => {
  const { form, user } = show(AboutTab)
  const remove = screen.getByRole("button", { name: "Remove student" })
  expect(remove).toBeDisabled()
  await user.type(screen.getByRole("combobox", { name: "Levels" }), "PhD")
  await user.click(screen.getByRole("option", { name: "PhD" }))
  await user.click(screen.getByRole("button", { name: "Remove student" }))
  expect(form().levels).toEqual(["PhD"])
  expect(screen.getByRole("button", { name: "Remove PhD" })).toBeDisabled()
})

test("interests: search shows matches under their field; picking adds a chip that can be removed", async () => {
  const { form, user } = show(AboutTab)
  await user.type(screen.getByRole("combobox", { name: "Interests" }), "fin")
  expect(screen.getByText("finance & accounting")).toBeInTheDocument()
  await user.click(screen.getByRole("option", { name: "fintech" }))
  expect(form().interests).toEqual(["machine learning", "fintech"])
  await user.click(screen.getByRole("button", { name: "Remove machine learning" }))
  expect(form().interests).toEqual(["fintech"])
})

test("interests: Browse lists every field; clicking toggles; selected stays filled when disabled", async () => {
  const { form, user } = show(AboutTab)
  await user.click(screen.getByRole("button", { name: "Browse" }))
  expect(screen.getAllByRole("group").length).toBeGreaterThanOrEqual(16)
  const ml = screen.getByRole("button", { name: "machine learning" })
  expect(ml).toHaveAttribute("aria-pressed", "true")
  await user.click(ml)
  expect(form().interests).toEqual([])
  await user.click(screen.getByRole("button", { name: "fintech" }))
  expect(form().interests).toEqual(["fintech"])
  cleanup()
  render(<AboutTab form={FORM} disabled update={() => {}} />)
  fireEvent.click(screen.getByRole("button", { name: "Browse" }))
  const off = screen.getByRole("button", { name: "machine learning" })
  expect(off).toBeDisabled()
  expect(off).toHaveAttribute("data-selected", "true")
})

test("show me: chips use format names and icons; search adds a kind; no free-text row", async () => {
  const { form, user } = show(AboutTab, { ...FORM, all_kinds: ["hackathon", "job", "internship", "scholarship"] })
  const chip = screen.getByRole("button", { name: "Remove Hackathon" })
  expect(chip.parentElement?.querySelector("svg:not(button svg)")).not.toBeNull()
  await user.type(screen.getByRole("combobox", { name: "Show me" }), "schol")
  await user.click(screen.getByRole("option", { name: "Scholarship" }))
  expect(form().open_to).toEqual(["hackathon", "scholarship"])
  await user.type(screen.getByRole("combobox", { name: "Show me" }), "zzz")
  expect(screen.queryByRole("option")).toBeNull()
})

test("home spellings edit the shared aliases list", async () => {
  const { form, user } = show(LocationTab)
  await user.type(screen.getByLabelText("Also matches"), "Sài Gòn{Enter}")
  expect(form().aliases).toEqual({ HCMC: ["Saigon", "Sài Gòn"] })
})

test("renaming a home that is also a keyword leaves its spellings on the keyword", async () => {
  const { form, user } = show(LocationTab)
  const home = screen.getByLabelText("Home")
  await user.clear(home)
  await user.type(home, "Hanoi")
  expect(form().home).toBe("HCMC") // nothing applied while typing
  await user.tab()
  expect(form().home).toBe("Hanoi")
  expect(form().aliases).toEqual({ HCMC: ["Saigon"] })
  expect(form().keywords).toEqual(FORM.keywords)
})

test("typing through another word's name leaves its list alone; a home that is no keyword carries its spellings", async () => {
  const { form, user } = show(LocationTab, { ...FORM, home: "Da Nang", aliases: { "Da Nang": ["DN"], HCMC: ["Saigon"] } })
  const home = screen.getByLabelText("Home")
  await user.clear(home)
  await user.type(home, "HCMCity")
  await user.tab()
  expect(form().aliases).toEqual({ HCMC: ["Saigon"], HCMCity: ["DN"] })
})

test("a pause mid-typing keeps the trailing space; Enter applies the trimmed name", async () => {
  const { form, user } = show(LocationTab, { ...FORM, keywords: [] })
  const home = screen.getByLabelText("Home")
  await user.clear(home)
  await user.type(home, "Ha ")
  expect(home).toHaveValue("Ha ")
  expect(form().home).toBe("HCMC")
  await user.type(home, "noi {Enter}")
  expect(form().home).toBe("Ha noi")
  expect(form().aliases).toEqual({ "Ha noi": ["Saigon"] })
  const before = form()
  await user.type(home, " ")
  await user.tab()
  expect(form()).toBe(before) // the same trimmed name changes nothing
})

test("renaming home onto a word with its own list merges without duplicates", async () => {
  const { form, user } = show(LocationTab, { ...FORM, home: "HCM", aliases: { HCM: ["Saigon"], HCMC: ["Saigon", "SG"] } })
  await user.type(screen.getByLabelText("Home"), "C{Enter}")
  expect(form().aliases).toEqual({ HCMC: ["Saigon", "SG"] })
})

test("also matches is disabled while home is empty", async () => {
  const { user } = show(LocationTab, { ...FORM, home: "" })
  expect(screen.getByLabelText("Also matches")).toBeDisabled()
  await user.type(screen.getByLabelText("Home"), "Hue{Enter}")
  expect(screen.getByLabelText("Also matches")).toBeEnabled()
})

test("outside home shows the nearest pill for -20 and sends -20 back if untouched", async () => {
  const { form, user } = show(LocationTab, { ...FORM, outside_home: -20 })
  expect(pressed("Prefer home")).toBe("true")
  await user.type(screen.getByLabelText("Also matches"), "x{Enter}")
  expect(form().outside_home).toBe(-20)
  await user.click(screen.getByRole("button", { name: "Home only" }))
  expect(form().outside_home).toBe(-100)
})

test("remote pills map to the stored words", async () => {
  const { form, user } = show(LocationTab)
  await user.click(screen.getByRole("button", { name: "Vietnam only" }))
  expect(form().remote_ok).toBe("vietnam")
  await user.click(screen.getByRole("button", { name: "No remote" }))
  expect(form().remote_ok).toBe("no")
})

test("offline with an unsaved edit, the status says it is waiting for the engine", async () => {
  sessionStorage.setItem(PASSWORD_KEY, "pw")
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  queryClient.setQueryData(keys.profileDraft, { ...FORM, levels: ["junior"] }) // an edit parked while offline
  const { fetch } = fakeFetch(() => Response.json(FORM))
  render(
    <QueryClientProvider client={queryClient}>
      <OnlineProvider value={false}><AuthProvider fetch={fetch}><ProfileForm /></AuthProvider></OnlineProvider>
    </QueryClientProvider>,
  )
  expect(await screen.findByRole("status")).toHaveTextContent("Waiting for the engine…")
})
