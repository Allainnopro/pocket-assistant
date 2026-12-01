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
      <Row name="Apps the bar can open" style={style(3)}>
        {apps.text && <span className="text-mist-2">{apps.text}</span>}
        <Button size="xs" variant="outline" disabled={apps.busy} onClick={refresh}>Refresh app list</Button>
      </Row>
    </>
  )
}
