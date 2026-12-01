import list from "../../../src/assistant/platforms.json"

export type Pattern = { tool: string; args: Record<string, unknown>; say: string }

const FOLDERS = ["desktop", "documents", "downloads", "pictures", "music", "videos"]
const DOMAIN = /^(https?:\/\/\S+|[a-z0-9-]+(\.[a-z0-9-]+)+(\/\S*)?)$/i
// a bare "name.ext" with a file extension is a file or app, not a website
const FILE_EXT = /\.(md|exe|txt|pdf|docx?|xlsx?|pptx?|zip|png|jpg|py|js|ts|json)$/i
const MAX_QUERY = 200 // the engine's and Rust's limit

type Kind = "play" | "search"

/** "X on <platform>" when the platform is in the shared list for this verb; otherwise all of it is the query. */
function splitPlatform(what: string, kind: Kind): { query: string; platform: string; label: string } {
  const m = /^(.+?)\s+on\s+(\S+)$/i.exec(what)
  const named = m && list.platforms.find((p) => p.name === m[2].toLowerCase() && p.kinds.includes(kind))
  const platform = named || list.platforms.find((p) => p.name === list.defaults[kind])!
  return { query: named ? m[1].trim() : what, platform: platform.name, label: platform.label }
}

const media = (action: string, say: string): Pattern => ({ tool: "media", args: { action }, say })

/** The few commands the bar understands without the AI (engine unreachable or capped). Harmless tools only. */
export function matchPattern(text: string): Pattern | null {
  const t = text.trim()
  const lower = t.toLowerCase()
  if (lower === "volume up") return media("volume_up", "Volume up")
  if (lower === "volume down") return media("volume_down", "Volume down")
  if (lower === "mute") return media("mute", "Muted")
  if (lower === "pause" || lower === "play") return media("play_pause", "Play/pause")
  const m = /^(play|open|search)\s+(\S.*)$/i.exec(t)
  if (!m) return null
  const verb = m[1].toLowerCase()
  const what = m[2].trim()
  if (what.length > MAX_QUERY) return null
  if (verb === "play" || verb === "search") {
    const { query, platform, label } = splitPlatform(what, verb)
    if (verb === "search") return { tool: "search", args: { query, platform }, say: `Search ${label} for "${query}"` }
    if (platform !== "youtube") return { tool: "play", args: { query, platform }, say: `Play "${query}" on ${label}` }
    const url = `https://www.youtube.com/results?search_query=${encodeURIComponent(query)}`
    return { tool: "play", args: { query, platform, url }, say: `Search YouTube for "${query}"` }
  }
  if (DOMAIN.test(what) && (/^(https?:\/\/|www\.)/i.test(what) || !FILE_EXT.test(what))) return { tool: "open_website", args: { url: what }, say: `Open ${what}` }
  if (FOLDERS.includes(what.toLowerCase())) return { tool: "open_folder", args: { folder: what.toLowerCase() }, say: `Open ${what}` }
  return { tool: "open_app", args: { name: what }, say: `Open ${what}` }
}
