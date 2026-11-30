import { useEffect, useRef, useState } from "react"
import { LEVEL_LABELS, nearest } from "@/lib/levels"
import { Button } from "@/components/ui/button"
import { Pills } from "./Pills"
import { TagInput } from "./TagInput"

type Props = {
  word: string; weight: number; scale: number[]; aliases: string[]; disabled: boolean
  onWeight: (weight: number) => void; onAliases: (aliases: string[]) => void; onRemove: () => void
}

/** A keyword chip; clicking it (or Enter/Space) opens a panel under it to change level, spellings, or remove it. */
export function KeywordChip({ word, weight, scale, aliases, disabled, onWeight, onAliases, onRemove }: Props) {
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

  const level = nearest(weight, scale)
  return (
    <span ref={root} className="relative inline-block" onKeyDown={(e) => { if (open && e.key === "Escape") close() }}>
      <Button ref={chip} type="button" size="sm" variant="outline" disabled={disabled} aria-expanded={open}
        data-kind={weight < 0 ? "penalty" : "boost"}
        className={weight < 0 ? "border-destructive bg-destructive/10 text-destructive" : "border-primary bg-primary/10 text-foreground"}
        onClick={() => setOpen((o) => !o)}>
        {word} · {LEVEL_LABELS[scale.indexOf(level)]}
      </Button>
      {open && (
        <div data-popover role="dialog" aria-label={`${word} options`}
          className="absolute top-full left-0 z-10 mt-1 flex w-64 flex-col gap-3 rounded-lg border bg-popover p-3 shadow-md">
          {/* An off-scale weight shows as its nearest pill and stays as it is until a pill is clicked. */}
          <Pills options={scale.map((v, i) => ({ value: v, label: LEVEL_LABELS[i] }))} value={level} disabled={disabled}
            onChange={onWeight} />
          <TagInput label="Also matches" placeholder="Another spelling, press Enter" values={aliases} disabled={disabled}
            onChange={onAliases} />
          <Button type="button" variant="outline" size="sm" disabled={disabled} onClick={onRemove}>Remove keyword</Button>
        </div>
      )}
    </span>
  )
}
