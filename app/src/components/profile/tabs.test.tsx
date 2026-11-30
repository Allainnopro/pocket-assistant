import { cleanup, fireEvent, render, screen, within } from "@testing-library/react"
import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import userEvent from "@testing-library/user-event"
import { useState } from "react"
import { expect, test, vi } from "vitest"
import type { ProfileFormData } from "@/api/useProfileForm"
import { AuthProvider, PASSWORD_KEY } from "@/api/auth"
import { keys } from "@/api/keys"
import { OnlineProvider } from "@/api/online"
import { loadPlaces } from "@/lib/search"
import { fakeFetch } from "@/test/fakeFetch"
import { AboutTab } from "./AboutTab"
import { LocationTab } from "./LocationTab"
import { ProfileForm } from "./ProfileForm"

vi.mock("@/lib/search", async (orig) => {
  const m = await orig<typeof import("@/lib/search")>()
  return { ...m, loadPlaces: vi.fn(m.loadPlaces) }
})

const FORM: ProfileFormData = {
  levels: ["student"], interests: ["machine learning"], open_to: ["hackathon"], homes: [{ name: "HCMC", country: "VN", weight: 10, area: "city" }], outside_home: -30, remote_ok: "home_countries",
  keywords: [], aliases: { HCMC: ["Saigon"] },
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

const SYD = "Sydney, New South Wales, Australia"
const pickSydney = async (user: ReturnType<typeof userEvent.setup>) => {
  await user.type(screen.getByRole("combobox", { name: "Home" }), "sydney")
  await user.click(await screen.findByRole("option", { name: SYD }))
}

test("add step: place then level then Add; Add stays disabled until a level is chosen", async () => {
  const { form, user } = show(LocationTab)
  await pickSydney(user)
  const add = screen.getByRole("button", { name: "Add" })
  expect(add).toBeDisabled()
  expect(form().homes).toHaveLength(1)
  await user.click(screen.getByRole("button", { name: "a lot" }))
  await user.click(add)
  expect(form().homes.at(-1)).toEqual({ name: "Sydney", country: "AU", area: "city", weight: 30 })
  expect(form().aliases.Sydney).toContain("Syd")
  expect(form().aliases.HCMC).toEqual(["Saigon"])
})

test("a place whose name is already a home is marked added and adds nothing", async () => {
  const { form, user } = show(LocationTab, { ...FORM, homes: [{ name: "Sydney", country: "AU", weight: 15, area: "city" }] })
  await user.type(screen.getByRole("combobox", { name: "Home" }), "sydney")
  await user.click(await screen.findByRole("option", { name: new RegExp(SYD) }))
  expect(screen.queryByRole("button", { name: "Add" })).toBeNull()
  expect(form().homes).toHaveLength(1)
})

test("a place named like one of a home's spellings is that home: marked added, adds nothing", async () => {
  // The migrated home is "HCMC"; the place list calls it "Ho Chi Minh City", which is one of its spellings
  const { form, user } = show(LocationTab, { ...FORM, aliases: { HCMC: ["Ho Chi Minh City", "Saigon"] } })
  await user.type(screen.getByRole("combobox", { name: "Home" }), "ho chi minh")
  const row = await screen.findByRole("option", { name: /^Ho Chi Minh City, .*already added/ })
  await user.click(row)
  expect(screen.queryByRole("button", { name: "Add" })).toBeNull()
  expect(form().homes).toHaveLength(1)
})

test("a place whose name is already a keyword cannot be added as a home", async () => {
  const { form, user } = show(LocationTab, { ...FORM, keywords: [{ word: "Sydney", weight: 15 }] })
  await user.type(screen.getByRole("combobox", { name: "Home" }), "sydney")
  await user.click(await screen.findByRole("option", { name: new RegExp(SYD) }))
  expect(screen.queryByRole("button", { name: "Add" })).toBeNull()
  expect(form().homes).toHaveLength(1)
})

test("chip popover: nearest level shown, level change, spellings, make main, remove", async () => {
  const two = { ...FORM, homes: [...FORM.homes, { name: "Hue", country: "VN", weight: 5, area: "city" as const }], aliases: { HCMC: ["Saigon"], Hue: ["Huế"] } }
  const { form, user } = show(LocationTab, two)
  expect(screen.getByRole("button", { name: "HCMC · some · Main" })).toBeInTheDocument()
  expect(screen.queryByText("Main", { exact: true })).toBeNull() // only the first chip says Main
  await user.click(screen.getByRole("button", { name: "Hue · a little" }))
  const dialog = within(screen.getByRole("dialog"))
  await user.click(dialog.getByRole("button", { name: "a lot" }))
  expect(form().homes[1].weight).toBe(30)
  await user.type(dialog.getByLabelText("Also matches"), "Hue city{Enter}")
  expect(form().aliases.Hue).toEqual(["Huế", "Hue city"])
  await user.click(dialog.getByRole("button", { name: "Make main" }))
  expect(form().homes.map((h) => h.name)).toEqual(["Hue", "HCMC"])
  expect(screen.getByRole("button", { name: "Hue · a lot · Main" })).toBeInTheDocument()
  expect(within(screen.getByRole("dialog")).queryByRole("button", { name: "Make main" })).toBeNull()
  await user.click(screen.getByRole("button", { name: "Remove home" }))
  expect(form().homes.map((h) => h.name)).toEqual(["HCMC"])
  expect(form().aliases).toEqual({ HCMC: ["Saigon"] })
})

test("an off-scale home weight is kept unless a level pill is clicked", async () => {
  const { form, user } = show(LocationTab)
  await user.click(screen.getByRole("button", { name: "HCMC · some · Main" }))
  expect(form().homes[0].weight).toBe(10)
  await user.click(within(screen.getByRole("dialog")).getByRole("button", { name: "some" }))
  expect(form().homes[0].weight).toBe(15)
})

test("a home without a country asks to be picked again", () => {
  show(LocationTab, { ...FORM, homes: [{ name: "Old home", country: "", weight: 15, area: "city" }] })
  expect(screen.getByText("Pick this place again")).toBeInTheDocument()
})

test("outside home shows the nearest pill for -20 and sends -20 back if untouched", async () => {
  const { form, user } = show(LocationTab, { ...FORM, outside_home: -20 })
  expect(pressed("Prefer home")).toBe("true")
  expect(form().outside_home).toBe(-20)
  await user.click(screen.getByRole("button", { name: "Home only" }))
  expect(form().outside_home).toBe(-100)
})

test("remote pills map to the stored words", async () => {
  const { form, user } = show(LocationTab)
  expect(pressed("Only in my home countries")).toBe("true")
  await user.click(screen.getByRole("button", { name: "Anywhere" }))
  expect(form().remote_ok).toBe("anywhere")
  await user.click(screen.getByRole("button", { name: "No" }))
  expect(form().remote_ok).toBe("no")
  await user.click(screen.getByRole("button", { name: "Only in my home countries" }))
  expect(form().remote_ok).toBe("home_countries")
})

test("GeoNames attribution links to geonames.org", () => {
  show(LocationTab)
  expect(screen.getByRole("link", { name: "GeoNames" })).toHaveAttribute("href", "https://www.geonames.org")
  expect(screen.getByText(/Places:/)).toHaveTextContent("Places: GeoNames (CC-BY 4.0)")
})

test("the places file loads only when the Location tab opens", async () => {
  vi.mocked(loadPlaces).mockClear()
  show(AboutTab)
  expect(loadPlaces).not.toHaveBeenCalled()
  cleanup()
  show(LocationTab)
  expect(loadPlaces).toHaveBeenCalledTimes(1)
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
