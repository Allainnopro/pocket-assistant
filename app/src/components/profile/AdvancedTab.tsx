import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { useEffect, useState } from "react"
import { useAuth } from "@/api/auth"
import { ApiError, unwrap } from "@/api/client"
import { keys } from "@/api/keys"
import { useOnline } from "@/api/online"
import { toast } from "@/components/Toast"
import { Button } from "@/components/ui/button"
import { Textarea } from "@/components/ui/textarea"
import { Field, type TabProps } from "./AboutTab"
import { ToggleButton } from "./Pills"
import { TagInput } from "./TagInput"

/** The whole profile.toml as text: the escape hatch for anything the form doesn't cover.
 * `onSaved` runs after a save (it replaced the whole file); `onDirty` reports unsaved text. */
export function RawEditor({ onSaved, onDirty }: { onSaved?: () => void; onDirty?: (dirty: boolean) => void }) {
  const { client } = useAuth()
  const online = useOnline()
  const queryClient = useQueryClient()
  const profileText = useQuery({ queryKey: keys.profileText, queryFn: () => unwrap(client.GET("/api/profile/text")) })
  // The user's unsaved text, if any. While it's undefined the box shows the engine's text, so a
  // `profile_changed` refetch replaces it; once the user types, their text stays until saved.
  const [edit, setEdit] = useState<string>()
  const [saveError, setSaveError] = useState<string>()
  const save = useMutation({
    mutationFn: (text: string) => unwrap(client.PUT("/api/profile/text", { body: { text } })),
    onSuccess: ({ text }) => {
      queryClient.setQueryData(keys.profileText, { text })
      setEdit(undefined)
      setSaveError(undefined)
      onSaved?.()
      void queryClient.invalidateQueries({ queryKey: keys.profile }) // a broken file's form can load now
      toast("Saved. Rankings update within 30 seconds.")
    },
    onError: (error) => {
      const tooBig = error instanceof ApiError && error.status === 413
      setSaveError(tooBig ? "profile.toml can be at most 64 KB." : (error instanceof ApiError && error.message) || "Couldn't save. Try again.")
    },
  })
  // No profile.toml yet: start from an empty box so the owner can write one.
  const missing = profileText.error instanceof ApiError && profileText.error.status === 404
  const saved = profileText.data?.text ?? (missing ? "" : undefined)
  const dirty = edit !== undefined && edit !== saved
  useEffect(() => onDirty?.(dirty), [dirty, onDirty])
  if (saved === undefined) return profileText.isError ? <p className="pt-3 text-xs text-alert">Couldn't load profile.toml.</p> : null
  return (
    <div className="flex flex-col gap-2">
      <label htmlFor="profile-toml" className="text-sm text-mist-2">profile.toml</label>
      <Textarea id="profile-toml" className="min-h-48 font-mono text-xs text-mist" spellCheck={false}
                value={edit ?? saved}
                onChange={(e) => { setEdit(e.target.value === saved ? undefined : e.target.value); setSaveError(undefined) }} />
      {saveError && <p role="alert" className="text-xs break-words text-alert">{saveError}</p>}
      <Button size="sm" className="self-end" disabled={!dirty || save.isPending || !online}
              onClick={() => save.mutate(edit!)}>Save</Button>
    </div>
  )
}

export function AdvancedTab({ form, update, disabled: offline, discard }: TabProps & { discard: () => void }) {
  // A form save while raw text is unsaved would be lost by the raw Save, so the filters wait for it.
  const [rawDirty, setRawDirty] = useState(false)
  const disabled = offline || rawDirty
  return (
    <div className="flex flex-col gap-5">
      {rawDirty && <p className="text-xs text-mist-2">Save or undo the raw edit first</p>}
      <Field title="Blocked sender domains">
        <TagInput label="Blocked sender domains" placeholder="Add a domain, press Enter" values={form.filter.drop_sender_domains} disabled={disabled}
          onChange={(drop_sender_domains) => update((f) => ({ ...f, filter: { ...f.filter, drop_sender_domains } }))} />
      </Field>
      <Field title="Subject phrases to skip">
        <TagInput label="Subject phrases to skip" placeholder="Add a phrase, press Enter" values={form.filter.drop_subject_patterns} disabled={disabled}
          onChange={(drop_subject_patterns) => update((f) => ({ ...f, filter: { ...f.filter, drop_subject_patterns } }))} />
      </Field>
      <ToggleButton selected={form.filter.drop_promotions} disabled={disabled} className="self-start"
        onClick={() => update((f) => ({ ...f, filter: { ...f.filter, drop_promotions: !f.filter.drop_promotions } }))}>
        Skip Gmail's Promotions tab
      </ToggleButton>
      <RawEditor onSaved={discard} onDirty={setRawDirty} />
    </div>
  )
}
