import { fireEvent, screen, waitFor, within } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { afterEach, expect, test, vi, type Mock } from "vitest"
import { keys } from "@/api/keys"
import { engine, renderApp } from "@/test/renderApp"
import { inTheApp } from "@/test/tauri"

type Settings = Record<string, unknown>
function settings(gmail: Record<string, unknown> = {}, more: Settings = {}): Settings {
  return {
    connections: {
      gmail: { address: "me@gmail.com", signed_in: true, last_ok_check_at: "2026-11-17T14:42:00+00:00", ...gmail },
      anthropic: { key_saved: true },
      youtube: { key_saved: true },
      spotify: { signed_in: false, renew_by: null, expired: false },
      telegram: { paired: false, blocked: false, token_saved: false },
    },
    caps: { monthly_soft_usd: 5, daily_usd: 1 },
    for_you_min_score: 60,
    profile: { levels: ["student"], interests: ["machine learning", "LLM apps"], open_to: ["hackathon", "internship"], homes: ["Ho Chi Minh City"], remote_ok: "home_countries" },
    profile_path: "C:\\Users\\Me\\pocket-assistant\\profile.toml",
    ...more,
  }
}

const FORM = {
  levels: ["student"], interests: ["machine learning", "LLM apps"], open_to: ["hackathon", "internship"], homes: [{ name: "Ho Chi Minh City", country: "VN", weight: 10, area: "city" }], outside_home: -30, remote_ok: "home_countries",
  keywords: [], aliases: {},
  filter: { drop_sender_domains: ["spam.example"], drop_subject_patterns: ["unsubscribe"], drop_promotions: true }, all_kinds: ["hackathon", "job", "internship"],
}

/** The engine's answer to a save: the saved profile, plus the kinds list it always adds. */
const echo = async (r: Request) => ({ ...(await r.json()), all_kinds: FORM.all_kinds })

function render(data: Settings, answers: Record<string, unknown> = {}) {
  return renderApp("/settings", engine({
    "/api/settings": data,
    "/api/profile": FORM,
    "/api/opportunities": { tab_total: 0, total: 0, items: [] },
    "/api/emails": { items: [], truncated: false },
    ...answers,
  }))
}

afterEach(() => {
  vi.restoreAllMocks()
  delete (window as { __TAURI__?: unknown }).__TAURI__
})

test("Gmail shows signed in", async () => {
  render(settings())
  const gmail = (await screen.findByText("Gmail")).closest("[data-connection]") as HTMLElement
  expect(within(gmail).getByText("me@gmail.com")).toBeInTheDocument()
  expect(within(gmail).getByText("Signed in")).toBeInTheDocument()
})

test("an expired Gmail sign-in is an alert with the command to fix it", async () => {
  render(settings({ signed_in: false }))
  const gmail = (await screen.findByText("Gmail")).closest("[data-connection]") as HTMLElement
  expect(within(gmail).getByText("Sign-in expired").closest("[data-severity]")).toHaveClass("text-alert")
  expect(within(gmail).getByText("on the VM, as pocket: assistant set-key gmail (see deploy/README.md)")).toBeInTheDocument()
})

const telegramRow = async () => (await screen.findByText("Telegram")).closest("[data-connection]") as HTMLElement
const withTelegram = (telegram: Settings) =>
  settings({}, { connections: { ...(settings().connections as Settings), telegram } })

test("Telegram without a token says how to save one", async () => {
  render(settings())
  const row = await telegramRow()
  expect(within(row).getByText("on the VM, as pocket: assistant set-key telegram (see deploy/README.md)")).toBeInTheDocument()
  expect(within(row).queryByRole("button", { name: "Pair" })).toBeNull()
})

