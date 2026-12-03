import { act, render, screen, waitFor } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { beforeEach, expect, test, vi, type Mock } from "vitest"
import { AuthProvider } from "@/api/auth"
import { fakeFetch } from "@/test/fakeFetch"
import { inTheApp } from "@/test/tauri"
import { Bar, confirmHeadline, HIDE_MS } from "./Bar"

type Reply = Record<string, unknown> | Error | Response
let proposal: Reply
let spotifyReply: Response
let remoteOn: boolean
let stream: string // what /api/events sends, as SSE text
let streamGate: Promise<void> | null // holds /api/events until released
let claimStatus: number
let idle: number
let hold: Promise<void> | null // makes the engine answer late
let tools: Record<string, (args: Record<string, unknown>) => unknown>
let invoke: Mock<(cmd: string, args?: Record<string, unknown>) => Promise<unknown>>

const posts = (calls: Request[], suffix: string) => calls.filter((c) => c.method === "POST" && new URL(c.url).pathname.endsWith(suffix))

const hidden = () => invoke.mock.calls.some((c) => c[0] === "hide_bar")

let emitTauri: (name: string) => void = () => {}

async function setup(override?: (cmd: string) => Promise<unknown>) {
  const { fetch, calls } = fakeFetch(async (request) => {
    const path = new URL(request.url).pathname
    if (path === "/api/settings") return Response.json({})
    if (path === "/api/commands") {
      await hold
      if (proposal instanceof Error) throw proposal
      if (proposal instanceof Response) return proposal
      return Response.json(proposal)
    }
    if (path === "/api/spotify/play") return spotifyReply.clone()
    if (path === "/api/remote" || path === "/api/presence") return Response.json({ device_id: 7 })
    if (path === "/api/events") {
      await streamGate
      return new Response(stream, { headers: { "Content-Type": "text/event-stream" } })
    }
    if (path.endsWith("/claim")) return Response.json({ ok: claimStatus === 200 }, { status: claimStatus })
    return Response.json({ ok: true })
  })
  invoke = vi.fn(async (cmd: string, args?: Record<string, unknown>) => {
    if (override && (cmd === "get_remote")) return override(cmd)
    if (cmd === "load_connection") return { baseUrl: "http://engine.test", key: "dk" }
    if (cmd === "hide_bar" || cmd === "open_found") return undefined
    if (cmd === "machine_name") return "LAPTOP-X"
    if (cmd === "get_remote") return remoteOn
    if (cmd === "reveal_bar" || cmd === "show_bar_quietly" || cmd === "open_dashboard") return undefined
    if (cmd === "idle_seconds") return idle
    if (cmd === "get_projects") return { root: "C:\\Projects", projects: [{ name: "pocket-assistant", path: "C:\\Projects\\pocket-assistant" }] }
    const tool = tools[`${cmd}:${args?.tool}`]
    if (!tool) throw new Error(`unexpected ${cmd}`)
    return tool(args?.args as Record<string, unknown>)
  })
  emitTauri = inTheApp(invoke).emit
  render(<AuthProvider fetch={fetch}><Bar /></AuthProvider>)
  await waitFor(() => expect(calls.some((c) => new URL(c.url).pathname === "/api/settings")).toBe(true))
  await act(async () => {})
  return { calls, user: userEvent.setup() }
}

beforeEach(() => {
  proposal = { offline: "error", say: "x" }
  hold = null
  tools = {}
  spotifyReply = Response.json({ played_on: "LAPTOP-X" })
  remoteOn = false
  stream = ""
  streamGate = null
  claimStatus = 200
  idle = 12
})

const alertEvent = (deviceId: number, open: string | null = "today") =>
  `event: pc_alert
data: ${JSON.stringify({ device_id: deviceId, text: "Morning briefing: 2 deadlines soon", open })}

`

