import { useId, useState } from "react"
import type { ProfileFormData } from "@/api/useProfileForm"
import { KINDS, kindOf } from "@/lib/kinds"
import interestFields from "@/data/interests.json"
import levelList from "@/data/levels.json"
import { foldText, makeIndex, searchIndex } from "@/lib/search"
import { SearchList, type Suggestion } from "./SearchList"
import { ToggleButton } from "./Pills"
import { Chips } from "./TagInput"

export type TabProps = { form: ProfileFormData; update: (change: (f: ProfileFormData) => ProfileFormData) => void; disabled: boolean }

const levelIndex = makeIndex(levelList.map((l) => ({ item: l, keys: [l] })))
const interestIndex = makeIndex(interestFields.flatMap((f) => f.items.map((i) => ({ item: { value: i, label: i, group: f.field }, keys: [i] }))))
const suggestInterests = (q: string) => searchIndex(interestIndex, q)
const suggestLevels = (q: string): Suggestion[] => searchIndex(levelIndex, q).map((l) => ({ value: l, label: l }))
const kindIndex = makeIndex(Object.entries(KINDS).map(([k, { label }]) => ({ item: { value: k, label }, keys: [label] })))

/** A heading and its controls. `group` (for a row of pills) lets a screen reader name the buttons by the heading. */
export function Field({ title, group, children }: { title: React.ReactNode; group?: boolean; children: React.ReactNode }) {
  const id = useId()
  return (
    <div role={group ? "group" : undefined} aria-labelledby={group ? id : undefined} className="flex flex-col gap-1.5">
      <h3 id={id} className="text-sm font-medium">{title}</h3>{children}
    </div>
  )
}

export function AboutTab({ form, update, disabled }: TabProps) {
  const [browsing, setBrowsing] = useState(false)
  const has = (list: string[], v: string) => list.some((x) => foldText(x) === foldText(v))
  const toggleInterest = (v: string) =>
    update((f) => ({ ...f, interests: has(f.interests, v) ? f.interests.filter((x) => foldText(x) !== foldText(v)) : [...f.interests, v] }))
  // Only kinds this engine knows can be offered; the list is capped by searchIndex
  const suggestKinds = (q: string) => searchIndex(kindIndex, q).filter((k) => form.all_kinds.includes(k.value))
  return (
    <div className="flex flex-col gap-5">
      <Field title="Levels">
        {/* An old value like "fresher" stays as its own chip. The engine needs at least one level, so the last one cannot be removed. */}
        <Chips values={form.levels} disabled={disabled || form.levels.length <= 1} onChange={(levels) => update((f) => ({ ...f, levels }))} />
        <SearchList label="Levels" placeholder="Search a level, or type your own" disabled={disabled} allowFree suggest={suggestLevels} chosen={form.levels}
          onPick={(s) => update((f) => ({ ...f, levels: [...f.levels, s.value] }))} />
      </Field>
      <Field title="Interests">
        <Chips values={form.interests} disabled={disabled} onChange={(interests) => update((f) => ({ ...f, interests }))} />
        <SearchList label="Interests" placeholder="Search an interest, or type your own" disabled={disabled} allowFree suggest={suggestInterests} chosen={form.interests}
          onPick={(s) => toggleInterest(s.value)} />
        <ToggleButton selected={browsing} className="self-start" onClick={() => setBrowsing((b) => !b)}>Browse</ToggleButton>
        {browsing && (
          <div className="flex max-h-72 flex-col gap-3 overflow-y-auto rounded-lg border p-3">
            {interestFields.map((f) => (
              <div key={f.field} role="group" aria-label={f.field} className="flex flex-col gap-1.5">
                <h4 className="text-xs font-medium text-muted-foreground">{f.field}</h4>
                <div className="flex flex-wrap gap-1.5">
                  {f.items.map((i) => (
                    <ToggleButton key={i} selected={has(form.interests, i)} disabled={disabled} onClick={() => toggleInterest(i)}>{i}</ToggleButton>
                  ))}
                </div>
              </div>
            ))}
          </div>
        )}
      </Field>
      <Field title="Show me">
        <Chips values={form.open_to} disabled={disabled} onChange={(open_to) => update((f) => ({ ...f, open_to }))}
          label={(k) => KINDS[kindOf(k)].label} Icon={(k) => KINDS[kindOf(k)].Icon} />
        <SearchList label="Show me" placeholder="Search a format" disabled={disabled} suggest={suggestKinds} chosen={form.open_to}
          onPick={(s) => update((f) => ({ ...f, open_to: [...f.open_to, s.value] }))} />
      </Field>
    </div>
  )
}
