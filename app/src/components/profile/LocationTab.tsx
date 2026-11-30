import { useEffect, useMemo, useRef, useState } from "react"
import { BOOST, LEVEL_LABELS, OUTSIDE_HOME, nearest } from "@/lib/levels"
import { foldText, loadPlaces, placeLabel, searchIndex, type Index, type Place } from "@/lib/search"
import { Button } from "@/components/ui/button"
import { Field, type TabProps } from "./AboutTab"
import { HomeChip } from "./HomeChip"
import { Pills } from "./Pills"
import { SearchList, type Suggestion } from "./SearchList"

const OUTSIDE = [{ value: 0, label: "Don't mind" }, { value: -30, label: "Prefer home" }, { value: -100, label: "Home only" }]
const REMOTE = [{ value: "anywhere", label: "Anywhere" }, { value: "home_countries", label: "Only in my home countries" }, { value: "no", label: "No" }]

/** Place + level + Add. A level must be chosen first; the place's other spellings come along as "also matches". */
function AddHome({ form, update, disabled }: TabProps) {
  const [index, setIndex] = useState<Index<Place>>()
  const [picked, setPicked] = useState<Place>()
  const [level, setLevel] = useState(0) // 0 = none chosen yet
  const found = useRef(new Map<string, Place>())
  useEffect(() => {
    let live = true
    loadPlaces().then((i) => { if (live) setIndex(i) })
    return () => { live = false }
  }, [])
  const countries = useMemo(
    () => new Map((index ?? []).filter((r) => r.item.a === "country").map((r) => [r.item.c, r.item.n] as [string, string])),
    [index],
  )
  const label = (p: Place) => placeLabel(p, countries)
  const suggest = (q: string): Suggestion[] => {
    if (!index) return []
    return searchIndex(index, q).map((p) => {
      found.current.set(label(p), p)
      return { value: label(p), label: label(p) }
    })
  }
  // A place is blocked when its name equals a home, one of a home's spellings (a migrated "HCMC" is "Ho Chi Minh City"),
  // or a keyword (the engine refuses both): find its rows by searching for those names
  const taken = [...form.homes.flatMap((h) => [h.name, ...(form.aliases[h.name] ?? [])]), ...form.keywords.map((k) => k.word)]
  const takenKey = taken.join("\u0000")
  const chosen = useMemo(() => {
    if (!index) return []
    const names = new Set(taken.map(foldText))
    return taken.flatMap((n) => searchIndex(index, n, 50).filter((p) => names.has(foldText(p.n))).map(label))
  }, [index, takenKey, countries])

  const add = () => {
    if (!picked || !level) return
    update((f) => {
      const same = (n: string) => foldText(n) === foldText(picked.n)
      if (f.homes.some((h) => same(h.name) || (f.aliases[h.name] ?? []).some(same)) || f.keywords.some((k) => same(k.word))) return f
      const own = f.aliases[picked.n] ?? []
      const merged = [...own, ...(picked.alt ?? []).filter((a) => !own.includes(a))]
      return {
        ...f, homes: [...f.homes, { name: picked.n, country: picked.c, area: picked.a, weight: level }],
        aliases: merged.length ? { ...f.aliases, [picked.n]: merged } : f.aliases,
      }
    })
    setPicked(undefined)
    setLevel(0)
  }
  return (
    <Field title="Add a home">
      <SearchList label="Home" placeholder="Search a city, region or country" disabled={disabled} suggest={suggest} chosen={chosen}
        onPick={(s) => {
          const place = found.current.get(s.value)
          if (place && !taken.some((n) => foldText(n) === foldText(place.n))) setPicked(place)
        }} />
      {!index && <p className="text-sm text-muted-foreground">Loading places…</p>}
      {picked && (
        <div className="flex flex-wrap items-center gap-2">
          <span className="text-sm">{label(picked)}</span>
          <Pills<number> options={BOOST.map((v, i) => ({ value: v, label: LEVEL_LABELS[i] }))} value={level} disabled={disabled} onChange={setLevel} />
          <Button type="button" size="sm" disabled={disabled || !level} onClick={add}>Add</Button>
        </div>
      )}
    </Field>
  )
}

export function LocationTab(props: TabProps) {
  const { form, update, disabled } = props
  return (
    <div className="flex flex-col gap-5">
      <Field title="Homes">
        <div className="flex flex-wrap gap-1.5">
          {form.homes.map((h, i) => (
            <HomeChip key={h.name} home={h} main={i === 0} disabled={disabled} aliases={form.aliases[h.name] ?? []}
              onChange={(weight) => update((f) => ({ ...f, homes: f.homes.map((x) => (x.name === h.name ? { ...x, weight } : x)) }))}
              onAliases={(list) => update((f) => ({ ...f, aliases: { ...f.aliases, [h.name]: list } }))}
              onMakeMain={() => update((f) => ({ ...f, homes: [f.homes.find((x) => x.name === h.name) ?? h, ...f.homes.filter((x) => x.name !== h.name)] }))}
              onRemove={() => update((f) => {
                const { [h.name]: _gone, ...rest } = f.aliases
                return { ...f, homes: f.homes.filter((x) => x.name !== h.name), aliases: rest }
              })} />
          ))}
        </div>
      </Field>
      <AddHome {...props} />
      <Field title="Outside home" group>
        {/* An odd stored value shows as its nearest pill and stays as it is until a pill is clicked. */}
        <Pills options={OUTSIDE} value={nearest(form.outside_home, OUTSIDE_HOME)} disabled={disabled}
          onChange={(outside_home) => update((f) => ({ ...f, outside_home }))} />
      </Field>
      <Field title="Remote" group>
        <Pills options={REMOTE} value={form.remote_ok} disabled={disabled}
          onChange={(remote_ok) => update((f) => ({ ...f, remote_ok }))} />
      </Field>
      <p className="text-xs text-muted-foreground">
        Places: <a href="https://www.geonames.org" target="_blank" rel="noreferrer" className="underline">GeoNames</a> (CC-BY 4.0)
      </p>
    </div>
  )
}