test("each command carries this machine's Claude Code project names, never the folders", async () => {
  proposal = { id: 1, tool: null, say: "ok" }
  const { calls, user } = await setup()
  await user.type(screen.getByRole("textbox"), "claude: dark mode{Enter}")
  await waitFor(() => expect(posts(calls, "/api/commands")).toHaveLength(1))
  expect(await posts(calls, "/api/commands")[0].clone().json()).toEqual({ text: "claude: dark mode", projects: ["pocket-assistant"] })
})

test("a Claude Code proposal shows the folder and the whole prompt, and starts on Enter", async () => {
  proposal = { id: 41, tool: "claude_code", args: { project: "pocket-assistant", prompt: "Add a dark mode toggle." }, tier: "change", say: "Starting." }
  tools["preview_tool:claude_code"] = () => "Folder: C:\\Code\\Pocket-Assistant\nPrompt:\nAdd a dark mode toggle.\nKeep the tests green."
  const run = vi.fn(() => "Started Claude Code in pocket-assistant")
  tools["run_tool:claude_code"] = run
  const { user } = await setup()
  await user.type(screen.getByRole("textbox"), "claude: dark mode{Enter}")
  expect(await screen.findByText("Start Claude Code?")).toBeInTheDocument()
  expect(screen.getByText(/Keep the tests green\./)).toBeInTheDocument()
  await user.keyboard("{Enter}")
  await waitFor(() => expect(run).toHaveBeenCalledWith({ project: "pocket-assistant", prompt: "Add a dark mode toggle." }))
  expect(await screen.findByText("Started Claude Code in pocket-assistant")).toBeInTheDocument()
})

test("the bar reports the idle time itself, so the engine knows when input last happened", async () => {
  idle = 12
  const { calls } = await setup()
  await waitFor(() => expect(posts(calls, "/api/presence")).toHaveLength(1))
  expect(await posts(calls, "/api/presence")[0].clone().json()).toEqual({ idle_seconds: 12 })
})

test("an alert for this machine shows quietly, never taking focus, and Open opens the dashboard", async () => {
  stream = alertEvent(7)
  const { user } = await setup()
  expect(await screen.findByText("Morning briefing: 2 deadlines soon")).toBeInTheDocument()
  expect(invoke.mock.calls.some((c) => c[0] === "show_bar_quietly")).toBe(true)
  expect(invoke.mock.calls.some((c) => c[0] === "reveal_bar")).toBe(false)
  await user.click(screen.getByRole("button", { name: "Open" }))
  expect(invoke).toHaveBeenCalledWith("open_dashboard", undefined)
})

test("an alert for another machine is ignored", async () => {
  stream = alertEvent(99)
  const { calls } = await setup()
  await waitFor(() => expect(calls.some((c) => new URL(c.url).pathname === "/api/events")).toBe(true))
  await act(async () => { await new Promise((r) => setTimeout(r, 50)) })
  expect(screen.queryByText("Morning briefing: 2 deadlines soon")).toBeNull()
})

const remoteEvent = (deviceId: number) =>
  `event: remote_command
data: ${JSON.stringify({ id: 31, device_id: deviceId, tool: "open_app", args: { name: "notepad" }, say: "Opening Notepad." })}

`

test("with remote mode on, a Telegram command for this machine runs and reports back", async () => {
  remoteOn = true
  stream = remoteEvent(7)
  const run = vi.fn(() => "Opened Notepad")
  tools["run_tool:open_app"] = run
  const { calls } = await setup()
  await waitFor(() => expect(run).toHaveBeenCalledWith({ name: "notepad" }))
  expect(await screen.findByText("From Telegram")).toBeInTheDocument()
  expect(invoke.mock.calls.some((c) => c[0] === "reveal_bar")).toBe(true)
  expect(await posts(calls, "/api/remote")[0].clone().json()).toEqual({ on: true })
  await waitFor(() => expect(posts(calls, "/api/commands/31/outcome")).toHaveLength(1))
})

