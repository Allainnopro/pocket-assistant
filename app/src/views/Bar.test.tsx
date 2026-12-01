import { act, render, screen, waitFor } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { beforeEach, expect, test, vi, type Mock } from "vitest"
import { AuthProvider } from "@/api/auth"
import { fakeFetch } from "@/test/fakeFetch"
import { inTheApp } from "@/test/tauri"
import { Bar } from "./Bar"

type Reply = Record<string, unknown> | Error
let proposal: Reply
let tools: Record<string, (args: Record<string, unknown>) => unknown>
let invoke: Mock<(cmd: string, args?: Record<string, unknown>) => Promise<unknown>>

const posts = (calls: Request[], suffix: string) => calls.filter((c) => c.method === "POST" && new URL(c.url).pathname.endsWith(suffix))

const hidden = () => invoke.mock.calls.some((c) => c[0] === "hide_bar")

async function setup() {
  const { fetch, calls } = fakeFetch(async (request) => {
    const path = new URL(request.url).pathname
    if (path === "/api/settings") return Response.json({})
    if (path === "/api/commands") {
      if (proposal instanceof Error) throw proposal
      return Response.json(proposal)
    }
    return Response.json({ ok: true })
  })
  invoke = vi.fn(async (cmd: string, args?: Record<string, unknown>) => {
    if (cmd === "load_connection") return { baseUrl: "http://engine.test", key: "dk" }
    if (cmd === "hide_bar" || cmd === "open_found") return undefined
    const tool = tools[`${cmd}:${args?.tool}`]
    if (!tool) throw new Error(`unexpected ${cmd}`)
    return tool(args?.args as Record<string, unknown>)
  })
  inTheApp(invoke)
  render(<AuthProvider fetch={fetch}><Bar /></AuthProvider>)
  await waitFor(() => expect(calls.some((c) => new URL(c.url).pathname === "/api/settings")).toBe(true))
  await act(async () => {})
  return { calls, user: userEvent.setup() }
}

beforeEach(() => {
  proposal = { offline: "error", say: "x" }
  tools = {}
})

test("Enter pressed twice sends one request and runs the tool once", async () => {
  proposal = { id: 1, tool: "open_app", args: { name: "spotify" }, tier: "harmless", say: "Open Spotify" }
  const run = vi.fn(() => "Opened Spotify")
  tools["run_tool:open_app"] = run
  const { calls, user } = await setup()
  await user.type(screen.getByRole("textbox"), "open spotify")
  await user.keyboard("{Enter}{Enter}")
  await waitFor(() => expect(hidden()).toBe(true))
  expect(posts(calls, "/api/commands")).toHaveLength(1)
  expect(run).toHaveBeenCalledTimes(1)
})

test("a harmless proposal runs, posts ok, shows the result and hides the bar", async () => {
  proposal = { id: 7, tool: "open_app", args: { name: "spotify" }, tier: "harmless", say: "Open Spotify" }
  tools["run_tool:open_app"] = () => "Opened Spotify"
  const { calls, user } = await setup()
  await user.type(screen.getByRole("textbox"), "open spotify{Enter}")
  await waitFor(() => expect(hidden()).toBe(true))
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
  expect(await screen.findByText("Close Spotify?")).toBeInTheDocument()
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
  await screen.findByText("Close Spotify?")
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
  tools["run_tool:play_youtube"] = run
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
