import { Link } from "react-router"
import type { components } from "@/api/schema"
import { dateLabel } from "@/lib/series"

type Briefing = components["schemas"]["Briefing"]
type Item = components["schemas"]["BriefingItem"]

export const TITLES: Record<Briefing["kind"], string> = { morning: "Morning briefing", evening: "Evening wrap-up", weekly: "Weekly review" }

function ItemLine({ item }: { item: Item }) {
  if (item.kind === "line") return <span className="text-mist">{item.text}</span>
  if (item.kind === "email") {
    const subject = item.text || "(no subject)"
    return (
      <span className="flex gap-2">
        {item.sender && <span className="max-w-48 shrink-0 truncate text-mist-2" title={item.sender}>{item.sender}</span>}
        <span className="min-w-0 truncate text-mist" title={subject}>{subject}</span>
      </span>
    )
  }
  const facts = [item.due && `due ${dateLabel(item.due)}`, item.score].filter((fact) => fact != null).join(" · ")
  return (
    <>
      <span className="flex items-baseline justify-between gap-3">
        <Link to={`/opportunities?tab=all&id=${item.id}`} title={item.text}
              className="lamp-focus min-w-0 truncate rounded text-mist underline-offset-2 hover:underline">{item.text}</Link>
        <span className="shrink-0 text-xs text-mist-2 tabular-nums">{facts}</span>
      </span>
      {item.note && <span className="text-xs break-words text-mist-2">{item.note}</span>}
    </>
  )
}

export function BriefingSections({ briefing }: { briefing: Briefing }) {
  return (
    <div className="flex flex-col gap-2 pt-2 text-sm">
      {briefing.sections.map((section, i) => (
        <div key={i} className="flex flex-col gap-1">
          {section.title && <h3 className="text-xs font-semibold text-mist-2">{section.title}</h3>}
          {section.items.length === 0
            ? <p className="text-mist-2">{section.empty}</p>
            : (
              <ul className="flex flex-col gap-1">
                {section.items.map((item, n) => <li key={n} className="flex min-w-0 flex-col"><ItemLine item={item} /></li>)}
              </ul>
            )}
        </div>
      ))}
    </div>
  )
}

/** The AI's opening, or the counts when there is none, then the list. */
export function BriefingBody({ briefing }: { briefing: Briefing }) {
  return (
    <>
      <p className="pt-1.5 text-sm break-words text-mist">{briefing.opening ?? briefing.counts}</p>
      <BriefingSections briefing={briefing} />
    </>
  )
}
