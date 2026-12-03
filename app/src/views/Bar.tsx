import { cn } from "cn"
import { useCallback, useEffect, useRef, useState, type KeyboardEvent } from "react"
import { useAuth } from "@/api/auth"
import { connectEvents } from "@/api/events"
import { APP_RETRY_MS } from "@/api/online"
import { Button } from "@/components/ui/button"
import { matchPattern } from "@/lib/patterns"
import { invoke, listen, type Connection } from "@/lib/tauri"

export const HIDE_MS = 1500 // how long a finished run stays visible, like a toast
const PRESENCE_MS = 60_000 // how often this machine tells the engine whether it's in use
const AWAY_SECONDS = 86_400 // an unreadable or very long idle time is reported as a day
const ALERT_HIDE_MS = 8_000
const ALERT_WAIT_MS = 2_000 // an alert waits while the owner is using the bar…
const ALERT_WAIT_TRIES = 30 // …for up to a minute
const REQUEST_MS = 20_000 // longer than the engine's worst case (10 s AI + 5 s YouTube)
const OFFLINE_NOTE = "AI offline: using simple commands"
const CAPPED_NOTE = "AI paused (spending cap)"

type Run = { id: number | null; tool: string; args: Record<string, unknown>; say: string }
type View =
  | { kind: "idle" }
  | { kind: "say"; text: string; note?: string; failed?: boolean; open?: boolean }
  | { kind: "confirm"; run: Run & { id: number }; windows: string }
  | { kind: "files"; files: { name: string; path: string }[]; selected: number }

