import { useQuery, useQueryClient } from "@tanstack/react-query"
import { FolderOpen, TriangleAlert } from "lucide-react"
import { useEffect, useState } from "react"
import { keys } from "@/api/keys"
import { Button } from "@/components/ui/button"
import { Dialog, DialogContent, DialogDescription, DialogTitle } from "@/components/ui/dialog"
import { step } from "@/lib/motion"
import { invoke, isTauri } from "@/lib/tauri"

type Project = { name: string; path: string }
type View = { root: string | null; suggestion: string | null; projects: Project[]; problem: string | null }

const message = (e: unknown) => (e instanceof Error ? e.message : String(e))
const field = "lamp-focus rounded border border-line bg-transparent px-2 py-1 text-sm text-mist"

/** Claude Code projects: the folders inside one projects folder, per computer. Create one, or send one to the
 * Recycle Bin after typing its name. */
export function Projects() {
  const inApp = isTauri()
  const queryClient = useQueryClient()
  const view = useQuery({ queryKey: keys.projects, queryFn: () => invoke<View>("get_projects"), enabled: inApp })
  const [root, setRoot] = useState("")
  const [name, setName] = useState("")
  const [error, setError] = useState<string | null>(null)
  const [deleting, setDeleting] = useState<string | null>(null)
  const [typed, setTyped] = useState("")

  useEffect(() => {
    if (view.data) setRoot(view.data.root ?? view.data.suggestion ?? "")
  }, [view.data])

  async function act(run: () => Promise<unknown>): Promise<boolean> {
    try {
      await run()
      setError(null)
      return true
    } catch (err) {
      setError(message(err))
      return false
    } finally {
      await queryClient.invalidateQueries({ queryKey: keys.projects })
    }
  }

  async function create() {
    if (await act(() => invoke("create_project", { name: name.trim() }))) setName("")
  }

  async function remove() {
    const target = deleting
    setDeleting(null)
    setTyped("")
    if (target) await act(() => invoke("delete_project", { name: target }))
  }

  if (!inApp) return <p className="px-8 py-7 text-sm text-mist-2">Projects live on each computer: open them in the desktop app.</p>
  const data = view.data
  return (
    <div className="h-full overflow-y-auto px-8 py-7">
      <div className="flex max-w-3xl flex-col gap-6">
        <h1 className="arrive font-serif text-2xl font-normal text-mist" style={step(0)}>Projects</h1>
        <p className="arrive text-sm text-mist-2" style={step(1)}>
          Every folder inside your projects folder is a project. Start Claude Code in one from the bar:
          {" \"claude: … in project-name\", or name any folder's full path."}
        </p>
        <div className="arrive flex items-center gap-2" style={step(2)}>
          <input aria-label="Projects folder" value={root} onChange={(e) => setRoot(e.target.value)}
                 placeholder={"C:\\Users\\you\\Projects"} className={`${field} min-w-0 flex-1`} />
          <Button size="sm" variant="outline" disabled={!root.trim() || root.trim() === data?.root}
                  onClick={() => void act(() => invoke("set_projects_root", { root: root.trim() }))}>Use this folder</Button>
        </div>
        {(error ?? data?.problem) && (
          <p data-severity="alert" className="flex items-center gap-1.5 text-sm text-alert">
            <TriangleAlert className="size-4 shrink-0" aria-hidden />{error ?? data?.problem}
          </p>
        )}
        {data?.root && !data.problem && (
          <>
            <div className="arrive flex items-center gap-2" style={step(3)}>
              <input aria-label="New project name" value={name} onChange={(e) => setName(e.target.value)}
                     onKeyDown={(e) => { if (e.key === "Enter" && name.trim()) void create() }}
                     placeholder="new-project" className={`${field} w-56`} />
              <Button size="sm" variant="outline" disabled={!name.trim()} onClick={() => void create()}>Create</Button>
            </div>
            {data.projects.length === 0
              ? <p className="text-sm text-mist-2">No projects yet: create one above, or add folders in Explorer.</p>
              : (
                <ul className="flex flex-col">
                  {data.projects.map((p) => (
                    <li key={p.name} className="flex items-center justify-between gap-4 border-t border-line py-2.5">
                      <span className="flex min-w-0 items-center gap-2">
                        <FolderOpen className="size-4 shrink-0 text-mist-2" aria-hidden />
                        <span className="text-sm text-mist">{p.name}</span>
                        <code className="truncate text-xs text-mist-2">{p.path}</code>
                      </span>
                      <Button size="xs" variant="outline" aria-label={`Delete ${p.name}`} onClick={() => setDeleting(p.name)}>Delete</Button>
                    </li>
                  ))}
                </ul>
              )}
          </>
        )}
      </div>
      <Dialog open={deleting !== null} onOpenChange={(open) => { if (!open) { setDeleting(null); setTyped("") } }}>
        <DialogContent>
          <DialogTitle>Delete {deleting}?</DialogTitle>
          <DialogDescription>
            The folder and everything in it goes to the Recycle Bin. Type <strong>{deleting}</strong> to confirm.
          </DialogDescription>
          <input aria-label={`Type ${deleting ?? ""} to confirm`} value={typed} onChange={(e) => setTyped(e.target.value)} className={field} />
          <Button variant="destructive" disabled={typed !== deleting} onClick={() => void remove()}>Move to Recycle Bin</Button>
        </DialogContent>
      </Dialog>
    </div>
  )
}
