import { useState } from "react"
import { foldText } from "@/lib/search"
import { BOOST, LEVEL_LABELS, PENALTY } from "@/lib/levels"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { Tooltip, TooltipContent, TooltipProvider, TooltipTrigger } from "@/components/ui/tooltip"
import { Field, type TabProps } from "./AboutTab"
import { KeywordChip } from "./KeywordChip"
import { Pills } from "./Pills"

const KIND_OPTIONS = [{ value: 1, label: "Boost" }, { value: -1, label: "Penalty" }]
const HELP = {
  Boost: "Type words you want ranked higher, like a skill or a city. Opportunities that mention them move up: a little, some or a lot.",
  Penalty: "Type words you want ranked lower, like 'senior' or 'unpaid'. Opportunities that mention them move down.",
}

function Help({ name }: { name: keyof typeof HELP }) {
  return (
    <TooltipProvider>
      <Tooltip>
        <TooltipTrigger asChild>
          <button type="button" aria-label={`What is ${name}?`}
            className="inline-flex size-4 items-center justify-center rounded-full border text-xs text-muted-foreground">?</button>
        </TooltipTrigger>
        <TooltipContent>{HELP[name]}</TooltipContent>
      </Tooltip>
    </TooltipProvider>
  )
}

/** Word + kind + level + Add. Returns nothing; the word box clears once the word is added. */
function AddKeyword({ form, update, disabled }: TabProps) {
  const [word, setWord] = useState("")
  const [sign, setSign] = useState(1)
  const [step, setStep] = useState(1)
  const [error, setError] = useState("")
  const text = word.trim()
  const isHome = !!text && form.homes.some((h) => foldText(h.name) === foldText(text))
  const add = () => {
    if (!text || isHome) return
    if (form.keywords.some((k) => k.word.toLowerCase() === text.toLowerCase())) return setError(`${text} is already a keyword`)
    setError("")
    update((f) => ({ ...f, keywords: [...f.keywords, { word: text, weight: (sign === 1 ? BOOST : PENALTY)[step] }] }))
    setWord("")
  }
  return (
    <Field title="Add a keyword">
      <div className="flex flex-wrap items-center gap-2">
        <Input aria-label="New keyword" className="w-48" placeholder="A word, then pick a level" value={word} disabled={disabled}
          onChange={(e) => { setWord(e.target.value); setError("") }}
          onKeyDown={(e) => { if (e.key === "Enter" && !e.nativeEvent.isComposing) { e.preventDefault(); add() } }} />
        <Pills<number> options={KIND_OPTIONS} value={sign} disabled={disabled} onChange={setSign} />
        <Pills<number> options={LEVEL_LABELS.map((label, i) => ({ value: i, label }))} value={step} disabled={disabled} onChange={setStep} />
        <Button type="button" size="sm" disabled={disabled || !text || isHome} onClick={add}>Add</Button>
      </div>
      {isHome && <p role="alert" className="text-sm text-destructive">Already a home</p>}
      {error && <p role="alert" className="text-sm text-destructive">{error}</p>}
    </Field>
  )
}

function Cloud({ name, sign, form, update, disabled }: TabProps & { name: keyof typeof HELP; sign: 1 | -1 }) {
  const scale = sign === 1 ? BOOST : PENALTY
  const mine = form.keywords.filter((k) => (k.weight < 0 ? -1 : 1) === sign)
  return (
    <Field title={<span className="inline-flex items-center gap-1.5">{name} — show these {sign === 1 ? "higher" : "lower"}<Help name={name} /></span>}>
      <div className="flex flex-wrap gap-1.5">
        {mine.map((k) => (
          <KeywordChip key={k.word} word={k.word} weight={k.weight} scale={scale} disabled={disabled}
            aliases={form.aliases[k.word] ?? []}
            onWeight={(weight) => update((f) => ({ ...f, keywords: f.keywords.map((x) => (x.word === k.word ? { ...x, weight } : x)) }))}
            onAliases={(list) => update((f) => ({ ...f, aliases: { ...f.aliases, [k.word]: list } }))}
            onRemove={() => update((f) => {
              const { [k.word]: _gone, ...rest } = f.aliases
              return { ...f, keywords: f.keywords.filter((x) => x.word !== k.word), aliases: rest }
            })} />
        ))}
      </div>
    </Field>
  )
}

export function KeywordsTab(props: TabProps) {
  return (
    <div className="flex flex-col gap-5">
      <AddKeyword {...props} />
      <Cloud {...props} name="Boost" sign={1} />
      <Cloud {...props} name="Penalty" sign={-1} />
    </div>
  )
}
