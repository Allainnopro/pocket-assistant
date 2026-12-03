import { useQuery, useQueryClient } from "@tanstack/react-query"
import { TriangleAlert } from "lucide-react"
import { useEffect, useState, type CSSProperties, type KeyboardEvent, type ReactNode } from "react"
import { keys } from "@/api/keys"
import { Button } from "@/components/ui/button"
import { ToggleButton } from "@/components/profile/Pills"
import { invoke, isTauri, listen } from "@/lib/tauri"

const MODIFIER_KEYS = new Set(["Control", "Alt", "Shift", "Meta", "AltGraph"])

/** A key press as the accelerator text Rust parses, e.g. "Ctrl+Alt+Space"; null while only modifiers are held. */
function comboOf(e: KeyboardEvent): string | null {
  if (MODIFIER_KEYS.has(e.key)) return null
  const key = e.code.replace(/^Key|^Digit/, "")
  return [e.ctrlKey && "Ctrl", e.altKey && "Alt", e.shiftKey && "Shift", e.metaKey && "Super", key].filter(Boolean).join("+")
}

const message = (e: unknown) => (e instanceof Error ? e.message : String(e))

type Project = { name: string; path: string }

/** A project's name: its folder's name, in the letters the engine accepts. */
function projectName(path: string): string {
  const folder = path.replace(/[\\/]+$/, "").split(/[\\/]/).pop() ?? ""
  return folder.replace(/[^A-Za-z0-9._-]/g, "-").slice(0, 40) || "project"
}

function Row({ name, style, children }: { name: string; style: CSSProperties; children: ReactNode }) {
  return (
    <div data-desktop-row style={style} className="arrive flex items-center justify-between gap-4 border-t border-line py-2.5">
      <span className="text-sm text-mist">{name}</span>
      <span className="flex shrink-0 items-center gap-3 text-sm">{children}</span>
    </div>
  )
}