test("a remote command is claimed first; a refused claim runs nothing", async () => {  // final review 1
  remoteOn = true
  stream = remoteEvent(7)
  claimStatus = 409
  const run = vi.fn(() => "Opened Notepad")
  tools["run_tool:open_app"] = run
  const { calls } = await setup()
  await waitFor(() => expect(posts(calls, "/api/commands/31/claim")).toHaveLength(1))
  await act(async () => { await new Promise((r) => setTimeout(r, 50)) })
  expect(run).not.toHaveBeenCalled()
  expect(posts(calls, "/api/commands/31/outcome")).toHaveLength(0)
})

test("a remote command never replaces a confirm the owner is looking at", async () => {  // final review 2
  remoteOn = true
  stream = remoteEvent(7)
  let release = () => {}
  streamGate = new Promise((resolve) => (release = resolve))
  proposal = { id: 3, tool: "close_app", args: { name: "spotify" }, tier: "change", say: "Close Spotify?" }
  tools["preview_tool:close_app"] = () => "Spotify"
  const run = vi.fn(() => "Opened Notepad")
  tools["run_tool:open_app"] = run
  const { calls, user } = await setup()
  await user.type(screen.getByRole("textbox"), "close spotify{Enter}")
  await screen.findByText("Close these windows?")
  release()
  await waitFor(() => expect(posts(calls, "/api/commands/31/outcome")).toHaveLength(1))
  expect(await posts(calls, "/api/commands/31/outcome")[0].clone().json()).toMatchObject({ status: "refused" })
  expect(run).not.toHaveBeenCalled()
  expect(screen.getByText("Close these windows?")).toBeInTheDocument()
})

test("switching remote mode off before the first switch settles leaves no listener", async () => {  // final review 3
  remoteOn = true
  stream = remoteEvent(7)
  let releaseGet = () => {}
  const held = new Promise<void>((resolve) => (releaseGet = resolve))
  const { calls } = await setup(async (cmd) => {
    if (cmd === "get_remote") { const value = remoteOn; await held; return value }
    return undefined
  })
  remoteOn = false
  emitTauri("remote-changed")
  releaseGet()
  await waitFor(() => expect(posts(calls, "/api/remote").length).toBeGreaterThanOrEqual(1))
  await act(async () => { await new Promise((r) => setTimeout(r, 50)) })
  expect(posts(calls, "/api/commands/31/claim")).toHaveLength(0)  // no remote listener survived
})

test("a Telegram command for another machine is ignored", async () => {
  remoteOn = true
  stream = remoteEvent(99)
  const run = vi.fn(() => "Opened Notepad")
  tools["run_tool:open_app"] = run
  const { calls } = await setup()
  await waitFor(() => expect(calls.some((c) => new URL(c.url).pathname === "/api/events")).toBe(true))
  await act(async () => { await new Promise((r) => setTimeout(r, 50)) })
  expect(run).not.toHaveBeenCalled()
})

test("with remote mode off the bar says so and ignores remote commands", async () => {
  stream = remoteEvent(7)
  const run = vi.fn(() => "Opened Notepad")
  tools["run_tool:open_app"] = run
  const { calls } = await setup()
  await waitFor(() => expect(posts(calls, "/api/remote")).toHaveLength(1))
  expect(await posts(calls, "/api/remote")[0].clone().json()).toEqual({ on: false })
  await act(async () => { await new Promise((r) => setTimeout(r, 50)) })
  expect(run).not.toHaveBeenCalled()
})

const TRACK = "spotify:track:" + "A".repeat(22)
const spotifyProposal = (args: Record<string, unknown>) =>
  ({ id: 21, tool: "play", args: { query: "Skyfall", platform: "spotify", ...args }, tier: "harmless", say: "Playing." })

test("a Spotify track found by the engine is started on this computer", async () => {
  proposal = spotifyProposal({ uri: TRACK, name: "Skyfall by Adele" })
  tools["run_tool:play"] = () => "Opened Spotify"
  const { calls, user } = await setup()
  await user.type(screen.getByRole("textbox"), "play Skyfall on Spotify{Enter}")
  expect(await screen.findByText("Playing Skyfall by Adele on Spotify")).toBeInTheDocument()
  const play = posts(calls, "/api/spotify/play")
  expect(play).toHaveLength(1)
  expect(await play[0].clone().json()).toEqual({ uri: TRACK, device: "LAPTOP-X" })
})