test("Pair shows the code to send the bot", async () => {
  const { calls } = render(withTelegram({ paired: false, blocked: false, token_saved: true }),
    { "/api/telegram/pair": { code: "482913", expires_at: "2099-11-03T03:10:00+00:00" } })
  fireEvent.click(within(await telegramRow()).getByRole("button", { name: "Pair" }))
  expect(await screen.findByText("/start 482913")).toBeInTheDocument()
  expect(screen.getByText(/until 10:10/)).toBeInTheDocument() // 03:10 UTC is 10:10 in HCMC
  expect(calls.some((c) => c.method === "POST" && new URL(c.url).pathname === "/api/telegram/pair")).toBe(true)
})

test("an expired code gives the Pair button back", async () => {
  render(withTelegram({ paired: false, blocked: false, token_saved: true }),
    { "/api/telegram/pair": { code: "482913", expires_at: "2020-01-01T00:00:00+00:00" } })
  fireEvent.click(within(await telegramRow()).getByRole("button", { name: "Pair" }))
  expect(await within(await telegramRow()).findByRole("button", { name: "Pair" })).toBeInTheDocument()
  expect(screen.queryByText("/start 482913")).toBeNull()
})

test("paired shows Unpair, which posts and refetches settings", async () => {
  let paired = true
  const { calls } = render(withTelegram({ paired: true, blocked: false, token_saved: true }), {
    "/api/settings": () => withTelegram({ paired, blocked: false, token_saved: true }),
    "/api/telegram/unpair": () => { paired = false; return { ok: true } },
  })
  const row = await telegramRow()
  expect(within(row).getByText("Paired")).toBeInTheDocument()
  fireEvent.click(within(row).getByRole("button", { name: "Unpair" }))
  expect(await within(row).findByRole("button", { name: "Pair" })).toBeInTheDocument()
  expect(calls.some((c) => c.method === "POST" && new URL(c.url).pathname === "/api/telegram/unpair")).toBe(true)
})

test("a blocked bot asks to press Start, with Unpair", async () => {
  render(withTelegram({ paired: true, blocked: true, token_saved: true }))
  const row = await telegramRow()
  expect(within(row).getByText("Bot blocked").closest("[data-severity]")).toHaveClass("text-alert")
  expect(within(row).getByText("press Start in your Telegram chat with the bot")).toBeInTheDocument()
  expect(within(row).getByRole("button", { name: "Unpair" })).toBeInTheDocument()
})

const spotifyRow = async () => (await screen.findByText("Spotify")).closest("[data-connection]") as HTMLElement
const withSpotify = (spotify: Settings) =>
  settings({}, { connections: { ...(settings().connections as Settings), spotify } })
const LOGIN = "on the VM, as pocket: assistant spotify login (see deploy/README.md)"

test("Spotify not set up shows the sign-in command", async () => {
  render(settings())
  expect(within(await spotifyRow()).getByText(LOGIN)).toBeInTheDocument()
})

test("Spotify connected shows when to sign in again", async () => {
  render(withSpotify({ signed_in: true, renew_by: "2027-04-01", expired: false }))
  expect(within(await spotifyRow()).getByText("Connected · sign in again by 2027-04-01")).toBeInTheDocument()
})

test("an expired Spotify sign-in is an alert with the command", async () => {
  render(withSpotify({ signed_in: true, renew_by: "2026-06-01", expired: true }))
  const row = await spotifyRow()
  expect(within(row).getByText("Sign-in expired").closest("[data-severity]")).toHaveClass("text-alert")
  expect(within(row).getByText(LOGIN)).toBeInTheDocument()
})

test("limits are read-only and name their config.toml keys", async () => {
  render(settings())
  expect(await screen.findByText("[llm] monthly_soft_cap_usd")).toBeInTheDocument()
  expect(screen.getByText("[llm] daily_cap_usd")).toBeInTheDocument()
  expect(screen.getByText("[dashboard] for_you_min_score")).toBeInTheDocument()
  expect(screen.getByText("$5.00")).toBeInTheDocument()
  expect(screen.getByText("Restart the engine after changing config.toml.")).toBeInTheDocument()
  expect(screen.queryAllByRole("textbox")).toHaveLength(0)
  expect(screen.queryAllByRole("spinbutton")).toHaveLength(0)
})

