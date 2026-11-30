import { useEffect, useRef, useState } from "react"
import { BOOST, LEVEL_LABELS, nearest } from "@/lib/levels"
import type { ProfileFormData } from "@/api/useProfileForm"
import { Button } from "@/components/ui/button"
import { Pills } from "./Pills"
import { TagInput } from "./TagInput"

type Props = {
  home: ProfileFormData["homes"][number]; main: boolean; aliases: string[]; disabled: boolean
  onChange: (weight: number) => void; onAliases: (aliases: string[]) => void; onMakeMain: () => void; onRemove: () => void
}

/** A home chip; clicking it opens a panel under it to change level, spellings, make it main, or remove it. */
export function HomeChip({ home, main, aliases, disabled, onChange, onAliases, onMakeMain, onRemove }: Props) {
  const [open, setOpen] = useState(false)
  const root = useRef<HTMLSpanElement>(null)
  const chip = useRef<HTMLButtonElement>(null)
  const close = () => { setOpen(false); chip.current?.focus() }

  useEffect(() => {
    if (!open) return
    root.current?.querySelector<HTMLElement>("[data-popover] button")?.focus()
    const outside = (e: MouseEvent) => { if (!root.current?.contains(e.target as Node)) close() }
    document.addEventListener("mousedown", outside)
    return () => document.removeEventListener("mousedown", outside)
  }, [open])

  const level = nearest(home.weight, BOOST)
  return (
    <span ref={root} className="relative inline-flex items-center gap-1.5" onKeyDown={(e) => { if (open && e.key === "Escape") close() }}>
      <Button ref={chip} type="button" size="sm" variant="outline" disabled={disabled} aria-expanded={open}
        className="border-primary bg-primary/10 text-foreground" onClick={() => setOpen((o) => !o)}>
        {home.name} · {LEVEL_LABELS[BOOST.indexOf(level)]}{main && " · Main"}
      </Button>
      {!home.country && <span className="text-xs text-destructive">Pick this place again</span>}
      {open && (
        <div data-popover role="dialog" aria-label={`${home.name} options`}
          className="absolute top-full left-0 z-10 mt-1 flex w-64 flex-col gap-3 rounded-lg border bg-popover p-3 shadow-md">
          {/* An off-scale weight shows as its nearest pill and stays as it is until a pill is clicked. */}
          <Pills options={BOOST.map((v, i) => ({ value: v, label: LEVEL_LABELS[i] }))} value={level} disabled={disabled} onChange={onChange} />
          <TagInput label="Also matches" placeholder="Another spelling, press Enter" values={aliases} disabled={disabled} onChange={onAliases} />
          {!main && <Button type="button" variant="outline" size="sm" disabled={disabled} onClick={onMakeMain}>Make main</Button>}
          <Button type="button" variant="outline" size="sm" disabled={disabled} onClick={onRemove}>Remove home</Button>
        </div>
      )}
    </span>
  )
}