test("when the engine can't start it, the bar says why", async () => {
  proposal = spotifyProposal({ uri: TRACK, name: "Skyfall by Adele" })
  spotifyReply = Response.json({ detail: "Spotify didn't show up on this computer in time. Try again." }, { status: 404 })
  tools["run_tool:play"] = () => "Opened Spotify"
  const { user } = await setup()
  await user.type(screen.getByRole("textbox"), "play Skyfall on Spotify{Enter}")
  expect(await screen.findByText("Spotify didn't show up on this computer in time. Try again.")).toBeInTheDocument()
})

test("without a found track nothing is posted to Spotify", async () => {
  proposal = spotifyProposal({})
  tools["run_tool:play"] = () => "Opened Spotify"
  const { calls, user } = await setup()
  await user.type(screen.getByRole("textbox"), "play Skyfall on Spotify{Enter}")
  expect(await screen.findByText("Opened Spotify")).toBeInTheDocument()
  expect(posts(calls, "/api/spotify/play")).toHaveLength(0)
})

test("Enter pressed again while the request is pending sends nothing more", async () => {
  proposal = { id: 1, tool: "open_app", args: { name: "spotify" }, tier: "harmless", say: "Open Spotify" }
  const run = vi.fn(() => "Opened Spotify")
  tools["run_tool:open_app"] = run
  let release = () => {}
  hold = new Promise((resolve) => (release = resolve))
  const { calls, user } = await setup()
  await user.type(screen.getByRole("textbox"), "open spotify{Enter}")
  await user.type(screen.getByRole("textbox"), "open notepad{Enter}")
  expect(posts(calls, "/api/commands")).toHaveLength(1)
  release()
  await waitFor(() => expect(run).toHaveBeenCalledTimes(1))
  expect(posts(calls, "/api/commands")).toHaveLength(1)
})

test("Enter twice on a confirm row runs the tool once", async () => {
  proposal = { id: 3, tool: "close_app", args: { name: "spotify" }, tier: "change", say: "Close Spotify?" }
  tools["preview_tool:close_app"] = () => "Spotify"
  let release = () => {}
  const run = vi.fn(() => new Promise((resolve) => (release = () => resolve("Closed"))))
  tools["run_tool:close_app"] = run
  const { calls, user } = await setup()
  await user.type(screen.getByRole("textbox"), "close spotify{Enter}")
  await screen.findByText("Close these windows?")
  await user.keyboard("{Enter}{Enter}")
  expect(run).toHaveBeenCalledTimes(1)
  release()
  await waitFor(() => expect(posts(calls, "/outcome")).toHaveLength(1))
  expect(run).toHaveBeenCalledTimes(1)
})

test("Esc while the engine is thinking: the late harmless answer runs nothing and is cancelled", async () => {
  proposal = { id: 11, tool: "open_app", args: { name: "spotify" }, tier: "harmless", say: "Open Spotify" }
  const run = vi.fn()
  tools["run_tool:open_app"] = run
  let release = () => {}
  hold = new Promise((resolve) => (release = resolve))
  const { calls, user } = await setup()
  await user.type(screen.getByRole("textbox"), "open spotify{Enter}")
  await user.keyboard("{Escape}")
  release()
  await waitFor(() => expect(posts(calls, "/outcome")).toHaveLength(1))
  expect(await posts(calls, "/outcome")[0].json()).toMatchObject({ status: "cancelled" })
  expect(new URL(posts(calls, "/outcome")[0].url).pathname).toBe("/api/commands/11/outcome")
  expect(run).not.toHaveBeenCalled()
})