test("the profile form shows the stored values", async () => {
  render(settings())
  expect(await screen.findByText("machine learning")).toBeInTheDocument()
  expect(screen.getByRole("button", { name: "Remove Hackathon" })).toBeInTheDocument()
})

test("the four tabs render and the status shows Saving… then Saved ✓", async () => {
  const user = userEvent.setup()
  render(settings(), { "/api/profile": (_u: URL, r: Request) => (r.method === "PUT" ? echo(r) : FORM) })
  for (const name of ["About you", "Location", "Keywords", "Advanced"]) expect(await screen.findByRole("tab", { name })).toBeInTheDocument()
  expect(screen.queryByText("Saving…")).toBeNull()
  await user.click(screen.getByRole("button", { name: "Remove LLM apps" }))
  expect(screen.getByText("Saving…")).toBeInTheDocument()
  expect(await screen.findByText("Saved ✓", {}, { timeout: 3000 })).toBeInTheDocument()
})

test("a refused save shows Couldn't save: <reason>", async () => {
  const user = userEvent.setup()
  render(settings(), { "/api/profile": (_u: URL, r: Request) => (r.method === "PUT" ? Response.json({ detail: "same word twice" }, { status: 400 }) : FORM) })
  await user.click(await screen.findByRole("button", { name: "Remove LLM apps" }))
  expect(await screen.findByText("Couldn't save: same word twice", {}, { timeout: 3000 })).toBeInTheDocument()
})

test("opening Advanced flushes pending edits first", async () => {
  const user = userEvent.setup()
  const { calls } = render(settings(), { "/api/profile": (_u: URL, r: Request) => (r.method === "PUT" ? echo(r) : FORM), "/api/profile/text": { text: TOML } })
  await user.click(await screen.findByRole("button", { name: "Remove LLM apps" }))
  expect(calls.some((c) => c.method === "PUT")).toBe(false) // still inside the 1 s pause
  await user.click(screen.getByRole("tab", { name: "Advanced" }))
  expect(calls.filter((c) => c.method === "PUT")).toHaveLength(1)
  expect(await screen.findByRole("textbox", { name: "profile.toml" })).toBeInTheDocument()
})

test("filter: blocked domains and subject phrases as tags; promotions toggle", async () => {
  const user = userEvent.setup()
  let sent: Record<string, unknown> = {}
  render(settings(), {
    "/api/profile": async (_u: URL, r: Request) => {
      if (r.method !== "PUT") return FORM
      sent = await r.json()
      return { ...sent, all_kinds: FORM.all_kinds }
    },
    "/api/profile/text": { text: TOML },
  })
  await user.click(await screen.findByRole("tab", { name: "Advanced" }))
  expect(await screen.findByText("spam.example")).toBeInTheDocument()
  expect(screen.getByText("unsubscribe")).toBeInTheDocument()
  await user.type(screen.getByLabelText("Blocked sender domains"), "junk.test{Enter}")
  await user.type(screen.getByLabelText("Subject phrases to skip"), "sale{Enter}")
  await user.click(screen.getByRole("button", { name: "Skip Gmail's Promotions tab" }))
  await user.click(screen.getByRole("tab", { name: "About you" })) // leaving the form must not lose edits
  await waitFor(() => expect(sent.filter).toEqual({ drop_sender_domains: ["spam.example", "junk.test"], drop_subject_patterns: ["unsubscribe", "sale"], drop_promotions: false }), { timeout: 3000 })
})

