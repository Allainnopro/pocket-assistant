import { useQuery, useQueryClient } from "@tanstack/react-query"
import { useCallback, useEffect, useRef, useState } from "react"
import type { components } from "./schema"
import { useAuth } from "./auth"
import { ApiError, unwrap } from "./client"
import { keys } from "./keys"
import { useOnline } from "./online"

export type ProfileFormData = components["schemas"]["ProfileForm"]
/** "pending": an edit is waiting for its save (debounce, or offline). The UI may show it as "Saving…" or nothing, never "Saved ✓". */
export type SaveStatus = "idle" | "pending" | "saving" | "saved" | { error: string }

export const SAVE_DELAY_MS = 1000

/** The profile form's state. Edits show at once and are saved ~1 s after the last one: one request at a time,
 * and edits made during a save get a follow-up save (newest wins). While edits are unsaved, a refetch
 * (another device saved) doesn't replace them. Values we don't touch go back to the engine unchanged. */
export function useProfileForm() {
  const { client } = useAuth()
  const online = useOnline()
  const queryClient = useQueryClient()
  const query = useQuery({ queryKey: keys.profile, queryFn: () => unwrap(client.GET("/api/profile")) })
  // An edit left unsaved when the screen closed (engine offline) was parked in the cache: pick it up again.
  const [draft] = useState(() => queryClient.getQueryData<ProfileFormData>(keys.profileDraft))
  const [local, setLocal] = useState(draft) // the owner's edits until the engine acknowledges them
  const [status, setStatus] = useState<SaveStatus>(draft ? "pending" : "idle")
  const latest = useRef(draft)
  const dirty = useRef(draft !== undefined)
  const flight = useRef<Promise<void>>(undefined)
  const timer = useRef<ReturnType<typeof setTimeout>>(undefined)
  const onlineRef = useRef(online)
  onlineRef.current = online

  const run = async () => {
    try {
      while (dirty.current) {
        dirty.current = false
        setStatus("saving")
        // eslint-disable-next-line @typescript-eslint/no-unused-vars
        const { all_kinds, ...body } = latest.current!
        try {
          queryClient.setQueryData(keys.profile, await unwrap(client.PUT("/api/profile", { body })))
          void queryClient.invalidateQueries({ queryKey: keys.profileText }) // a clean raw box shows the new file
        } catch (error) {
          // Unreachable: still unsaved, so a flush or reconnect tries again. Refused: resending the same
          // values would be refused again, so only the next edit sends them (they stay on screen).
          if (!(error instanceof ApiError && [400, 413, 422].includes(error.status))) dirty.current = true
          setStatus({ error: (error instanceof ApiError && error.message) || "Couldn't reach the engine" })
          return
        }
        if (!dirty.current) {
          latest.current = undefined
          queryClient.removeQueries({ queryKey: keys.profileDraft })
          setLocal(undefined)
          setStatus("saved")
        }
      }
    } finally {
      flight.current = undefined
    }
  }

  /** Saves pending edits now; resolves when nothing is pending (or a save was refused). */
  const flush = (): Promise<void> => {
    clearTimeout(timer.current)
    if (flight.current) return flight.current // run() loops until nothing is pending
    if (!dirty.current || !onlineRef.current) return Promise.resolve()
    return (flight.current = run())
  }
  const flushRef = useRef(flush)
  flushRef.current = flush
  useEffect(() => () => {
    void flushRef.current() // leaving the screen must not lose edits
    // Offline, that flush sends nothing: park the edit so the next mount resends it (a page reload loses it).
    if (dirty.current && latest.current) {
      queryClient.setQueryDefaults(keys.profileDraft, { gcTime: Infinity }) // no observer holds it, so it must not expire
      queryClient.setQueryData(keys.profileDraft, latest.current)
    }
  }, [queryClient])
  useEffect(() => { if (online && dirty.current) void flushRef.current() }, [online]) // resend what waited for the engine

  const update = useCallback((change: (f: ProfileFormData) => ProfileFormData) => {
    const base = latest.current ?? queryClient.getQueryData<ProfileFormData>(keys.profile)
    if (!onlineRef.current || !base) return
    latest.current = change(base)
    dirty.current = true
    setStatus("pending")
    setLocal(latest.current)
    clearTimeout(timer.current)
    timer.current = setTimeout(() => void flushRef.current(), SAVE_DELAY_MS)
  }, [queryClient])

  /** Forgets unsaved edits (a raw save replaced the whole file): the form shows the engine's values again. */
  const discard = useCallback(() => {
    clearTimeout(timer.current)
    latest.current = undefined
    dirty.current = false
    queryClient.removeQueries({ queryKey: keys.profileDraft })
    setLocal(undefined)
    setStatus("idle")
  }, [queryClient])

  const stableFlush = useCallback(() => flushRef.current(), [])
  return { form: local ?? query.data, error: query.error?.message, status, update, flush: stableFlush, discard, disabled: !online }
}
