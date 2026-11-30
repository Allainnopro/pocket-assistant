import { cn } from "cn"
import { Button } from "@/components/ui/button"

type Option<T> = { value: T; label: string }
type Props<T> = { options: Option<T>[]; disabled: boolean } & (
  | { multiple?: false; value: T; onChange: (value: T) => void }
  | { multiple: true; value: T[]; onChange: (value: T[]) => void }
)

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
        <Button key={String(o.value)} type="button" size="sm" variant="outline" disabled={disabled}
          aria-pressed={selected(o.value)} onClick={() => pick(o.value)}
          className={cn(selected(o.value) && "border-primary bg-primary/10 text-foreground")}>
          {o.label}
        </Button>
      ))}
    </div>
  )
}
