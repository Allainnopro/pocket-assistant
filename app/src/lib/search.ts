/** Accent-blind offline search over bundled lists (levels, interests, places). */

export type Place = { n: string; c: string; r?: string; a: "city" | "region" | "country"; p: number; alt?: string[] }
export type Entry<T> = { item: T; keys: string[] }
type Row<T> = { item: T; rank: number; keys: { words: string[]; length: number }[] }
export type Index<T> = Row<T>[]

/** Same folding as the engine's textnorm.fold: no accents, lowercase, đ -> d. */
export function foldText(s: string): string {
  return s
    .normalize("NFKC")
    .replace(/[Đđ]/g, "d")
    .normalize("NFD")
    .replace(/\p{M}/gu, "")
    .toLowerCase()
}

export function makeIndex<T>(entries: Entry<T>[], rank: (t: T) => number = () => 0): Index<T> {
  return entries.map(({ item, keys }) => ({
    item,
    rank: rank(item),
    keys: keys.map((k) => {
      const folded = foldText(k)
      return { words: folded.split(/\s+/).filter(Boolean), length: folded.length }
    }),
  }))
}

/** Every query word must start a word of one key. Best rank first, then the shorter matching key. */
export function searchIndex<T>(index: Index<T>, query: string, limit = 8): T[] {
  const q = foldText(query).split(/\s+/).filter(Boolean)
  if (q.length === 0) return []
  const hits: { row: Row<T>; length: number }[] = []
  for (const row of index) {
    let best = Infinity
    for (const key of row.keys) {
      if (key.length < best && q.every((w) => key.words.some((kw) => kw.startsWith(w)))) best = key.length
    }
    if (best < Infinity) hits.push({ row, length: best })
  }
  hits.sort((a, b) => b.row.rank - a.row.rank || a.length - b.length)
  return hits.slice(0, limit).map((h) => h.row.item)
}

let placesIndex: Promise<Index<Place>> | undefined

/** The places list is large: load it on first use, build the index once. */
export function loadPlaces(): Promise<Index<Place>> {
  placesIndex ??= import("@/data/places.json").then((m) =>
    makeIndex(
      (m.default as unknown as Place[]).map((p) => ({ item: p, keys: [p.n, ...(p.alt ?? [])] })),
      // A region's population is the sum of its cities, so halve it: Ho Chi Minh City beats its province.
      (p) => (p.a === "region" ? p.p / 2 : p.p + (p.a === "city" ? 0.5 : 0)),
    ),
  )
  return placesIndex
}

/** "City, Region, Country"; a repeated name ("Hanoi, Hanoi") is shown once. */
export function placeLabel(p: Place, countries: Map<string, string>): string {
  const parts = [p.n, p.a === "city" ? p.r : undefined, p.a === "country" ? undefined : countries.get(p.c)]
  return parts.filter((s): s is string => !!s).filter((s, i, all) => s !== all[i - 1]).join(", ")
}