test("Copy puts the profile path on the clipboard", async () => {
  const writeText = vi.fn(async () => {})
  Object.defineProperty(navigator, "clipboard", { value: { writeText }, configurable: true })
  render(settings())
  const path = await screen.findByText("C:\\Users\\Me\\pocket-assistant\\profile.toml")
  fireEvent.click(within(path.closest("[data-copy]") as HTMLElement).getByRole("button", { name: "Copy" }))
  await waitFor(() => expect(writeText).toHaveBeenCalledWith("C:\\Users\\Me\\pocket-assistant\\profile.toml"))
})

test("Rescore reports what it did", async () => {
  const { calls } = render(settings(), { "/api/settings/rescore": { rescored: 12, expired: 1 } })
  fireEvent.click(await screen.findByRole("button", { name: "Rescore" }))
  expect(await screen.findByText("Rescored 12 · 1 expired")).toBeInTheDocument()
  expect(calls.some((c) => c.method === "POST" && new URL(c.url).pathname === "/api/settings/rescore")).toBe(true)
})

test("a failed load says so, and Try again loads it", async () => {
  let fail = true
  render(settings(), { "/api/settings": () => (fail ? Response.json({ detail: "busy" }, { status: 500 }) : settings()) })
  expect(await screen.findByText("Couldn't load this from the engine.")).toBeInTheDocument()
  fail = false
  fireEvent.click(screen.getByRole("button", { name: "Try again" }))
  expect(await screen.findByText("Connected accounts")).toBeInTheDocument()
})

test("Settings is a plain list split by bold headings, not boxes", async () => {
  render(settings())
  for (const name of ["Connected accounts", "Limits", "Profile"]) {
    const heading = await screen.findByRole("heading", { level: 2, name })
    expect(heading).toHaveClass("font-semibold")
    const section = heading.closest("section") as HTMLElement
    expect(section).not.toHaveClass("rounded-xl")
    expect(section).not.toHaveClass("border")
  }
})

const TOML = 'level = "student"\n'
const INTERN = 'level = "intern"\n'
const editor = async () => {
  await userEvent.click(await screen.findByRole("tab", { name: "Advanced" }))
  return (await screen.findByRole("textbox", { name: "profile.toml" })) as HTMLTextAreaElement
}
const saveButton = () => screen.getByRole("button", { name: "Save" })

test("shows profile.toml and saves an edit", async () => {
  let sent: unknown
  const { calls } = render(settings(), {
    "/api/profile/text": async (_url: URL, request: Request) => {
      if (request.method !== "PUT") return { text: TOML }
      sent = await request.json()
      return sent
    },
  })
  const box = await editor()
  expect(box.value).toBe(TOML)
  expect(box).toHaveClass("font-mono")
  fireEvent.change(box, { target: { value: INTERN } })
  fireEvent.click(saveButton())
  expect(await screen.findByText("Saved. Rankings update within 30 seconds.")).toBeInTheDocument()
  const put = calls.find((c) => c.method === "PUT")!
  expect(new URL(put.url).pathname).toBe("/api/profile/text")
  expect(sent).toEqual({ text: INTERN })
  await waitFor(() => expect(saveButton()).toBeDisabled())
  expect(box.value).toBe(INTERN)
})

test("a broken profile shows the engine's message and keeps the edits", async () => {
  render(settings(), {
    "/api/profile/text": (_url: URL, request: Request) =>
      request.method === "PUT" ? Response.json({ detail: "Expected '=' at line 1" }, { status: 400 }) : { text: TOML },
  })
  const box = await editor()
  fireEvent.change(box, { target: { value: "oops" } })
  fireEvent.click(saveButton())
  expect(await screen.findByText("Expected '=' at line 1")).toBeInTheDocument()
  expect(box.value).toBe("oops")
  expect(saveButton()).toBeEnabled()
})

test("save is disabled until something changes", async () => {
  render(settings(), { "/api/profile/text": { text: TOML } })
  const box = await editor()
  expect(saveButton()).toBeDisabled()
  fireEvent.change(box, { target: { value: TOML + "x" } })
  expect(saveButton()).toBeEnabled()
  fireEvent.change(box, { target: { value: TOML } })
  expect(saveButton()).toBeDisabled()
})

