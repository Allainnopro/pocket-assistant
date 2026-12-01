import { expect, test } from "vitest"
import { matchPattern } from "./patterns"

test("play searches YouTube, encoding Vietnamese text", () => {
  const p = matchPattern("play Để Ai Cần")!
  expect(p.tool).toBe("play")
  expect(p.args.platform).toBe("youtube")
  expect(p.args.query).toBe("Để Ai Cần")
  expect(p.args.url).toBe("https://www.youtube.com/results?search_query=%C4%90%E1%BB%83%20Ai%20C%E1%BA%A7n")
})

test("open picks website, folder or app", () => {
  expect(matchPattern("open github.com")).toMatchObject({ tool: "open_website", args: { url: "github.com" } })
  expect(matchPattern("open Downloads")).toMatchObject({ tool: "open_folder", args: { folder: "downloads" } })
  expect(matchPattern("open spotify")).toMatchObject({ tool: "open_app", args: { name: "spotify" } })
})

test("a file name is an app, not a website", () => {
  expect(matchPattern("open readme.md")).toMatchObject({ tool: "open_app" })
  expect(matchPattern("open notepad.exe")).toMatchObject({ tool: "open_app" })
  expect(matchPattern("open www.notes.md")).toMatchObject({ tool: "open_website" })
  expect(matchPattern("open https://x.io/a.pdf")).toMatchObject({ tool: "open_website" })
})

test("shell-looking input stays a plain app name", () => {
  const text = "open notepad & del C:/x `rm -rf`"
  expect(matchPattern(text)).toMatchObject({ tool: "open_app", args: { name: text.slice(5) } })
})

test("search and media words", () => {
  expect(matchPattern("search cats & dogs")).toEqual({ tool: "search", args: { query: "cats & dogs", platform: "google" }, say: 'Search Google for "cats & dogs"' })
  expect(matchPattern("Volume UP")).toMatchObject({ tool: "media", args: { action: "volume_up" } })
  expect(matchPattern("volume down")).toMatchObject({ args: { action: "volume_down" } })
  expect(matchPattern("mute")).toMatchObject({ args: { action: "mute" } })
  expect(matchPattern("pause")).toMatchObject({ args: { action: "play_pause" } })
})

test("anything else, and over-long queries, match nothing", () => {
  expect(matchPattern("close spotify")).toBeNull()
  expect(matchPattern("hello")).toBeNull()
  expect(matchPattern("search " + "x".repeat(201))).toBeNull()
})

test("play on a named platform", () => {
  expect(matchPattern("play Skyfall by Adele on Spotify")).toEqual({
    tool: "play", args: { query: "Skyfall by Adele", platform: "spotify" }, say: 'Play "Skyfall by Adele" on Spotify',
  })
  expect(matchPattern("play lofi on youtube")).toMatchObject({ args: { query: "lofi", platform: "youtube", url: expect.stringContaining("lofi") } })
})

test("search on a named platform, any capitals, Vietnamese kept", () => {
  expect(matchPattern("search transformers on GitHub")).toMatchObject({ tool: "search", args: { query: "transformers", platform: "github" } })
  expect(matchPattern("search chợ Bến Thành on maps")).toMatchObject({ args: { query: "chợ Bến Thành", platform: "maps" } })
  expect(matchPattern("Search áo thun ON Shopee")).toMatchObject({ args: { query: "áo thun", platform: "shopee" } })
})

test("on <word> that is not a platform for that verb stays in the query", () => {
  expect(matchPattern("search pizza on the way")).toMatchObject({ args: { query: "pizza on the way", platform: "google" } })
  expect(matchPattern("play dance on tiktok")).toMatchObject({ args: { query: "dance on tiktok", platform: "youtube" } })
  expect(matchPattern("play hits on maps")).toMatchObject({ args: { query: "hits on maps", platform: "youtube" } })
  expect(matchPattern("search x on spotify")).toMatchObject({ args: { query: "x on spotify", platform: "google" } })
  expect(matchPattern("search on github")).toMatchObject({ args: { query: "on github", platform: "google" } })
})
