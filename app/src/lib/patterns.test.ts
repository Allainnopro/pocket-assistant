import { expect, test } from "vitest"
import { matchPattern } from "./patterns"

test("play searches YouTube, encoding Vietnamese text", () => {
  const p = matchPattern("play Để Ai Cần")!
  expect(p.tool).toBe("play_youtube")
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
  expect(matchPattern("search cats & dogs")).toMatchObject({ tool: "web_search", args: { query: "cats & dogs" } })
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
