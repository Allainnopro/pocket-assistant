import { screen, waitFor, within } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { afterEach, beforeEach, expect, test, vi, type Mock } from "vitest"
import { engine, renderApp } from "@/test/renderApp"
import { inTheApp } from "@/test/tauri"

type View = { root: string | null; suggestion: string | null; projects: Array<{ name: string; path: string }>; problem: string | null }
let view: View
let invoke: Mock
let failNext: string | null

const quiet = engine({
  "/api/opportunities": { tab_total: 0, total: 0, items: [] },
  "/api/emails": { items: [], truncated: false },
})

beforeEach(() => {
  failNext = null
  view = { root: "C:\\Projects", suggestion: null, problem: null, projects: [
    { name: "pocket-assistant", path: "C:\\Projects\\pocket-assistant" }, { name: "thesis", path: "C:\\Projects\\thesis" }] }
  invoke = vi.fn(async (cmd: string, args?: Record<string, unknown>) => {
    if (failNext) { const reason = failNext; failNext = null; throw reason }
    if (cmd === "get_projects") return view
    if (cmd === "set_projects_root") { view = { ...view, root: args?.root as string, suggestion: null }; return undefined }
    if (cmd === "create_project") {
      const p = { name: args?.name as string, path: `C:\\Projects\\${String(args?.name)}` }
      view = { ...view, projects: [p, ...view.projects] }
      return p
    }
    if (cmd === "delete_project") { view = { ...view, projects: view.projects.filter((p) => p.name !== args?.name) }; return undefined }
    throw new Error(`unexpected ${cmd}`)
  })
  inTheApp(invoke)
})

afterEach(() => {
  delete (window as { __TAURI__?: unknown }).__TAURI__
})

test("the projects folder's subfolders are listed", async () => {
  renderApp("/projects", quiet)
  expect(await screen.findByText("pocket-assistant")).toBeInTheDocument()
  expect(screen.getByText("thesis")).toBeInTheDocument()
  expect(screen.getByDisplayValue("C:\\Projects")).toBeInTheDocument()
})

test("a projects folder is set, with an old list's folder suggested", async () => {
  view = { root: null, suggestion: "C:\\Users\\me", projects: [], problem: null }
  const user = userEvent.setup()
  renderApp("/projects", quiet)
  const field = await screen.findByDisplayValue("C:\\Users\\me") // filled in once the data arrives
  expect(field).toHaveAccessibleName("Projects folder")
  await user.clear(field)
  await user.type(field, "C:\\Projects")
  await user.click(screen.getByRole("button", { name: "Use this folder" }))
  await waitFor(() => expect(invoke).toHaveBeenCalledWith("set_projects_root", { root: "C:\\Projects" }))
})

test("a missing projects folder says so", async () => {
  view = { root: "C:\\Gone", suggestion: null, projects: [], problem: "The projects folder `C:\\Gone` doesn't exist" }
  renderApp("/projects", quiet)
  expect(await screen.findByText("The projects folder `C:\\Gone` doesn't exist")).toBeInTheDocument()
})

test("a new project is created; a refusal shows why", async () => {
  const user = userEvent.setup()
  renderApp("/projects", quiet)
  await user.type(await screen.findByRole("textbox", { name: "New project name" }), "game-jam")
  await user.click(screen.getByRole("button", { name: "Create" }))
  await waitFor(() => expect(invoke).toHaveBeenCalledWith("create_project", { name: "game-jam" }))
  expect(await screen.findByText("game-jam")).toBeInTheDocument()
  failNext = "`thesis` already exists"
  await user.type(screen.getByRole("textbox", { name: "New project name" }), "thesis")
  await user.click(screen.getByRole("button", { name: "Create" }))
  expect(await screen.findByText("`thesis` already exists")).toBeInTheDocument()
})

test("deleting needs the exact name typed, then goes to the Recycle Bin", async () => {
  const user = userEvent.setup()
  renderApp("/projects", quiet)
  await user.click(await screen.findByRole("button", { name: "Delete thesis" }))
  const dialog = await screen.findByRole("dialog")
  const confirm = within(dialog).getByRole("button", { name: "Move to Recycle Bin" })
  expect(confirm).toBeDisabled()
  await user.type(within(dialog).getByRole("textbox"), "thesi")
  expect(confirm).toBeDisabled()
  expect(invoke).not.toHaveBeenCalledWith("delete_project", expect.anything())
  await user.type(within(dialog).getByRole("textbox"), "s")
  await user.click(confirm)
  await waitFor(() => expect(invoke).toHaveBeenCalledWith("delete_project", { name: "thesis" }))
  await waitFor(() => expect(screen.queryByText("thesis")).toBeNull())
})