test("another device's save refreshes the text unless I'm editing", async () => {
  let text = TOML
  const { queryClient } = render(settings(), { "/api/profile/text": () => ({ text }) })
  const box = await editor()
  text = 'level = "grad"\n'
  await queryClient.invalidateQueries({ queryKey: keys.profileText })
  await waitFor(() => expect(box.value).toBe('level = "grad"\n'))
  fireEvent.change(box, { target: { value: "mine" } })
  text = 'level = "phd"\n'
  await queryClient.invalidateQueries({ queryKey: keys.profileText })
  expect(box.value).toBe("mine")
})

async function failSave(answer: Response) {
  render(settings(), {
    "/api/profile/text": (_url: URL, request: Request) => (request.method === "PUT" ? answer : { text: TOML }),
  })
  const box = await editor()
  fireEvent.change(box, { target: { value: "oops" } })
  fireEvent.click(saveButton())
  return box
}

test("a plain-text 413 with no status text still says why", async () => {
  const box = await failSave(new Response("Request body too large", { status: 413 }))
  expect(await screen.findByText("profile.toml can be at most 64 KB.")).toBeInTheDocument()
  expect(box.value).toBe("oops")
})

test("a 422 with a list of problems shows the fallback message", async () => {
  await failSave(Response.json({ detail: [{ msg: "bad" }] }, { status: 422 }))
  expect(await screen.findByText("Couldn't save. Try again.")).toBeInTheDocument()
})

test("a broken profile.toml shows the engine's message and the raw editor to fix it", async () => {
  let sent: unknown
  render(settings(), {
    "/api/profile": () => Response.json({ detail: "profile.toml is not valid TOML: line 1" }, { status: 422 }),
    "/api/profile/text": async (_u: URL, r: Request) => (r.method === "PUT" ? (sent = await r.json()) : { text: "level = [" }),
  })
  expect(await screen.findByText("profile.toml is not valid TOML: line 1")).toBeInTheDocument()
  const box = (await screen.findByRole("textbox", { name: "profile.toml" })) as HTMLTextAreaElement
  fireEvent.change(box, { target: { value: TOML } })
  fireEvent.click(saveButton())
  await waitFor(() => expect(sent).toEqual({ text: TOML }))
})

test("a missing profile.toml gets an empty raw editor", async () => {
  render(settings(), {
    "/api/profile": () => Response.json({ detail: "No profile.toml; copy profile.example.toml" }, { status: 422 }),
    "/api/profile/text": () => Response.json({ detail: "No profile.toml yet." }, { status: 404 }),
  })
  expect(await screen.findByText("No profile.toml; copy profile.example.toml")).toBeInTheDocument()
  const box = (await screen.findByRole("textbox", { name: "profile.toml" })) as HTMLTextAreaElement
  expect(box.value).toBe("")
  fireEvent.change(box, { target: { value: TOML } })
  expect(saveButton()).toBeEnabled()
})

test("a raw save drops a refused form edit so it can't overwrite the file later", async () => {
  const user = userEvent.setup()
  const { calls } = render(settings(), {
    "/api/profile": (_u: URL, r: Request) => (r.method === "PUT" ? Response.json({ detail: "same word twice" }, { status: 400 }) : FORM),
    "/api/profile/text": async (_u: URL, r: Request) => (r.method === "PUT" ? await r.json() : { text: TOML }),
  })
  await user.click(await screen.findByRole("button", { name: "Remove LLM apps" }))
  expect(await screen.findByText("Couldn't save: same word twice", {}, { timeout: 3000 })).toBeInTheDocument()
  const box = await editor()
  fireEvent.change(box, { target: { value: INTERN } })
  fireEvent.click(saveButton())
  await waitFor(() => expect(screen.queryByText("Couldn't save: same word twice")).toBeNull())
  await user.click(screen.getByRole("tab", { name: "About you" }))
  expect(screen.getByRole("button", { name: "Remove LLM apps" })).toBeInTheDocument() // the engine's values again
  const formPuts = () => calls.filter((c) => c.method === "PUT" && new URL(c.url).pathname === "/api/profile")
  expect(formPuts()).toHaveLength(1)
})

