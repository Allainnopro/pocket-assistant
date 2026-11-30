import { useRef, useState } from "react"
import { Command, CommandGroup, CommandInput, CommandItem, CommandList } from "@/components/ui/command"
import { foldText } from "@/lib/search"

export type Suggestion = { value: string; label: string; group?: string }
type Props = {
  label: string
  placeholder?: string
  disabled: boolean
  suggest: (query: string) => Suggestion[]
  chosen: string[]
  onPick: (s: Suggestion) => void
  allowFree?: boolean
}

/** Search box with a pick list. Nothing is added unless a row is clicked or highlighted then Enter. */
export function SearchList({ label, placeholder, disabled, suggest, chosen, onPick, allowFree }: Props) {
  const [q, setQ] = useState("")
  const [active, setActive] = useState("")
  const moved = useRef(false)
  const taken = new Set(chosen.map(foldText))
  const text = q.trim()
  const rows = text ? suggest(text) : []
  const free = allowFree && text && !taken.has(foldText(text)) && !rows.some((r) => foldText(r.value) === foldText(text))
  // Arrow keys skip chosen rows: a chosen row must never look merely highlighted
  const open = [...rows.filter((r) => !taken.has(foldText(r.value))).map((r) => r.value), ...(free ? [`free:${text}`] : [])]
  const groups = [...new Set(rows.map((r) => r.group ?? ""))]

  const pick = (s: Suggestion) => {
    onPick(s)
    setQ("")
    setActive("")
    moved.current = false
  }
  const row = (s: Suggestion) => {
    const isChosen = taken.has(foldText(s.value))
    return (
      <CommandItem key={s.value} value={s.value} disabled={isChosen} data-chosen={isChosen} data-checked={isChosen}
        // Chosen rows stay clearly filled even though cmdk dims disabled items
        className={isChosen ? "bg-primary text-primary-foreground data-selected:bg-primary data-selected:text-primary-foreground data-[disabled=true]:opacity-80" : undefined}
        onSelect={() => pick(s)}>
        {s.label}
        {isChosen && <span className="sr-only">, already added</span>}
      </CommandItem>
    )
  }

  return (
    // cmdk auto-highlights the first row. We hide that until the user moves: bare Enter adds nothing, the first arrow lands on row one.
    <Command shouldFilter={false} label={label} value={active} onValueChange={setActive}
      onKeyDownCapture={(e) => {
        if (moved.current || e.nativeEvent.isComposing) return
        if (e.key === "Enter") e.stopPropagation()
        if (e.key === "ArrowDown" || e.key === "ArrowUp") {
          e.stopPropagation()
          e.preventDefault()
          moved.current = true
          setActive((e.key === "ArrowDown" ? open[0] : open[open.length - 1]) ?? "")
        }
      }}>
      <CommandInput aria-label={label} placeholder={placeholder} disabled={disabled} value={q} onValueChange={(v) => { setQ(v); setActive(""); moved.current = false }} />
      {(rows.length > 0 || free) && (
        // Hovering a row is a user-driven highlight too, so Enter then picks it
        <CommandList onPointerMoveCapture={() => { moved.current = true }}>
          {groups.map((g) => (
            <CommandGroup key={g} heading={g || undefined}>
              {rows.filter((r) => (r.group ?? "") === g).map(row)}
            </CommandGroup>
          ))}
          {free && (
            <CommandGroup>
              <CommandItem value={`free:${text}`} onSelect={() => pick({ value: text, label: text })}>Add "{text}"</CommandItem>
            </CommandGroup>
          )}
        </CommandList>
      )}
    </Command>
  )
}
