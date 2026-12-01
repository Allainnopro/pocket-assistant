export type Pattern = { tool: string; args: Record<string, unknown>; say: string }

const FOLDERS = ["desktop", "documents", "downloads", "pictures", "music", "videos"]
const DOMAIN = /^(https?:\/\/\S+|[a-z0-9-]+(\.[a-z0-9-]+)+(\/\S*)?)$/i
// a bare "name.ext" with a file extension is a file or app, not a website
const FILE_EXT = /\.(md|exe|txt|pdf|docx?|xlsx?|pptx?|zip|png|jpg|py|js|ts|json)$/i
const MAX_QUERY = 200 // the engine's and Rust's limit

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
  if (verb === "play") {
    const url = `https://www.youtube.com/results?search_query=${encodeURIComponent(what)}`
    return { tool: "play_youtube", args: { url, query: what }, say: `Search YouTube for "${what}"` }
  }
  if (verb === "search") return { tool: "web_search", args: { query: what }, say: `Search for "${what}"` }
  if (DOMAIN.test(what) && (/^(https?:\/\/|www\.)/i.test(what) || !FILE_EXT.test(what))) return { tool: "open_website", args: { url: what }, say: `Open ${what}` }
  if (FOLDERS.includes(what.toLowerCase())) return { tool: "open_folder", args: { folder: what.toLowerCase() }, say: `Open ${what}` }
  return { tool: "open_app", args: { name: what }, say: `Open ${what}` }
}
