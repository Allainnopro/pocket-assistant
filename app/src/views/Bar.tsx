import { cn } from "cn"
import { useCallback, useEffect, useRef, useState, type KeyboardEvent } from "react"
import { useAuth } from "@/api/auth"
import { APP_RETRY_MS } from "@/api/online"
import { Button } from "@/components/ui/button"
import { matchPattern } from "@/lib/patterns"
import { invoke, type Connection } from "@/lib/tauri"

const REQUEST_MS = 20_000 // longer than the engine's worst case (10 s AI + 5 s YouTube)
const OFFLINE_NOTE = "AI offline: using simple commands"
const CAPPED_NOTE = "AI paused (spending cap)"

type Run = { id: number | null; tool: string; args: Record<string, unknown>; say: string }
type View =
  | { kind: "idle" }
  | { kind: "say"; text: string; note?: string; failed?: boolean }
  | { kind: "confirm"; run: Run & { id: number }; windows: string }
  | { kind: "files"; files: { name: string; path: string }[]; selected: number }

const reason = (error: unknown) => (error instanceof Error ? error.message : String(error))

/** `find_file` answers with one `name<TAB>path` line per hit. */
function parseFiles(text: string) {
  return text.split("\n").filter(Boolean).map((line) => {
    const [name, path = ""] = line.split("\t")
    return { name, path }
  })
}

/** The command bar (its own Tauri window, `#/bar`): type, Enter, and the engine picks one tool. The window sits
 * bottom-right: confirm row on top, then the suggestion or result, then the input. */