test("unsaved raw text disables the filter controls until saved or undone", async () => {
  render(settings(), { "/api/profile/text": { text: TOML } })
  const box = await editor()
  fireEvent.change(box, { target: { value: TOML + "x" } })
  expect(screen.getByLabelText("Blocked sender domains")).toBeDisabled()
  expect(screen.getByRole("button", { name: "Skip Gmail's Promotions tab" })).toBeDisabled()
  expect(screen.getByText("Save or undo the raw edit first")).toBeInTheDocument()
  fireEvent.change(box, { target: { value: TOML } })
  expect(screen.getByLabelText("Blocked sender domains")).toBeEnabled()
})

test("a form save refreshes a clean raw box", async () => {
  const user = userEvent.setup()
  let text = TOML
  render(settings(), {
    "/api/profile": async (_u: URL, r: Request) => {
      if (r.method !== "PUT") return FORM
      text = 'drop_sender_domains = ["junk.test"]\n'
      return echo(r)
    },
    "/api/profile/text": () => ({ text }),
  })
  const box = await editor()
  await user.type(screen.getByLabelText("Blocked sender domains"), "junk.test{Enter}")
  await waitFor(() => expect(box.value).toBe('drop_sender_domains = ["junk.test"]\n'), { timeout: 3000 })
})

test("YouTube shows key saved, or the command to save one", async () => {
  const { unmount } = render(settings())
  const saved = (await screen.findByText("YouTube")).closest("[data-connection]") as HTMLElement
  expect(within(saved).getByText("Key saved")).toBeInTheDocument()
  unmount()
  render(settings({}, { connections: { gmail: { address: "me@gmail.com", signed_in: true, last_ok_check_at: null }, anthropic: { key_saved: true }, youtube: { key_saved: false }, telegram: { paired: false } } }))
  const missing = (await screen.findByText("YouTube")).closest("[data-connection]") as HTMLElement
  expect(within(missing).getByText("No key yet").closest("[data-severity]")).toHaveClass("text-alert")
  expect(within(missing).getByText("on the VM, as pocket: assistant set-key youtube (see deploy/README.md)")).toBeInTheDocument()
})

// --- desktop agent: hotkey and app list (Tauri commands) ---
let invoke: Mock<(cmd: string, args?: Record<string, unknown>) => Promise<unknown>>
let hotkey: string
let startupError: string | null
let setResult: string | null // an error text, or null for success

let remote = false
let projects: Array<{ name: string; path: string }> = []
let projectsError: string | null = null
function inApp() {
  remote = false
  projects = [{ name: "pocket-assistant", path: "C:\\Code\\Pocket-Assistant" }]
  projectsError = null
  hotkey = "Ctrl+Alt+Space"
  startupError = null
  setResult = null
  invoke = vi.fn(async (cmd: string, args?: Record<string, unknown>) => {
    if (cmd === "get_hotkey") return hotkey
    if (cmd === "hotkey_error") return startupError
    if (cmd === "set_hotkey") {
      if (setResult) throw setResult
      hotkey = args?.combo as string
      return undefined
    }
    if (cmd === "refresh_apps") return 42
    if (cmd === "get_remote") return remote
    if (cmd === "get_projects") return projects
    if (cmd === "set_projects") {
      if (projectsError) throw projectsError
      projects = args?.projects as typeof projects
      return undefined
    }
    if (cmd === "set_remote") {
      remote = args?.on as boolean
      return undefined
    }
    throw new Error(`unexpected ${cmd}`)
  })
  inTheApp(invoke)
}
const desktop = async () => (await screen.findByText("Hotkey")).closest("[data-desktop-row]") as HTMLElement
const recorderName = /Press the new combo/