test("Esc while the engine is thinking: a late change proposal is cancelled, no preview", async () => {
  proposal = { id: 12, tool: "close_app", args: { name: "spotify" }, tier: "change", say: "Close Spotify?" }
  const preview = vi.fn()
  tools["preview_tool:close_app"] = preview
  let release = () => {}
  hold = new Promise((resolve) => (release = resolve))
  const { calls, user } = await setup()
  await user.type(screen.getByRole("textbox"), "close spotify{Enter}")
  await user.keyboard("{Escape}")
  release()
  await waitFor(() => expect(posts(calls, "/outcome")).toHaveLength(1))
  expect(await posts(calls, "/outcome")[0].json()).toMatchObject({ status: "cancelled" })
  expect(preview).not.toHaveBeenCalled()
  expect(screen.queryByText("Close Spotify?")).not.toBeInTheDocument()
})

test("the result stays visible for a moment, then the bar hides", async () => {
  proposal = { id: 7, tool: "open_app", args: { name: "spotify" }, tier: "harmless", say: "Open Spotify" }
  tools["run_tool:open_app"] = () => "Opened Spotify"
  const { user } = await setup()
  await user.type(screen.getByRole("textbox"), "open spotify{Enter}")
  expect(await screen.findByText("Opened Spotify")).toBeInTheDocument()
  expect(hidden()).toBe(false)
  await waitFor(() => expect(hidden()).toBe(true), { timeout: HIDE_MS + 1000 })
})

test("typing while the result is showing keeps the bar open", async () => {
  proposal = { id: 7, tool: "open_app", args: { name: "spotify" }, tier: "harmless", say: "Open Spotify" }
  tools["run_tool:open_app"] = () => "Opened Spotify"
  const { user } = await setup()
  await user.type(screen.getByRole("textbox"), "open spotify{Enter}")
  await screen.findByText("Opened Spotify")
  await user.type(screen.getByRole("textbox"), "a")
  await new Promise((resolve) => setTimeout(resolve, HIDE_MS + 300))
  expect(hidden()).toBe(false)
}, 8000)

test("a harmless proposal runs, posts ok, shows the result and hides the bar", async () => {
  proposal = { id: 7, tool: "open_app", args: { name: "spotify" }, tier: "harmless", say: "Open Spotify" }
  tools["run_tool:open_app"] = () => "Opened Spotify"
  const { calls, user } = await setup()
  await user.type(screen.getByRole("textbox"), "open spotify{Enter}")
  await waitFor(() => expect(posts(calls, "/outcome")).toHaveLength(1))
  expect(invoke).toHaveBeenCalledWith("run_tool", { tool: "open_app", args: { name: "spotify" } })
  const outcome = posts(calls, "/outcome")
  expect(outcome).toHaveLength(1)
  expect(new URL(outcome[0].url).pathname).toBe("/api/commands/7/outcome")
  expect(await outcome[0].json()).toEqual({ status: "ok", detail: "Opened Spotify" })
  expect(screen.getByText("Opened Spotify")).toBeInTheDocument()
})

test("a tool that fails reports failed and keeps the bar open", async () => {
  proposal = { id: 8, tool: "open_app", args: { name: "x" }, tier: "harmless", say: "Open x" }
  tools["run_tool:open_app"] = () => {
    throw "No app called x"
  }
  const { calls, user } = await setup()
  await user.type(screen.getByRole("textbox"), "open x{Enter}")
  expect(await screen.findByText("No app called x")).toBeInTheDocument()
  await waitFor(() => expect(posts(calls, "/outcome")).toHaveLength(1))
  expect(await posts(calls, "/outcome")[0].json()).toEqual({ status: "failed", detail: "No app called x" })
  expect(hidden()).toBe(false)
})

