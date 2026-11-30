import { useState } from "react"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"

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
      <div className="flex flex-wrap gap-1.5">
        {values.map((v) => (
          <span key={v} className="inline-flex items-center gap-1 rounded-lg bg-secondary py-0.5 pr-0.5 pl-2 text-sm">
            {v}
            <Button type="button" variant="ghost" size="icon-xs" disabled={disabled} aria-label={`Remove ${v}`}
              onClick={() => onChange(values.filter((x) => x !== v))}>×</Button>
          </span>
        ))}
      </div>
    </div>
  )
}
