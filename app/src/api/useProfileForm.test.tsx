import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import { act, renderHook } from "@testing-library/react"
import type { ReactNode } from "react"
import { afterEach, beforeEach, expect, test, vi } from "vitest"
import { BOOST, OUTSIDE_HOME, PENALTY, nearest } from "@/lib/levels"
import { fakeFetch } from "../test/fakeFetch"
import { AuthProvider, PASSWORD_KEY } from "./auth"
import { keys } from "./keys"
import { OnlineProvider } from "./online"
import { useProfileForm, type ProfileFormData } from "./useProfileForm"

const HCMC = { name: "HCMC", country: "VN", weight: 10, area: "city" as const }
const FORM: ProfileFormData = {
  levels: ["student"], interests: ["ai"], open_to: ["hackathon"], homes: [HCMC], outside_home: -30, remote_ok: "home_countries",
  keywords: [{ word: "HCMC", weight: 10 }, { word: "python", weight: 15 }], aliases: { HCMC: ["Saigon"] },
  filter: { drop_sender_domains: [], drop_subject_patterns: [], drop_promotions: true }, all_kinds: ["hackathon", "job"],
}
const level = (l: string) => (f: ProfileFormData) => ({ ...f, levels: [l] })

beforeEach(() => {
  sessionStorage.setItem(PASSWORD_KEY, "pw")
  vi.useFakeTimers()
})
afterEach(() => vi.useRealTimers())

const advance = (ms: number) => act(async () => { await vi.advanceTimersByTimeAsync(ms) })

/** The hook on a fake engine; `put` answers each PUT (default: echo the body). */
async function setup(opts: { online?: boolean; put?: (body: unknown) => Response | Promise<Response>; get?: () => ProfileFormData } = {}) {
  const bodies: any[] = [] // what each PUT carried
  const { fetch, calls } = fakeFetch(async (request) => {
    if (request.method === "PUT") {
      const body = await request.json()
      bodies.push(body)
      return opts.put ? opts.put(body) : Response.json({ ...body, all_kinds: FORM.all_kinds })
    }
    return Response.json(opts.get ? opts.get() : FORM)
  })
  let online = opts.online ?? true
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  const wrapper = ({ children }: { children: ReactNode }) => (
    <QueryClientProvider client={queryClient}>
      <OnlineProvider value={online}><AuthProvider fetch={fetch}>{children}</AuthProvider></OnlineProvider>
    </QueryClientProvider>
  )
  const hook = renderHook(() => useProfileForm(), { wrapper })
  await advance(0)
  let current = hook
  const setOnline = async (value: boolean) => { online = value; current.rerender(); await advance(0) }
  const remount = async () => {
    current.unmount()
    current = renderHook(() => useProfileForm(), { wrapper })
    await advance(0)
    return current
  }
  const puts = () => calls.filter((c) => c.method === "PUT")
  return { ...hook, queryClient, puts, bodies, setOnline, remount }
}

test("one save about a second after the last edit", async () => {
  const { result, puts, bodies } = await setup()
  expect(result.current.form).toEqual(FORM)
  act(() => result.current.update(level("intern")))
  await advance(250)
  act(() => result.current.update(level("fresher")))
  await advance(250)
  act(() => result.current.update(level("junior")))
  expect(result.current.form?.levels).toEqual(["junior"])
  await advance(999)
  expect(puts()).toHaveLength(0)
  await advance(1)
  expect(puts()).toHaveLength(1)
  expect(bodies[0].levels).toEqual(["junior"])
  expect(result.current.status).toBe("saved")
})

test("edits during a save trigger one follow-up save", async () => {
  let release!: () => void
  const gate = new Promise<void>((resolve) => (release = resolve))
  let inFlight = 0, maxInFlight = 0, sent = 0
  const { result, puts, bodies } = await setup({
    put: async (body) => {
      maxInFlight = Math.max(maxInFlight, ++inFlight)
      if (++sent === 1) await gate
      inFlight--
      return Response.json({ ...(body as object), all_kinds: FORM.all_kinds })
    },
  })
  act(() => result.current.update(level("intern")))
  await advance(1000)
  expect(puts()).toHaveLength(1)
  expect(result.current.status).toBe("saving")
  act(() => result.current.update(level("fresher")))
  act(() => result.current.update(level("junior")))
  await advance(1500) // the debounce fires while the first PUT is still out
  expect(puts()).toHaveLength(1)
  release()
  await advance(0)
  await advance(1500)
  expect(puts()).toHaveLength(2)
  expect(bodies[1].levels).toEqual(["junior"])
  expect(maxInFlight).toBe(1)
  expect(result.current.status).toBe("saved")
})

test("a refused save keeps the values and shows the reason", async () => {
  const { result } = await setup({ put: () => Response.json({ detail: "boost and penalty share a word" }, { status: 400 }) })
  act(() => result.current.update(level("junior")))
  await advance(1000)
  expect(result.current.status).toEqual({ error: "boost and penalty share a word" })
  expect(result.current.form?.levels).toEqual(["junior"])
})

test("an untouched odd weight is sent back unchanged", async () => {
  const { result, bodies } = await setup()
  act(() => result.current.update(level("junior")))
  await advance(1000)
  const body = bodies[0]
  expect(body.keywords).toEqual(FORM.keywords)
  expect(body.aliases).toEqual(FORM.aliases)
  expect(body).not.toHaveProperty("all_kinds")
})

