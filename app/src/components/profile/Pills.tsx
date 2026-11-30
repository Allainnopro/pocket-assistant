import { cn } from "cn"
import { Button } from "@/components/ui/button"

type Option<T> = { value: T; label: string }
type Props<T> = { options: Option<T>[]; disabled: boolean } & (
  | { multiple?: false; value: T; onChange: (value: T) => void }
  | { multiple: true; value: T[]; onChange: (value: T[]) => void }
)

/** An option button. Selected = filled with the accent; the fill survives `disabled` (offline), only dimmed. */
export function ToggleButton({ selected, className, ...props }: { selected: boolean } & Omit<React.ComponentProps<typeof Button>, "variant" | "size">) {
  return (
    // Selected uses the default variant: outline's dark:bg-input/30 would paint over the fill in the dark theme
    <Button type="button" size="sm" variant={selected ? "default" : "outline"} aria-pressed={selected} data-selected={selected} {...props}
      className={cn(selected
        ? "border border-primary font-medium disabled:opacity-80"
        : "text-muted-foreground", className)} />
  )
}

/** A row of toggle buttons: pick one, or any number with `multiple`. */
export function Pills<T extends string | number>(props: Props<T>) {
  const { options, disabled } = props
  const selected = (v: T) => (props.multiple ? props.value.includes(v) : props.value === v)
  const pick = (v: T) => {
    if (!props.multiple) return (props.onChange as (value: T) => void)(v)
    props.onChange(props.value.includes(v) ? props.value.filter((x) => x !== v) : [...props.value, v])
  }
  return (
    <div className="flex flex-wrap gap-1.5">
      {options.map((o) => (
        <ToggleButton key={String(o.value)} selected={selected(o.value)} disabled={disabled} onClick={() => pick(o.value)}>
          {o.label}
        </ToggleButton>
      ))}
    </div>
  )
}
