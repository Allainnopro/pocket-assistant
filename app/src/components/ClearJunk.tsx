import { useMutation, useQuery } from "@tanstack/react-query"
import { TriangleAlert } from "lucide-react"
import { useEffect, useRef, useState } from "react"
import { useAuth } from "@/api/auth"
import { ApiError, unwrap } from "@/api/client"
import { keys } from "@/api/keys"
import { useOnline } from "@/api/online"
import { toast } from "@/components/Toast"
import { Button } from "@/components/ui/button"
import { Dialog, DialogContent, DialogDescription, DialogTitle } from "@/components/ui/dialog"
import { dayGroup } from "@/lib/time"

/** The junk in the Gmail inbox right now, all ticked; archiving happens only by the button here. */
export function ClearJunk() {
  const [open, setOpen] = useState(false)
  return (
    <>
      <Button size="xs" variant="outline" onClick={() => setOpen(true)}>Clear junk</Button>
      <Dialog open={open} onOpenChange={setOpen}>
        <DialogContent className="flex max-h-[85vh] flex-col sm:max-w-xl">
          <DialogTitle>Clear junk</DialogTitle>
          <JunkList close={() => setOpen(false)} />
        </DialogContent>
      </Dialog>
    </>
  )
}

const reason = (error: Error) => (error instanceof ApiError && error.message ? error.message : "Couldn't reach the engine")

// Mounted only while the dialog is open: each opening asks Gmail again, with everything ticked.
function JunkList({ close }: { close: () => void }) {
  const { client } = useAuth()
  const online = useOnline()
  const [unticked, setUnticked] = useState<ReadonlySet<string>>(new Set())
  const list = useQuery({
    queryKey: keys.junk,
    queryFn: () => unwrap(client.GET("/api/emails/junk")),
    // each try is a Gmail sign-in, and nothing may change the list under the owner's ticks
    staleTime: "static", gcTime: 0, retry: false,
    networkMode: "always", // offline it fails and says so, instead of waiting
  })
  const shown = useRef(true)
  useEffect(() => {
    shown.current = true
    return () => { shown.current = false }
  }, [])
  const archive = useMutation({
    mutationFn: (message_ids: string[]) => unwrap(client.POST("/api/emails/archive", { body: { message_ids } })),
    networkMode: "always", // a paused request would be sent later, after the owner had cancelled
    onSuccess: ({ archived, kept }) => {
      if (kept > 0) toast(`Archived ${archived}. ${kept} stayed in your inbox.`, "alert")
      else toast(`Archived ${archived}`)
    },
    onError: (error) => { if (!shown.current) toast(reason(error), "alert") },
  })
  const items = list.data?.items ?? []
  const ticked = items.map((mail) => mail.message_id).filter((id) => !unticked.has(id))
  const error = archive.error ?? list.error
  const now = new Date()

  function toggle(id: string) {
    setUnticked((current) => {
      const next = new Set(current)
      if (!next.delete(id)) next.add(id)
      return next
    })
  }

  return (
    <>
      <DialogDescription>
        {list.data
          ? items.length > 0
            ? `${items.length} newsletters and social emails in your inbox. They stay in All Mail, under their Jarvis label.`
            : "No junk in your inbox."
          : !list.isError && "Asking Gmail…"}
      </DialogDescription>
      {list.data?.truncated && <p className="text-xs text-mist-2">Showing the newest 200.</p>}
      {items.length > 0 && (
        <ul className="min-h-0 overflow-y-auto">
          {items.map((mail) => (
            <li key={mail.message_id} className="border-t border-line">
              <label className="flex items-center gap-3 px-2 py-2 text-mist-2 has-checked:bg-hover has-checked:text-mist">
                <input type="checkbox" checked={!unticked.has(mail.message_id)} onChange={() => toggle(mail.message_id)} disabled={archive.isPending}
                       aria-label={mail.subject} aria-describedby={`junk-from-${mail.message_id}`}
                       className="lamp-focus size-4 shrink-0 accent-mist" />
                <span id={`junk-from-${mail.message_id}`} className="w-32 shrink-0 truncate" title={mail.sender_name}>{mail.sender_name}</span>
                <span className="min-w-0 flex-1 truncate" title={mail.subject}>{mail.subject}</span>
                <span className="shrink-0 text-xs text-mist-2">{dayGroup(mail.received_at, now)}</span>
              </label>
            </li>
          ))}
        </ul>
      )}
      {error && (
        <p role="alert" data-severity="alert" className="flex items-center gap-1.5 text-alert">
          <TriangleAlert className="size-4 shrink-0" aria-hidden />
          {reason(error)}
        </p>
      )}
      <div className="flex justify-end gap-2">
        <Button variant="outline" onClick={close}>Cancel</Button>
        {items.length > 0 && (
          <Button disabled={ticked.length === 0 || archive.isPending || !online} onClick={() => archive.mutate(ticked, { onSuccess: close })}>
            {archive.isPending ? "Archiving…" : `Archive ${ticked.length}`}
          </Button>
        )}
      </div>
    </>
  )
}