test("a change proposal asks first: preview, then Enter runs", async () => {
  proposal = { id: 3, tool: "close_app", args: { name: "spotify" }, tier: "change", say: "Close Spotify?" }
  tools["preview_tool:close_app"] = () => "Spotify Premium"
  const run = vi.fn(() => "Closed Spotify")
  tools["run_tool:close_app"] = run
  const { calls, user } = await setup()
  await user.type(screen.getByRole("textbox"), "close spotify{Enter}")
  expect(await screen.findByText("Close these windows?")).toBeInTheDocument()
  expect(screen.getByText("Spotify Premium")).toBeInTheDocument()
  expect(run).not.toHaveBeenCalled()
  expect(screen.getByRole("button", { name: /confirm/i })).toHaveAttribute("data-selected", "true")
  await user.keyboard("{Enter}")
  await waitFor(() => expect(run).toHaveBeenCalledTimes(1))
  await waitFor(() => expect(posts(calls, "/outcome")).toHaveLength(1))
  expect(await posts(calls, "/outcome")[0].json()).toMatchObject({ status: "ok" })
})

test("Esc on a confirm posts cancelled and never runs the tool", async () => {
  proposal = { id: 4, tool: "close_app", args: { name: "spotify" }, tier: "change", say: "Close Spotify?" }
  tools["preview_tool:close_app"] = () => "Spotify"
  const run = vi.fn()
  tools["run_tool:close_app"] = run
  const { calls, user } = await setup()
  await user.type(screen.getByRole("textbox"), "close spotify{Enter}")
  await screen.findByText("Close these windows?")
  await user.keyboard("{Escape}")
  await waitFor(() => expect(posts(calls, "/outcome")).toHaveLength(1))
  expect(await posts(calls, "/outcome")[0].json()).toMatchObject({ status: "cancelled" })
  expect(run).not.toHaveBeenCalled()
  expect(hidden()).toBe(true)
})

test("a preview that refuses shows the reason, posts refused, runs nothing", async () => {
  proposal = { id: 5, tool: "close_app", args: { name: "zzz" }, tier: "change", say: "Close zzz?" }
  tools["preview_tool:close_app"] = () => {
    throw "No window matches zzz"
  }
  const run = vi.fn()
  tools["run_tool:close_app"] = run
  const { calls, user } = await setup()
  await user.type(screen.getByRole("textbox"), "close zzz{Enter}")
  expect(await screen.findByText("No window matches zzz")).toBeInTheDocument()
  await waitFor(() => expect(posts(calls, "/outcome")).toHaveLength(1))
  expect(await posts(calls, "/outcome")[0].json()).toMatchObject({ status: "refused" })
  expect(run).not.toHaveBeenCalled()
})

test("tool null shows the reply and runs nothing", async () => {
  proposal = { id: 2, tool: null, say: "I cannot do that." }
  const { user } = await setup()
  await user.type(screen.getByRole("textbox"), "fly me to the moon{Enter}")
  expect(await screen.findByText("I cannot do that.")).toBeInTheDocument()
  expect(invoke).not.toHaveBeenCalledWith("run_tool", expect.anything())
})

test("engine unreachable: patterns run once, with the AI offline note", async () => {
  proposal = new TypeError("Failed to fetch")
  const run = vi.fn(() => "Opened YouTube")
  tools["run_tool:play"] = run
  const { calls, user } = await setup()
  await user.type(screen.getByRole("textbox"), "play Để Ai Cần{Enter}")
  await waitFor(() => expect(run).toHaveBeenCalledTimes(1))
  expect(run).toHaveBeenCalledWith(expect.objectContaining({ url: "https://www.youtube.com/results?search_query=%C4%90%E1%BB%83%20Ai%20C%E1%BA%A7n" }))
  expect(screen.getByText(/AI offline/)).toBeInTheDocument()
  expect(posts(calls, "/api/commands")).toHaveLength(1)
  expect(posts(calls, "/outcome")).toHaveLength(0)
})

test("a capped engine falls back to patterns and says so", async () => {
  proposal = { offline: "capped", say: "AI paused (spending cap)." }
  tools["run_tool:media"] = () => "Volume up"
  const { user } = await setup()
  await user.type(screen.getByRole("textbox"), "volume up{Enter}")
  expect(await screen.findByText(/AI paused \(spending cap\)/)).toBeInTheDocument()
  expect(invoke).toHaveBeenCalledWith("run_tool", { tool: "media", args: { action: "volume_up" } })
})

