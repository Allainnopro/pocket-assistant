import { expect, test } from "vitest"
import { foldText, type Place } from "@/lib/search"
import interests from "./interests.json"
import levels from "./levels.json"
import places from "./places.json"
import placesRaw from "./places.json?raw"

const noDuplicates = (items: string[]) => new Set(items.map(foldText)).size === items.length

test("levels is a list of distinct non-empty strings", () => {
  expect(levels.length).toBeGreaterThanOrEqual(10)
  expect(levels.every((l) => typeof l === "string" && l.trim() !== "")).toBe(true)
  expect(noDuplicates(levels)).toBe(true)
})

test("interests are fields of distinct plain strings", () => {
  expect(interests.length).toBeGreaterThanOrEqual(16)
  expect(interests.flatMap((f) => f.items).length).toBeGreaterThanOrEqual(250)
  for (const f of interests) {
    expect(typeof f.field).toBe("string")
    expect(f.items.every((i) => typeof i === "string" && i.trim() !== "")).toBe(true)
    expect(noDuplicates(f.items), f.field).toBe(true)
  }
})

test("places have the Place shape and stay under 2 MB", () => {
  expect(new Blob([placesRaw]).size).toBeLessThanOrEqual(2_000_000)
  const all = places as unknown as Place[]
  expect(
    all.every(
      (p) =>
        typeof p.n === "string" &&
        /^[A-Z]{2}$/.test(p.c) &&
        ["city", "region", "country"].includes(p.a) &&
        Number.isInteger(p.p) &&
        (p.alt === undefined || p.alt.length <= 6),
    ),
  ).toBe(true)
  expect(all).toContainEqual(expect.objectContaining({ n: "Vietnam", a: "country", c: "VN" }))
  const hcmc = all.find((p) => p.c === "VN" && p.a === "city" && p.alt?.includes("Sài Gòn"))
  expect(hcmc?.n).toBe("Ho Chi Minh City")
})
