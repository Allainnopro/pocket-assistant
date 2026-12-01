import { useQuery } from "@tanstack/react-query"
import { useAuth } from "@/api/auth"
import { unwrap } from "@/api/client"
import { keys } from "@/api/keys"
import { utcStamp } from "@/lib/time"

/** The last 5 things the owner typed into the bar, newest first. Display only: nothing here can run again. */
export function CommandHistory() {
  const { client } = useAuth()
  const { data } = useQuery({
    queryKey: keys.commands,
    queryFn: () => unwrap(client.GET("/api/commands", { params: { query: { limit: 5 } } })),
  })
  if (!data) return null
  if (data.length === 0) return <p className="text-sm text-mist-2">No commands yet.</p>
  return (
    <ul className="flex flex-col">
      {data.map((row) => (
        <li key={row.id} className="flex items-center justify-between gap-4 border-t border-line py-2 text-sm">
          <span className="min-w-0 truncate text-mist" title={row.text}>{row.text}</span>
          <span className="flex shrink-0 items-center gap-3 text-xs text-mist-2">
            {row.source === "telegram" && <span>from Telegram</span>}
            <code>{row.tool ?? "no tool"}</code>
            <span>{row.status}</span>
            <span className="tabular-nums">{utcStamp(row.created_at)}</span>
          </span>
        </li>
      ))}
    </ul>
  )
}