/** The hotkey and app list live in the desktop app, one per computer; a browser tab can't change them. */
export function DesktopAgent({ style }: { style: (n: number) => CSSProperties }) {
  const queryClient = useQueryClient()
  const inApp = isTauri()
  const hotkey = useQuery({ queryKey: keys.hotkey, queryFn: () => invoke<string>("get_hotkey"), enabled: inApp })
  const startup = useQuery({ queryKey: keys.hotkeyError, queryFn: () => invoke<string | null>("hotkey_error"), enabled: inApp })
  const [recording, setRecording] = useState(false)
  const [refused, setRefused] = useState<string | null>(null)
  const [apps, setApps] = useState<{ busy: boolean; text: string | null }>({ busy: false, text: null })
  const remote = useQuery({ queryKey: keys.remote, queryFn: () => invoke<boolean>("get_remote"), enabled: inApp })
  const projects = useQuery({ queryKey: keys.projects, queryFn: () => invoke<Project[]>("get_projects"), enabled: inApp })
  const [folder, setFolder] = useState("")
  const [projectError, setProjectError] = useState<string | null>(null)

  async function saveProjects(next: Project[]) {
    try {
      await invoke("set_projects", { projects: next })
      setProjectError(null)
      return true
    } catch (err) {
      setProjectError(message(err))
      return false
    } finally {
      await queryClient.invalidateQueries({ queryKey: keys.projects })
    }
  }

  async function addProject() {
    const path = folder.trim()
    if (!path) return
    if (await saveProjects([...(projects.data ?? []), { name: projectName(path), path }])) setFolder("")
  }
  // the tray tick changes it too
  useEffect(() => (inApp ? listen("remote-changed", () => void queryClient.invalidateQueries({ queryKey: keys.remote })) : undefined),
    [inApp, queryClient])

  async function toggleRemote() {
    try {
      await invoke("set_remote", { on: !remote.data })
    } finally {
      await queryClient.invalidateQueries({ queryKey: keys.remote })
    }
  }

  async function record(e: KeyboardEvent) {
    e.preventDefault()
    if (e.key === "Escape" && !e.ctrlKey && !e.altKey && !e.shiftKey && !e.metaKey) return setRecording(false)
    const combo = comboOf(e)
    if (!combo) return
    setRecording(false)
    try {
      await invoke("set_hotkey", { combo })
      setRefused(null)
      await queryClient.invalidateQueries({ queryKey: keys.hotkey })
      await queryClient.invalidateQueries({ queryKey: keys.hotkeyError })
    } catch (err) {
      setRefused(message(err))
      await queryClient.invalidateQueries({ queryKey: keys.hotkeyError })
    }
  }

  async function refresh() {
    setApps({ busy: true, text: null })
    try {
      setApps({ busy: false, text: `${await invoke<number>("refresh_apps")} apps found` })
    } catch (err) {
      setApps({ busy: false, text: message(err) })
    }
  }

  if (!inApp) return <p className="arrive text-sm text-mist-2" style={style(2)}>Set in the desktop app, on each computer.</p>
  return (
    <>
      <Row name="Hotkey" style={style(2)}>
        {recording ? (
          <button
            type="button" autoFocus aria-pressed="true" onKeyDown={record} onBlur={() => setRecording(false)}
            className="lamp-focus rounded border border-mist bg-hover px-2 py-0.5 text-xs text-mist"
          >
            Press the new combo (Esc cancels)
          </button>
        ) : (
          <>
            <code className="rounded bg-hover px-1.5 py-0.5 text-xs text-mist">{hotkey.data ?? "…"}</code>
            <Button size="xs" variant="outline" onClick={() => { setRefused(null); setRecording(true) }}>Change</Button>
          </>
        )}
      </Row>
      {[refused, startup.data].map((text, i) => text && (
        <span key={i} data-severity="alert" className="flex items-center gap-1.5 pb-1 text-sm text-alert">
          <TriangleAlert className="size-4 shrink-0" aria-hidden />{text}
        </span>
      ))}
      <Row name="Remote mode (Telegram)" style={style(3)}>
        <span className="text-xs text-mist-2">Runs harmless commands from Telegram; keeps this computer awake</span>
        <ToggleButton selected={remote.data === true} disabled={remote.data === undefined} onClick={toggleRemote}>
          {remote.data ? "On" : "Off"}
        </ToggleButton>
      </Row>
      <Row name="Claude Code projects" style={style(3)}>
        <span className="flex flex-col items-end gap-1.5">
          {(projects.data ?? []).map((p) => (
            <span key={p.name} className="flex items-center gap-2 text-xs">
              <span className="text-mist">{p.name}</span>
              <code className="text-mist-2">{p.path}</code>
              <Button size="xs" variant="outline" aria-label={`Remove ${p.name}`}
                      onClick={() => void saveProjects((projects.data ?? []).filter((x) => x.name !== p.name))}>Remove</Button>
            </span>
          ))}
          <span className="flex items-center gap-2">
            <input aria-label="Project folder" value={folder} onChange={(e) => setFolder(e.target.value)}
                   placeholder={"C:\\Users\\you\\project"} className="lamp-focus w-56 rounded border border-line bg-transparent px-2 py-0.5 text-xs text-mist" />
            <Button size="xs" variant="outline" disabled={!folder.trim()} onClick={() => void addProject()}>Add</Button>
          </span>
        </span>
      </Row>
      {projectError && (
        <span data-severity="alert" className="flex items-center gap-1.5 pb-1 text-sm text-alert">
          <TriangleAlert className="size-4 shrink-0" aria-hidden />{projectError}
        </span>
      )}
      <Row name="Apps the bar can open" style={style(3)}>
        {apps.text && <span className="text-mist-2">{apps.text}</span>}
        <Button size="xs" variant="outline" disabled={apps.busy} onClick={refresh}>Refresh app list</Button>
      </Row>
    </>
  )
}
