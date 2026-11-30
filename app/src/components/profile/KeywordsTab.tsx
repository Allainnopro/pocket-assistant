import { useState } from "react"
import { BOOST, PENALTY } from "@/lib/levels"
import { Input } from "@/components/ui/input"
import { Field, type TabProps } from "./AboutTab"
import { KeywordChip } from "./KeywordChip"

function Cloud({ title, noun, sign, scale, form, update, disabled }: TabProps & {
  title: string; noun: string; sign: 1 | -1; scale: number[]
}) {
  const [error, setError] = useState("")
  const mine = form.keywords.filter((k) => (k.weight < 0 ? -1 : 1) === sign)
  // Returns true when the word was added, so the caller knows to clear the box.
  const add = (text: string) => {
    const word = text.trim()
    if (!word) return true
    if (form.keywords.some((k) => k.word.toLowerCase() === word.toLowerCase())) {
      setError(`${word} is already a keyword`)
      return false
    }
    setError("")
    update((f) => ({ ...f, keywords: [...f.keywords, { word, weight: scale[1] }] }))
    return true
  }
  return (
    <Field title={title}>
      <Input aria-label={`Add ${noun} keyword`} placeholder="Add a keyword, press Enter" disabled={disabled}
        onChange={() => setError("")}
        onKeyDown={(e) => {
          if (e.key !== "Enter" || e.nativeEvent.isComposing) return
          e.preventDefault()
          if (add(e.currentTarget.value)) e.currentTarget.value = ""
        }} />
      {error && <p role="alert" className="text-sm text-destructive">{error}</p>}
      <div className="flex flex-wrap gap-1.5">
        {mine.map((k) => (
          <KeywordChip key={k.word} word={k.word} weight={k.weight} scale={scale} disabled={disabled}
            aliases={form.aliases[k.word] ?? []}
            onWeight={(weight) => update((f) => ({ ...f, keywords: f.keywords.map((x) => (x.word === k.word ? { ...x, weight } : x)) }))}
            onAliases={(list) => update((f) => ({ ...f, aliases: { ...f.aliases, [k.word]: list } }))}
            onRemove={() => update((f) => {
              const { [k.word]: _gone, ...rest } = f.aliases
              // The home city's spellings stay for the Location tab.
              return { ...f, keywords: f.keywords.filter((x) => x.word !== k.word), aliases: k.word === f.home ? f.aliases : rest }
            })} />
        ))}
      </div>
    </Field>
  )
}

export function KeywordsTab(props: TabProps) {
  return (
    <div className="flex flex-col gap-5">
      <Cloud {...props} title="Boost — show these higher" noun="boost" sign={1} scale={BOOST} />
      <Cloud {...props} title="Penalty — show these lower" noun="penalty" sign={-1} scale={PENALTY} />
    </div>
  )
}
