import { useQuery } from "@tanstack/react-query"
import { ChevronDown, Search, Settings as SettingsIcon } from "lucide-react"
import { useEffect, useLayoutEffect, useRef, useState } from "react"
import { NavLink, Outlet, useLocation, useNavigate } from "react-router"
import { useAuth } from "@/api/auth"
import { unwrap } from "@/api/client"
import { keys } from "@/api/keys"
import { useShortcuts } from "@/lib/keys"
import { cn } from "@/lib/utils"
import { CommandPalette } from "./CommandPalette"
import { Toaster } from "./Toast"

/** The emails list's default query (Emails view, Important, 7 days): shared, so the count costs nothing. */
export const IMPORTANT_EMAILS = { section: "important", days: 7 } as const

function useCounts() {
  const { client } = useAuth()
  const forYou = useQuery({
    queryKey: keys.tabCount("for_you"),
    queryFn: () => unwrap(client.GET("/api/opportunities", { params: { query: { tab: "for_you", limit: 1 } } })),
  })
  const emails = useQuery({
    queryKey: keys.emails(IMPORTANT_EMAILS),
    queryFn: () => unwrap(client.GET("/api/emails", { params: { query: IMPORTANT_EMAILS } })),
  })
  return { opportunities: forYou.data?.tab_total, emails: emails.data?.items.length }
}

type Item = { to: string; label: string; count?: "opportunities" | "emails" }

/** The sidebar's groups, like sessions grouped in Claude desktop; a new feature gets a group, not a Settings row. */
const GROUPS: Array<{ id: string; label: string; items: Item[] }> = [
  { id: "inbox", label: "Inbox", items: [
    { to: "/", label: "Today" },
    { to: "/opportunities", label: "Opportunities", count: "opportunities" },
    { to: "/emails", label: "Emails", count: "emails" },
    { to: "/reports", label: "Reports" },
  ] },
  { id: "agent", label: "Agent", items: [
    { to: "/projects", label: "Projects" },
    { to: "/commands", label: "Command history" },
  ] },
]
const COLLAPSED_KEY = "sidebar.collapsed"

function loadCollapsed(): string[] {
  try {
    const saved: unknown = JSON.parse(localStorage.getItem(COLLAPSED_KEY) ?? "[]")
    return Array.isArray(saved) ? saved.filter((id): id is string => typeof id === "string") : []
  } catch {
    return []
  }
}

export function Shell() {
  const navigate = useNavigate()
  const counts = useCounts()
  const [palette, setPalette] = useState(false)
  const { pathname } = useLocation()
  const nav = useRef<HTMLElement>(null)
  const [marker, setMarker] = useState<{ top: number; height: number } | null>(null)
  const [collapsed, setCollapsed] = useState<string[]>(loadCollapsed)
  function toggle(id: string) {
    const next = collapsed.includes(id) ? collapsed.filter((c) => c !== id) : [...collapsed, id]
    setCollapsed(next)
    try {
      localStorage.setItem(COLLAPSED_KEY, JSON.stringify(next))
    } catch {
      // not remembered this time; the sidebar still works
    }
  }
  useLayoutEffect(() => { // the amber marker slides to the current page's tab
    const current = nav.current?.querySelector<HTMLElement>('[aria-current="page"]')
    setMarker(current ? { top: current.offsetTop, height: current.offsetHeight } : null)
  }, [pathname, collapsed])

  useShortcuts({
    "g t": () => navigate("/"),
    "g o": () => navigate("/opportunities"),
    "g e": () => navigate("/emails"),
    "g r": () => navigate("/reports"),
    "g s": () => navigate("/settings"),
    "g p": () => navigate("/projects"),
    "g c": () => navigate("/commands"),
    "/": () => setPalette(true),
  })
  useEffect(() => {
    function onKey(event: KeyboardEvent) { // Ctrl+K (or Cmd+K) toggles the palette, even from a field
      if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "k") {
        event.preventDefault()
        setPalette((open) => !open)
      }
    }
    window.addEventListener("keydown", onKey)
    return () => window.removeEventListener("keydown", onKey)
  }, [])

  return (
    // relative + overflow-hidden: absolutely placed descendants are held in here, so they can never stretch the
    // document and give the window its own scrollbar (only the page inside scrolls)
    <div className="relative flex h-svh overflow-hidden bg-ink text-mist">
      <aside className="flex w-52 shrink-0 flex-col border-r border-line px-2.5 py-4">
        <div className="mx-2 mb-4 flex items-center gap-2 font-semibold">
          <span className="size-2.5 rounded-[3px] bg-lamp" aria-hidden />
          Pocket
        </div>
        <nav ref={nav} className="relative flex flex-col gap-2">
          {marker && (
            <span data-marker aria-hidden style={{ transform: `translateY(${marker.top}px)`, height: marker.height }}
                  className="pointer-events-none absolute top-0 left-0 w-0.5 rounded-full bg-lamp transition-transform duration-300 ease-[cubic-bezier(0.3,1.35,0.5,1)]" />
          )}
          {GROUPS.map((group) => {
            const open = !collapsed.includes(group.id)
            return (
              <div key={group.id} className="flex flex-col gap-0.5">
                <button type="button" aria-expanded={open} onClick={() => toggle(group.id)}
                        className="lamp-focus flex items-center gap-1 rounded px-2.5 py-1 text-xs font-medium text-mist-2 hover:text-mist">
                  {group.label}
                  <ChevronDown aria-hidden className={cn("size-3.5 transition-transform", !open && "-rotate-90")} />
                </button>
                {open && group.items.map(({ to, label, count }) => (
                  <NavLink key={to} to={to} end={to === "/"}
                           className={({ isActive }) => cn("flex items-center justify-between rounded-md px-2.5 py-1.5 text-sm transition-colors lamp-focus",
                             isActive ? "bg-hover text-mist" : "text-mist-2 hover:text-mist")}>
                    {({ isActive }) => (
                      <>
                        <span className={isActive ? undefined : "lamp-underline"}>{label}</span>
                        {count && counts[count] !== undefined && <span className="text-xs text-mist-2 tabular-nums">{counts[count]}</span>}
                      </>
                    )}
                  </NavLink>
                ))}
              </div>
            )
          })}
        </nav>
        <div className="mt-auto flex items-center gap-1.5">
          <button type="button" onClick={() => setPalette(true)}
                  className="lamp-hover lamp-focus flex min-w-0 flex-1 items-center justify-between rounded-md border border-line px-2.5 py-1.5 text-xs text-mist-2">
            <span className="flex items-center gap-1.5"><Search className="size-3.5" aria-hidden />Search</span>
            <kbd className="rounded border border-line px-1 text-[10.5px]">Ctrl K</kbd>
          </button>
          <NavLink to="/settings" aria-label="Settings" title="Settings (g s)"
                   className={({ isActive }) => cn("lamp-focus rounded-md border p-1.5 transition-colors",
                     isActive ? "border-lamp bg-hover text-lamp" : "border-line text-mist-2 hover:text-mist")}>
            <SettingsIcon className="size-4" aria-hidden />
          </NavLink>
        </div>
      </aside>
      <main className="min-w-0 flex-1 overflow-hidden">
        <Outlet />
      </main>
      <CommandPalette open={palette} onOpenChange={setPalette} />
      <Toaster />
    </div>
  )
}