export function Bar() {
  const { client, password, signIn } = useAuth()
  const [text, setText] = useState("")
  const [view, setView] = useState<View>({ kind: "idle" })
  const busy = useRef(false) // a second Enter while a request or run is in flight does nothing
  const input = useRef<HTMLInputElement>(null)
  const signedIn = useRef(false)
  signedIn.current = password !== null
  const viewRef = useRef(view)
  viewRef.current = view

  // transparent window: the page itself must not paint the corners
  useEffect(() => {
    document.documentElement.style.background = "transparent"
    document.body.style.background = "transparent"
  }, [])

  // sign in with the connection the app remembers (the dashboard's own), retrying while the engine is away
  useEffect(() => {
    let cancelled = false
    let timer: ReturnType<typeof setTimeout> | undefined
    async function attempt() {
      try {
        const saved = await invoke<Connection | null>("load_connection")
        if (saved && (await signIn(saved.key, saved.baseUrl)) === "ok") return
      } catch {
        // offline patterns still work
      }
      if (!cancelled) timer = setTimeout(attempt, APP_RETRY_MS)
    }
    void attempt()
    return () => {
      cancelled = true
      clearTimeout(timer)
    }
  }, [signIn])

  const outcome = useCallback(
    async (id: number | null, status: "ok" | "refused" | "failed" | "cancelled", detail: string) => {
      if (id === null) return // offline patterns have no engine command
      try {
        await client.POST("/api/commands/{command_id}/outcome", { params: { path: { command_id: id } }, body: { status, detail: detail.slice(0, 500) } })
      } catch {
        // the history is a courtesy; the action already happened
      }
    },
    [client],
  )

  const hide = useCallback(() => void invoke("hide_bar").catch(() => {}), [])

  const reset = useCallback(() => {
    setText("")
    setView({ kind: "idle" })
    input.current?.focus()
  }, [])

  const cancelConfirm = useCallback(() => {
    const v = viewRef.current
    if (v.kind === "confirm") void outcome(v.run.id, "cancelled", "")
  }, [outcome])

  // each time the bar is shown start clean; when it loses focus an open confirm is withdrawn
  useEffect(() => {
    const onFocus = () => {
      if (!busy.current) reset()
    }
    const onBlur = () => {
      cancelConfirm()
      if (viewRef.current.kind === "confirm") setView({ kind: "idle" })
    }
    window.addEventListener("focus", onFocus)
    window.addEventListener("blur", onBlur)
    return () => {
      window.removeEventListener("focus", onFocus)
      window.removeEventListener("blur", onBlur)
    }
  }, [reset, cancelConfirm])

  async function run(r: Run, note?: string) {
    try {
      const done = await invoke<string>("run_tool", { tool: r.tool, args: r.args })
      void outcome(r.id, "ok", done)
      if (r.tool === "find_file") return setView({ kind: "files", files: parseFiles(done), selected: 0 })
      setView({ kind: "say", text: done, note })
      hide()
    } catch (error) {
      void outcome(r.id, "failed", reason(error))
      setView({ kind: "say", text: reason(error), note, failed: true })
    }
  }

  async function propose(r: Run & { id: number }, tier: string | null | undefined) {
    if (tier !== "change") return run(r)
    try {
      const windows = await invoke<string>("preview_tool", { tool: r.tool, args: r.args })
      setView({ kind: "confirm", run: r, windows })
    } catch (error) {
      void outcome(r.id, "refused", reason(error))
      setView({ kind: "say", text: reason(error), failed: true })
    }
  }

  async function offline(command: string, note: string) {
    const pattern = matchPattern(command)
    if (!pattern) return setView({ kind: "say", text: "Nothing I can do offline for that.", note })
    await run({ id: null, ...pattern }, note)
  }

  async function submit() {
    const command = text.trim()
    if (!command || busy.current) return
    busy.current = true
    setText("") // also stops a late second Enter from sending the same text again
    try {
      if (!signedIn.current) return await offline(command, OFFLINE_NOTE)
      setView({ kind: "say", text: "Thinking…" })
      let data
      try {
        const answer = await client.POST("/api/commands", { body: { text: command }, signal: AbortSignal.timeout(REQUEST_MS) })
        data = answer.data
      } catch {
        data = undefined
      }
      if (!data) return await offline(command, OFFLINE_NOTE)
      if ("offline" in data) return await offline(command, data.offline === "capped" ? CAPPED_NOTE : OFFLINE_NOTE)
      if (data.tool === null) return setView({ kind: "say", text: data.say })
      await propose({ id: data.id, tool: data.tool, args: data.args ?? {}, say: data.say }, data.tier)
    } finally {
      busy.current = false
    }
  }

  async function confirm() {
    const v = viewRef.current
    if (v.kind !== "confirm" || busy.current) return
    busy.current = true
    try {
      await run(v.run)
    } finally {
      busy.current = false
    }
  }

  async function open(index: number) {
    if (busy.current) return
    try {
      await invoke("open_found", { index })
      hide()
    } catch (error) {
      setView({ kind: "say", text: reason(error), failed: true })
    }
  }

  function onKeyDown(event: KeyboardEvent) {
    if (event.key === "Escape") {
      event.preventDefault()
      cancelConfirm()
      reset()
      hide()
    } else if (event.key === "Enter") {
      event.preventDefault()
      if (event.repeat) return
      if (view.kind === "confirm") void confirm()
      else if (view.kind === "files") void open(view.selected)
      else void submit()
    } else if (view.kind === "files" && (event.key === "ArrowDown" || event.key === "ArrowUp")) {
      event.preventDefault()
      const step = event.key === "ArrowDown" ? 1 : -1
      setView({ ...view, selected: Math.min(view.files.length - 1, Math.max(0, view.selected + step)) })
    }
  }

  return (
    <main onKeyDown={onKeyDown} className="flex min-h-svh flex-col justify-end p-2">
      <div className="flex flex-col overflow-hidden rounded-xl border border-line bg-panel text-sm text-mist shadow-lg">
        {view.kind === "confirm" && (
          <div className="flex items-center gap-3 border-b border-line bg-hover px-3 py-2">
            <div className="min-w-0 flex-1">
              <p className="font-medium">{view.run.say}</p>
              <p className="truncate text-xs text-mist-2">{view.windows}</p>
            </div>
            <Button size="sm" data-selected="true" onClick={() => void confirm()} className="border border-primary font-medium disabled:opacity-80">
              Confirm (Enter)
            </Button>
          </div>
        )}
        {view.kind === "say" && (
          <div className="border-b border-line px-3 py-2">
            <p className={cn(view.failed && "text-alert")}>{view.text}</p>
            {view.note && <p className="text-xs text-mist-2">{view.note}</p>}
          </div>
        )}
        {view.kind === "files" && (
          <ul className="max-h-48 overflow-y-auto border-b border-line">
            {view.files.map((file, i) => (
              <li key={file.path}>
                <button type="button" data-selected={i === view.selected} onClick={() => void open(i)}
                        className="block w-full px-3 py-1.5 text-left hover:bg-hover data-[selected=true]:bg-hover data-[selected=true]:shadow-[inset_2px_0_0_var(--color-mist)]">
                  <span className="block truncate">{file.name}</span>
                  <span className="block truncate text-xs text-mist-2">{file.path}</span>
                </button>
              </li>
            ))}
          </ul>
        )}
        <input ref={input} autoFocus autoComplete="off" spellCheck={false} maxLength={500} aria-label="Command"
               placeholder="What should I do?" value={text}
               onChange={(e) => {
                 setText(e.target.value)
                 if (view.kind === "files" || (view.kind === "say" && !busy.current)) setView({ kind: "idle" })
               }}
               className="bg-transparent px-3 py-3 text-mist outline-none placeholder:text-mist-2" />
      </div>
    </main>
  )
}