test("controls are disabled offline and nothing is sent", async () => {
  const { result, puts } = await setup({ online: false })
  expect(result.current.disabled).toBe(true)
  act(() => result.current.update(level("junior")))
  await advance(2000)
  expect(result.current.form?.levels).toEqual(["student"])
  expect(puts()).toHaveLength(0)
})

test("another device's save refreshes only without pending edits", async () => {
  let server = FORM
  const { result, queryClient } = await setup({ get: () => server, put: () => new Promise<Response>(() => {}) })
  server = { ...FORM, homes: [{ ...HCMC, name: "Hanoi" }] }
  await act(async () => { await queryClient.invalidateQueries({ queryKey: keys.profile }) })
  await advance(0)
  expect(result.current.form?.homes).toEqual([{ ...HCMC, name: "Hanoi" }])

  act(() => result.current.update(level("junior")))
  server = { ...FORM, homes: [{ ...HCMC, name: "Da Nang" }] }
  await act(async () => { await queryClient.invalidateQueries({ queryKey: keys.profile }) })
  await advance(0)
  expect(result.current.form).toMatchObject({ homes: [{ ...HCMC, name: "Hanoi" }], levels: ["junior"] })
})

test("nearest picks the closest option, ties to the larger magnitude", () => {
  expect(nearest(10, BOOST)).toBe(15)
  expect(nearest(-20, PENALTY)).toBe(-15) // the brief said -30, but -15 is closer
  expect(nearest(-22.5, PENALTY)).toBe(-30) // a true tie
  expect(nearest(-20, OUTSIDE_HOME)).toBe(-30)
  expect(nearest(20, BOOST)).toBe(15)
  expect(nearest(0, OUTSIDE_HOME)).toBe(0)
})

test("status is pending, not saved, while an edit waits out the debounce", async () => {
  const { result } = await setup()
  act(() => result.current.update(level("intern")))
  await advance(1000)
  expect(result.current.status).toBe("saved")
  act(() => result.current.update(level("junior")))
  expect(result.current.status).toBe("pending")
  await advance(500)
  expect(result.current.status).toBe("pending")
  await advance(500)
  expect(result.current.status).toBe("saved")
})

test("an edit left unsaved by going offline is sent once when the engine is back", async () => {
  const { result, puts, bodies, setOnline } = await setup()
  act(() => result.current.update(level("junior")))
  await setOnline(false)
  await advance(2000)
  expect(puts()).toHaveLength(0)
  expect(result.current.status).toBe("pending")
  await setOnline(true)
  await advance(0)
  expect(puts()).toHaveLength(1)
  expect(bodies[0].levels).toEqual(["junior"])
  expect(result.current.status).toBe("saved")
  await advance(2000)
  expect(puts()).toHaveLength(1)
})

test("an edit unsaved when the screen closes offline is sent after reopening and going online", async () => {
  const { result, puts, bodies, setOnline, remount } = await setup()
  act(() => result.current.update(level("junior")))
  await setOnline(false)
  const reopened = await remount()
  expect(reopened.result.current.form?.levels).toEqual(["junior"])
  expect(reopened.result.current.status).toBe("pending")
  await advance(2000)
  expect(puts()).toHaveLength(0)
  await setOnline(true)
  await advance(0)
  expect(puts()).toHaveLength(1)
  expect(bodies[0].levels).toEqual(["junior"])
  expect(reopened.result.current.status).toBe("saved")
  await advance(2000)
  expect(puts()).toHaveLength(1)
})

test("a parked edit survives past the cache's usual expiry", async () => {
  const { result, puts, bodies, setOnline, remount } = await setup()
  act(() => result.current.update(level("junior")))
  await setOnline(false)
  const reopened = await remount()
  reopened.unmount()
  await advance(10 * 60 * 1000)
  const again = await remount()
  expect(again.result.current.form?.levels).toEqual(["junior"])
  await setOnline(true)
  expect(puts()).toHaveLength(1)
  expect(bodies[0].levels).toEqual(["junior"])
})

test("discard drops a pending edit so it is never sent", async () => {
  const { result, puts, queryClient } = await setup()
  act(() => result.current.update(level("junior")))
  act(() => result.current.discard())
  expect(result.current.form?.levels).toEqual(["student"])
  expect(result.current.status).toBe("idle")
  expect(queryClient.getQueryData(keys.profileDraft)).toBeUndefined()
  await advance(2000)
  expect(puts()).toHaveLength(0)
})

test("a refused save is not resent on reconnect; the next edit tries again", async () => {
  const { result, puts, setOnline } = await setup({ put: () => Response.json({ detail: "same word twice" }, { status: 400 }) })
  act(() => result.current.update(level("junior")))
  await advance(1000)
  expect(puts()).toHaveLength(1)
  await setOnline(false)
  await setOnline(true)
  await advance(2000)
  expect(puts()).toHaveLength(1)
  expect(result.current.status).toEqual({ error: "same word twice" })
  expect(result.current.form?.levels).toEqual(["junior"])
  act(() => result.current.update(level("intern")))
  await advance(1000)
  expect(puts()).toHaveLength(2)
})