/** The confirm row's question, built from the tool and args, never from the model's own wording. */
export function confirmHeadline(run: { tool: string; args: Record<string, unknown> }) {
  if (run.tool === "close_app") return "Close these windows?"
  if (run.tool === "claude_code") return "Start Claude Code?"
  if (run.tool === "arrange_windows") {
    return run.args.minimise_all ? "Minimise all windows?" : `Put ${String(run.args.left)} left, ${String(run.args.right)} right?`
  }
  return "Make this change?"
}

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
  const { client, password, signIn, baseUrl, fetch: authFetch } = useAuth()
  const [text, setText] = useState("")
  const [view, setView] = useState<View>({ kind: "idle" })
  const busy = useRef(false) // a second Enter while a request or run is in flight does nothing
  const generation = useRef(0) // Esc or blur while the engine is thinking bumps this: the late answer is dropped
  const asking = useRef(false) // true only while waiting for the engine or for the preview
  const hideTimer = useRef<ReturnType<typeof setTimeout> | undefined>(undefined)
  const input = useRef<HTMLInputElement>(null)
  const signedIn = useRef(false)
  const signedOut = password === null
  signedIn.current = !signedOut
  const viewRef = useRef(view)
  viewRef.current = view

  // transparent window: the page itself must not paint the corners
  useEffect(() => {
    document.documentElement.style.background = "transparent"
    document.body.style.background = "transparent"
  }, [])

  // sign in with the connection the app remembers (the dashboard's own), retrying while the engine is away
  // (it restarts when a 401 signs the bar out)
  useEffect(() => {
    if (!signedOut) return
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
  }, [signIn, signedOut])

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
  const keepOpen = () => clearTimeout(hideTimer.current)
  useEffect(() => keepOpen, [])

  /** Drop a request still waiting on the engine; its answer is cancelled when it arrives. */
  const abandon = useCallback(() => {
    if (!asking.current) return
    generation.current++
    asking.current = false
    busy.current = false
  }, [])

  const reset = useCallback(() => {
    setText("")
    setView({ kind: "idle" })
    input.current?.focus()
  }, [])

  const cancelConfirm = useCallback(() => {
    const v = viewRef.current
    if (v.kind !== "confirm") return
    viewRef.current = { kind: "idle" } // so Esc followed by the blur it causes posts only one outcome
    void outcome(v.run.id, "cancelled", "")
  }, [outcome])

  // each time the bar is shown start clean; when it loses focus an open confirm is withdrawn
  useEffect(() => {
    const onFocus = () => {
      keepOpen()
      if (!busy.current) reset()
    }
    const onBlur = () => {
      abandon()
      cancelConfirm()
      if (viewRef.current.kind === "confirm") setView({ kind: "idle" })
    }
    window.addEventListener("focus", onFocus)
    window.addEventListener("blur", onBlur)
    return () => {
      window.removeEventListener("focus", onFocus)
      window.removeEventListener("blur", onBlur)
    }
  }, [reset, cancelConfirm, abandon])

  /** The laptop opened Spotify on the found track; the engine starts it on this computer's Spotify. */
  async function startSpotify(args: Record<string, unknown>): Promise<{ text: string; failed: boolean }> {
    const device = await invoke<string>("machine_name")
    const { data, error } = await client.POST("/api/spotify/play", {
      body: { uri: String(args.uri), device }, signal: AbortSignal.timeout(REQUEST_MS),
    })
    if (data) return { text: `Playing ${String(args.name ?? "it")} on Spotify`, failed: false }
    const detail = (error as { detail?: unknown } | undefined)?.detail
    return { text: typeof detail === "string" ? detail : "Spotify didn't start.", failed: true }
  }

  async function run(r: Run, note?: string) {
    try {
      let done = await invoke<string>("run_tool", { tool: r.tool, args: r.args })
      let failed = false
      if (r.tool === "play" && r.args.platform === "spotify" && typeof r.args.uri === "string") {
        ;({ text: done, failed } = await startSpotify(r.args))
      }
      void outcome(r.id, failed ? "failed" : "ok", done)
      if (r.tool === "find_file") return setView({ kind: "files", files: parseFiles(done), selected: 0 })
      setView({ kind: "say", text: done, note, failed })
      clearTimeout(hideTimer.current)
      hideTimer.current = setTimeout(hide, HIDE_MS)
    } catch (error) {
      void outcome(r.id, "failed", reason(error))
      setView({ kind: "say", text: reason(error), note, failed: true })
    }
  }

  // Remote mode (switched on in the tray or Settings, on this machine only): tell the engine, and while on, run
  // the Telegram commands meant for this machine like typed ones, with the bar shown so they are seen here.
  async function runRemote(event: { id: number; tool: string; args: Record<string, unknown>; say: string }) {
    // the owner is using the bar here: never replace their confirm, file list or pending request
    if (busy.current || asking.current || viewRef.current.kind === "confirm" || viewRef.current.kind === "files") {
      return void outcome(event.id, "refused", "the bar is in use at the laptop")
    }
    // claim first: an event that arrives late (a laptop waking up) finds the minute gone and runs nothing
    const claimed = await client.POST("/api/commands/{command_id}/claim", { params: { path: { command_id: event.id } } })
      .catch(() => null)
    if (!claimed?.response.ok) return
    busy.current = true
    try {
      await invoke("reveal_bar").catch(() => {})
      await run({ id: event.id, tool: event.tool, args: event.args, say: event.say }, "From Telegram")
    } finally {
      busy.current = false
    }
  }
  const runRemoteRef = useRef(runRemote)
  runRemoteRef.current = runRemote

  // Presence (M6 part 2c): tell the engine whether this machine is in use, once a minute, and show the alerts it
  // routes here. An alert never takes focus, and waits while the owner is using the bar.
  async function showAlert(alert: { text: string; open: string | null }, tries = 0) {
    if (busy.current || asking.current || viewRef.current.kind === "confirm" || viewRef.current.kind === "files") {
      if (tries < ALERT_WAIT_TRIES) setTimeout(() => void showAlert(alert, tries + 1), ALERT_WAIT_MS)
      return
    }
    await invoke("show_bar_quietly").catch(() => {})
    setView({ kind: "say", text: alert.text, open: alert.open !== null })
    clearTimeout(hideTimer.current)
    hideTimer.current = setTimeout(hide, ALERT_HIDE_MS)
  }
  const showAlertRef = useRef(showAlert)
  showAlertRef.current = showAlert
  useEffect(() => {
    if (signedOut) return
    let mine: number | null = null
    const controller = new AbortController()
    async function report() {
      // the engine stores when input last happened (now minus this), so "away" means five minutes since input
      const idle = await invoke<number>("idle_seconds").catch(() => AWAY_SECONDS)
      const { data } = await client.POST("/api/presence", { body: { idle_seconds: Math.min(idle, AWAY_SECONDS) } })
        .catch(() => ({ data: undefined }))
      if (data) mine = data.device_id
    }
    const timer = setInterval(() => void report(), PRESENCE_MS)
    // listen only once this machine knows its own id, so no early alert is dropped
    void report().then(() => controller.signal.aborted || connectEvents({
      fetch: authFetch,
      url: `${baseUrl}/api/events`,
      getPassword: () => password,
      onEvent: (event) => {
        if (event.kind === "pc_alert" && mine !== null && event.device_id === mine) void showAlertRef.current(event)
      },
      onReconnect: () => {},
      onUnauthorized: () => controller.abort(),
      signal: controller.signal,
    }))
    return () => {
      clearInterval(timer)
      controller.abort()
    }
  }, [signedOut, client, baseUrl, authFetch, password])
  useEffect(() => {
    if (signedOut) return
    let events: AbortController | null = null
    let cancelled = false
    let latest = 0 // quick on/off/on switches: only the last sync may open (or close) the stream
    async function sync() {
      const seq = ++latest
      const on = await invoke<boolean>("get_remote").catch(() => false)
      if (cancelled || seq !== latest) return
      const { data } = await client.POST("/api/remote", { body: { on } }).catch(() => ({ data: undefined }))
      if (cancelled || seq !== latest) return
      events?.abort()
      events = null
      if (!on || !data) return
      const mine = data.device_id
      const controller = new AbortController()
      events = controller
      connectEvents({
        fetch: authFetch,
        url: `${baseUrl}/api/events`,
        getPassword: () => password,
        onEvent: (event) => {
          if (event.kind !== "remote_command" || event.device_id !== mine) return
          void runRemoteRef.current(event)
        },
        onReconnect: () => {},
        onUnauthorized: () => controller.abort(),
        signal: controller.signal,
      })
    }
    void sync()
    const stop = listen("remote-changed", () => void sync())
    return () => {
      cancelled = true
      stop()
      events?.abort()
    }
  }, [signedOut, client, baseUrl, authFetch, password])

  async function propose(r: Run & { id: number }, tier: string | null | undefined, generationAtStart: number) {
    if (tier !== "change") return run(r)
    try {
      const windows = await invoke<string>("preview_tool", { tool: r.tool, args: r.args })
      if (generationAtStart !== generation.current) return void outcome(r.id, "cancelled", "")
      setView({ kind: "confirm", run: r, windows })
    } catch (error) {
      void outcome(r.id, "refused", reason(error))
      if (generationAtStart === generation.current) setView({ kind: "say", text: reason(error), failed: true })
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
    asking.current = true
    keepOpen()
    const mine = generation.current
    const dropped = () => mine !== generation.current // Esc or blur came while we waited
    setText("") // also stops a late second Enter from sending the same text again
    try {
      if (!signedIn.current) return await offline(command, OFFLINE_NOTE)
      setView({ kind: "say", text: "Thinking…" })
      let data
      try {
        // only the project names go to the engine; the folders stay on this machine
        const projects = await invoke<{ projects: Array<{ name: string }> }>("get_projects")
          .then((view) => view.projects.map((p) => p.name)).catch(() => [])
        const answer = await client.POST("/api/commands", { body: { text: command, projects }, signal: AbortSignal.timeout(REQUEST_MS) })
        data = answer.data
      } catch {
        data = undefined
      }
      if (dropped()) return void (data && "id" in data && outcome(data.id, "cancelled", ""))
      asking.current = false
      if (!data) return await offline(command, OFFLINE_NOTE)
      if ("offline" in data) return await offline(command, data.offline === "capped" ? CAPPED_NOTE : OFFLINE_NOTE)
      if (data.tool === null) return setView({ kind: "say", text: data.say })
      asking.current = data.tier === "change"
      await propose({ id: data.id, tool: data.tool, args: data.args ?? {}, say: data.say }, data.tier, mine)
    } finally {
      if (!dropped()) {
        asking.current = false
        busy.current = false
      }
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
    busy.current = true
    try {
      await invoke("open_found", { index })
      hide()
    } catch (error) {
      setView({ kind: "say", text: reason(error), failed: true })
    } finally {
      busy.current = false
    }
  }

  function onKeyDown(event: KeyboardEvent) {
    keepOpen() // typing during the result's moment on screen keeps the bar
    if (event.key === "Escape") {
      event.preventDefault()
      abandon()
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
              <p className="font-medium">{confirmHeadline(view.run)}</p>
              {view.run.say && <p className="truncate text-xs text-mist-2">{view.run.say}</p>}
              {view.run.tool === "claude_code"
                ? <p className="max-h-36 overflow-y-auto whitespace-pre-wrap text-xs text-mist-2">{view.windows}</p>
                : <p className="truncate text-xs text-mist-2">{view.windows}</p>}
            </div>
            <Button size="sm" data-selected="true" onClick={() => void confirm()} className="border border-mist font-medium ring-2 ring-mist/40 disabled:opacity-80">
              Confirm (Enter)
            </Button>
          </div>
        )}
        {view.kind === "say" && (
          <div className="border-b border-line px-3 py-2">
            <p className={cn(view.failed && "text-alert")}>{view.text}</p>
            {view.note && <p className="text-xs text-mist-2">{view.note}</p>}
            {view.open && (
              <Button size="xs" variant="outline" className="mt-1.5" onClick={() => void invoke("open_dashboard").catch(() => {})}>
                Open
              </Button>
            )}
          </div>
        )}
        {view.kind === "files" && (
          <ul className="max-h-48 overflow-y-auto border-b border-line">
            {view.files.map((file, i) => (
              <li key={file.path}>
                <button type="button" data-selected={i === view.selected} onClick={() => void open(i)}
                        className="block w-full px-3 py-1.5 text-left data-[selected=false]:hover:bg-hover data-[selected=true]:bg-line data-[selected=true]:shadow-[inset_3px_0_0_var(--color-mist)]">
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
                 if (view.kind === "confirm") {
                   cancelConfirm() // a new command withdraws the old change: Enter must not run it
                   setView({ kind: "idle" })
                 }
                 if (view.kind === "files" || (view.kind === "say" && !busy.current)) setView({ kind: "idle" })
               }}
               className="bg-transparent px-3 py-3 text-mist outline-none placeholder:text-mist-2" />
      </div>
    </main>
  )
}