const projectsRow = async () => (await screen.findByText("Claude Code projects")).closest("[data-desktop-row]") as HTMLElement

test("Claude Code projects are listed, added by folder and removed", async () => {
  inApp()
  const user = userEvent.setup()
  render(settings())
  const row = await projectsRow()
  expect(await within(row).findByText("pocket-assistant")).toBeInTheDocument()
  await user.type(within(row).getByRole("textbox", { name: "Project folder" }), "C:\\Code\\thesis")
  await user.click(within(row).getByRole("button", { name: "Add" }))
  await waitFor(() => expect(invoke).toHaveBeenCalledWith("set_projects", { projects: [
    { name: "pocket-assistant", path: "C:\\Code\\Pocket-Assistant" }, { name: "thesis", path: "C:\\Code\\thesis" }] }))
  expect(await within(row).findByText("thesis")).toBeInTheDocument()
  await user.click(within(row).getByRole("button", { name: "Remove pocket-assistant" }))
  await waitFor(() => expect(projects).toEqual([{ name: "thesis", path: "C:\\Code\\thesis" }]))
})

test("a refused project shows why", async () => {
  inApp()
  projectsError = "`C:\\nope` is not a folder on this computer"
  const user = userEvent.setup()
  render(settings())
  const row = await projectsRow()
  await user.type(within(row).getByRole("textbox", { name: "Project folder" }), "C:\\nope")
  await user.click(within(row).getByRole("button", { name: "Add" }))
  expect(await screen.findByText("`C:\\nope` is not a folder on this computer")).toBeInTheDocument()
})

test("the remote mode switch shows its state and turns it on", async () => {
  inApp()
  render(settings())
  const row = (await screen.findByText("Remote mode (Telegram)")).closest("[data-desktop-row]") as HTMLElement
  const toggle = await within(row).findByRole("button", { name: "Off" })
  expect(toggle).toHaveAttribute("aria-pressed", "false")
  fireEvent.click(toggle)
  await waitFor(() => expect(invoke).toHaveBeenCalledWith("set_remote", { on: true }))
  expect(await within(row).findByRole("button", { name: "On" })).toHaveAttribute("aria-pressed", "true")
})

test("the hotkey row shows the current combo", async () => {
  inApp()
  render(settings())
  expect(await within(await desktop()).findByText("Ctrl+Alt+Space")).toBeInTheDocument()
})

test("recording a new combo calls set_hotkey and shows it", async () => {
  inApp()
  const user = userEvent.setup()
  render(settings())
  const row = await desktop()
  await user.click(await within(row).findByRole("button", { name: "Change" }))
  const recorder = within(row).getByRole("button", { name: recorderName })
  expect(recorder).toHaveAttribute("aria-pressed", "true")
  fireEvent.keyDown(recorder, { key: "Control", code: "ControlLeft", ctrlKey: true }) // a lone modifier records nothing
  expect(invoke).not.toHaveBeenCalledWith("set_hotkey", expect.anything())
  fireEvent.keyDown(recorder, { key: "k", code: "KeyK", ctrlKey: true, shiftKey: true })
  await waitFor(() => expect(invoke).toHaveBeenCalledWith("set_hotkey", { combo: "Ctrl+Shift+K" }))
  expect(await within(row).findByText("Ctrl+Shift+K")).toBeInTheDocument()
  expect(within(row).queryByRole("button", { name: recorderName })).toBeNull()
})

test("a refused combo shows the error text and keeps the old one", async () => {
  inApp()
  setResult = "A hotkey needs Ctrl, Alt, Shift or Win plus a key"
  const user = userEvent.setup()
  render(settings())
  const row = await desktop()
  await user.click(await within(row).findByRole("button", { name: "Change" }))
  fireEvent.keyDown(within(row).getByRole("button", { name: recorderName }), { key: "k", code: "KeyK" })
  expect(await screen.findByText(setResult)).toBeInTheDocument()
  expect(within(row).getByText("Ctrl+Alt+Space")).toBeInTheDocument()
})

