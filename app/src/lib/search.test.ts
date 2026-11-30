import { expect, test } from "vitest"
import { foldText, loadPlaces, makeIndex, placeLabel, searchIndex } from "./search"

test("foldText removes accents, case and đ", () => {
  expect(foldText("Đà Nẵng")).toBe("da nang")
  expect(foldText("SÀI GÒN")).toBe("sai gon")
})

test("foldText folds full-width letters like the engine", () => {
  expect(foldText("ＡＩ")).toBe("ai")
})

test("every query word must start a word of one key; empty query finds nothing", () => {
  const index = makeIndex([{ item: "a", keys: ["Ho Chi Minh City"] }, { item: "b", keys: ["Chicago"] }])
  expect(searchIndex(index, "chi min")).toEqual(["a"])
  expect(searchIndex(index, "chi")).toHaveLength(2)
  expect(searchIndex(index, "inh")).toEqual([])
  expect(searchIndex(index, "  ")).toEqual([])
})

test("ties go to rank, then to the shorter key; limit is respected", () => {
  const index = makeIndex(
    [{ item: 1, keys: ["Sydney"] }, { item: 9, keys: ["Sydney"] }, { item: 5, keys: ["Sydneyton"] }, { item: 5, keys: ["Sydney Y"] }],
    (n) => n,
  )
  expect(searchIndex(index, "syd")).toEqual([9, 5, 5, 1])
  expect(searchIndex(index, "syd", 2)).toHaveLength(2)
})

test("real places: accent-blind lookups and population order", async () => {
  const index = await loadPlaces()
  expect(searchIndex(index, "sai gon")[0].n).toBe("Ho Chi Minh City")
  expect(searchIndex(index, "ho chi")[0].n).toBe("Ho Chi Minh City")
  expect(searchIndex(index, "ho chi")[0].a).toBe("city")
  expect(searchIndex(index, "da nang")[0].c).toBe("VN")
  const syd = searchIndex(index, "syd")
  expect(syd[0]).toMatchObject({ n: "Sydney", c: "AU" })
  expect(syd.length).toBeLessThanOrEqual(8)
})

test("loadPlaces builds the index once", async () => {
  expect(await loadPlaces()).toBe(await loadPlaces())
})

test("a query over the full index takes under 50 ms", async () => {
  const index = await loadPlaces()
  searchIndex(index, "warm")
  const start = performance.now()
  searchIndex(index, "ho chi")
  searchIndex(index, "s")
  expect((performance.now() - start) / 2).toBeLessThan(50)
})

test("placeLabel joins city, region and country without repeats", () => {
  const countries = new Map([["VN", "Vietnam"]])
  expect(placeLabel({ n: "Da Nang", c: "VN", r: "Da Nang City", a: "city", p: 1 }, countries)).toBe("Da Nang, Da Nang City, Vietnam")
  expect(placeLabel({ n: "Hanoi", c: "VN", r: "Hanoi", a: "city", p: 1 }, countries)).toBe("Hanoi, Vietnam")
  expect(placeLabel({ n: "Vietnam", c: "VN", a: "country", p: 1 }, countries)).toBe("Vietnam")
})
