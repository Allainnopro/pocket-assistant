import { useState } from "react"
import { OUTSIDE_HOME, nearest } from "@/lib/levels"
import { Input } from "@/components/ui/input"
import { Field, type TabProps } from "./AboutTab"
import { Pills } from "./Pills"
import { TagInput } from "./TagInput"

const OUTSIDE = [{ value: 0, label: "Don't mind" }, { value: -30, label: "Prefer home" }, { value: -100, label: "Home only" }]
const REMOTE = [{ value: "anywhere", label: "Anywhere" }, { value: "vietnam", label: "Vietnam only" }, { value: "no", label: "No remote" }]

export function LocationTab({ form, update, disabled }: TabProps) {
  // The home being typed. It applies on blur or Enter, so a half-typed name never renames or saves.
  const [text, setText] = useState<string>()
  const rename = () => {
    const home = text?.trim()
    setText(undefined)
    if (home === undefined || home === form.home) return
    update((f) => {
      // A home that is also a keyword keeps its spellings there; otherwise they move with the name.
      if (f.keywords.some((k) => k.word === f.home)) return { ...f, home }
      const { [f.home]: carried = [], ...rest } = f.aliases
      const own = rest[home] ?? []
      const merged = [...own, ...carried.filter((a) => !own.includes(a))]
      return { ...f, home, aliases: merged.length ? { ...rest, [home]: merged } : rest }
    })
  }
  const spellings = (list: string[]) => update((f) => ({ ...f, aliases: { ...f.aliases, [f.home]: list } }))
  return (
    <div className="flex flex-col gap-5">
      <Field title="Home">
        <Input aria-label="Home" value={text ?? form.home} disabled={disabled} onChange={(e) => setText(e.target.value)}
          onBlur={rename} onKeyDown={(e) => { if (e.key === "Enter" && !e.nativeEvent.isComposing) rename() }} />
      </Field>
      <Field title="Also matches">
        <TagInput label="Also matches" placeholder="Another spelling, press Enter" values={form.aliases[form.home] ?? []}
          disabled={disabled || !form.home} onChange={spellings} />
      </Field>
      <Field title="Outside home" group>
        {/* An odd stored value shows as its nearest pill and stays as it is until a pill is clicked. */}
        <Pills options={OUTSIDE} value={nearest(form.outside_home, OUTSIDE_HOME)} disabled={disabled}
          onChange={(outside_home) => update((f) => ({ ...f, outside_home }))} />
      </Field>
      <Field title="Remote" group>
        <Pills options={REMOTE} value={form.remote_ok} disabled={disabled}
          onChange={(remote_ok) => update((f) => ({ ...f, remote_ok }))} />
      </Field>
    </div>
  )
}
