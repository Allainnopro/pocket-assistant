import { useState } from "react"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import type { LucideIcon } from "lucide-react"

/** Removable tags plus a box: Enter adds the trimmed text unless the same tag (any case) is already there. */
export function TagInput({ label, values, onChange, placeholder, disabled }: {
  label: string; values: string[]; onChange: (values: string[]) => void; placeholder?: string; disabled: boolean
}) {
  const [draft, setDraft] = useState("")
  const add = () => {
    const tag = draft.trim()
    if (tag && !values.some((v) => v.toLowerCase() === tag.toLowerCase())) onChange([...values, tag])
    setDraft("")
  }
  return (
    <div className="flex flex-col gap-2">
      <Input aria-label={label} value={draft} placeholder={placeholder} disabled={disabled}
        onChange={(e) => setDraft(e.target.value)}
        onKeyDown={(e) => { if (e.key === "Enter" && !e.nativeEvent.isComposing) { e.preventDefault(); add() } }} />
      <Chips values={values} disabled={disabled} onChange={onChange} />
    </div>
  )
}

/** Removable chips. `label` and `Icon` let a stored value show as something friendlier (a kind's name and icon). */
export function Chips({ values, onChange, disabled, label = (v) => v, Icon }: {
  values: string[]; onChange: (values: string[]) => void; disabled: boolean; label?: (v: string) => string; Icon?: (v: string) => LucideIcon
}) {
  if (values.length === 0) return null
  return (
    <div className="flex flex-wrap gap-1.5">
      {values.map((v) => {
        const I = Icon?.(v)
        return (
          <span key={v} className="inline-flex items-center gap-1 rounded-lg bg-secondary py-0.5 pr-0.5 pl-2 text-sm">
            {I && <I className="size-3.5" aria-hidden />}
            {label(v)}
            <Button type="button" variant="ghost" size="icon-xs" disabled={disabled} aria-label={`Remove ${label(v)}`}
              onClick={() => onChange(values.filter((x) => x !== v))}>×</Button>
          </span>
        )
      })}
    </div>
  )
}