test("offline with no pattern match runs nothing", async () => {
  proposal = new TypeError("Failed to fetch")
  const { user } = await setup()
  await user.type(screen.getByRole("textbox"), "close spotify{Enter}")
  expect(await screen.findByText(/simple commands/i)).toBeInTheDocument()
  expect(invoke).not.toHaveBeenCalledWith("run_tool", expect.anything())
  expect(invoke).not.toHaveBeenCalledWith("preview_tool", expect.anything())
})

test("find_file lists results; clicking one opens it by index", async () => {
  proposal = { id: 9, tool: "find_file", args: { query: "cv" }, tier: "harmless", say: "Find cv" }
  tools["run_tool:find_file"] = () => "cv.pdf\tC:\\Users\\a\\Documents\\cv.pdf\ncv old.docx\tC:\\Users\\a\\Desktop\\cv old.docx"
  const { user } = await setup()
  await user.type(screen.getByRole("textbox"), "find cv{Enter}")
  const second = await screen.findByRole("button", { name: /cv old\.docx/ })
  expect(screen.getByRole("button", { name: /cv\.pdf/ })).toHaveAttribute("data-selected", "true")
  expect(hidden()).toBe(false)
  await user.click(second)
  expect(invoke).toHaveBeenCalledWith("open_found", { index: 1 })
})

test("two fast clicks on a file open it once", async () => {
  proposal = { id: 9, tool: "find_file", args: { query: "cv" }, tier: "harmless", say: "Find cv" }
  tools["run_tool:find_file"] = () => "cv.pdf	C:\a\cv.pdf"
  const { user } = await setup()
  await user.type(screen.getByRole("textbox"), "find cv{Enter}")
  const row = await screen.findByRole("button", { name: /cv\.pdf/ })
  let release = () => {}
  invoke.mockImplementation(async (cmd) => {
    if (cmd === "open_found") await new Promise<void>((resolve) => (release = resolve))
  })
  await user.dblClick(row)
  release()
  expect(invoke.mock.calls.filter((c) => c[0] === "open_found")).toHaveLength(1)
})

test("typing over a confirm row withdraws it: Enter runs nothing old and posts cancelled", async () => {
  proposal = { id: 5, tool: "close_app", args: { name: "spotify" }, tier: "change", say: "Close Spotify?" }
  tools["preview_tool:close_app"] = () => "Spotify"
  const run = vi.fn()
  tools["run_tool:close_app"] = run
  const { calls, user } = await setup()
  await user.type(screen.getByRole("textbox"), "close spotify{Enter}")
  await screen.findByText("Close these windows?")
  proposal = { offline: "error", say: "x" }
  await user.type(screen.getByRole("textbox"), "hello{Enter}")
  await waitFor(() => expect(posts(calls, "/outcome")).toHaveLength(1))
  expect(await posts(calls, "/outcome")[0].json()).toMatchObject({ status: "cancelled" })
  expect(run).not.toHaveBeenCalled()
})

test("the confirm headline comes from the tool and args, not the model's words", () => {
  expect(confirmHeadline({ tool: "close_app", args: { name: "x" } })).toBe("Close these windows?")
  expect(confirmHeadline({ tool: "arrange_windows", args: { minimise_all: true } })).toBe("Minimise all windows?")
  expect(confirmHeadline({ tool: "claude_code", args: {} })).toBe("Start Claude Code?")
  expect(confirmHeadline({ tool: "arrange_windows", args: { left: "code", right: "chrome" } })).toBe("Put code left, chrome right?")
})

test("a 401 signs the bar out, and it signs in again", async () => {
  proposal = new Response("{}", { status: 401 })
  const { user } = await setup()
  const logins = () => invoke.mock.calls.filter((c) => c[0] === "load_connection").length
  expect(logins()).toBe(1)
  await user.type(screen.getByRole("textbox"), "open spotify{Enter}")
  await waitFor(() => expect(logins()).toBe(2))
})