test("Escape while recording cancels without changing anything", async () => {
  inApp()
  const user = userEvent.setup()
  render(settings())
  const row = await desktop()
  await user.click(await within(row).findByRole("button", { name: "Change" }))
  fireEvent.keyDown(within(row).getByRole("button", { name: recorderName }), { key: "Escape", code: "Escape" })
  expect(within(row).queryByRole("button", { name: recorderName })).toBeNull()
  expect(invoke).not.toHaveBeenCalledWith("set_hotkey", expect.anything())
})

test("a hotkey that failed to register at startup is shown as an alert", async () => {
  inApp()
  startupError = "Ctrl+Alt+Space is taken by another program"
  render(settings())
  const alert = (await screen.findByText(startupError)).closest("[data-severity]")
  expect(alert).toHaveClass("text-alert")
})

test("Refresh app list shows how many apps it found", async () => {
  inApp()
  const user = userEvent.setup()
  render(settings())
  await user.click(await screen.findByRole("button", { name: "Refresh app list" }))
  expect(await screen.findByText("42 apps found")).toBeInTheDocument()
  expect(invoke).toHaveBeenCalledWith("refresh_apps", undefined)
})

test("outside the desktop app the hotkey and app list say where to set them", async () => {
  render(settings())
  expect(await screen.findByText("Set in the desktop app, on each computer.")).toBeInTheDocument()
  expect(screen.queryByRole("button", { name: "Change" })).toBeNull()
  expect(screen.queryByRole("button", { name: "Refresh app list" })).toBeNull()
})

// --- command history ---
const ROWS = [
  { id: 2, created_at: "2026-11-30 17:30:00", device_id: 1, text: "play Để Ai Cần", tool: "play_youtube", args: { query: "Để Ai Cần" }, tier: "harmless", status: "ok", detail: "" },
  { id: 1, created_at: "2026-11-29 02:05:00", device_id: 1, text: "close notepad", tool: "close_app", args: { name: "notepad" }, tier: "change", status: "cancelled", detail: null },
  { id: 0, created_at: "2026-11-28 09:00:00", device_id: 1, text: "what is the weather", tool: null, args: null, tier: null, status: "none", detail: null, source: "telegram" },
]

test("history lists text, tool, outcome and time, newest first", async () => {
  render(settings(), { "/api/commands": ROWS })
  const list = (await screen.findByText("Command history")).closest("section") as HTMLElement
  const rows = await within(list).findAllByRole("listitem")
  expect(rows).toHaveLength(3)
  expect(within(rows[0]).getByText("play Để Ai Cần")).toBeInTheDocument()
  expect(within(rows[0]).getByText("play_youtube")).toBeInTheDocument()
  expect(within(rows[0]).getByText("ok")).toBeInTheDocument()
  expect(within(rows[0]).getByText(/Tue 1 Dec · 00:30/)).toBeInTheDocument() // 17:30 UTC is 00:30 next day in HCMC
  expect(within(rows[1]).getByText("close notepad")).toBeInTheDocument()
  expect(within(rows[1]).getByText("cancelled")).toBeInTheDocument()
  expect(within(rows[2]).getByText("no tool")).toBeInTheDocument()
  expect(within(rows[2]).getByText("from Telegram")).toBeInTheDocument()
  expect(within(rows[0]).queryByText("from Telegram")).toBeNull()
})

test("history asks for the latest 5 rows only and has an empty state", async () => {
  const { calls } = render(settings(), { "/api/commands": [] })
  expect(await screen.findByText("No commands yet.")).toBeInTheDocument()
  expect(calls.some((c) => new URL(c.url).searchParams.get("limit") === "5")).toBe(true)
})
