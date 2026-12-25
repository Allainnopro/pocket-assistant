import type { components } from "@/api/schema"

export type Row = components["schemas"]["OpportunityRow"]
export type Detail = components["schemas"]["OpportunityDetail"]

/** An opportunity as the API returns it. */
export function row(id: number, more: Partial<Row> = {}): Row {
  return {
    id, kind: "internship", title: `Opportunity ${id}`, organizer: "Example Robotics", deadline: "2026-11-30",
    location: "Thu Duc, HCMC", mode: "on_site", country: "VN", region: null, home: "HCMC", score: 80 - id, why: "An AI internship in the city.", seen_count: 1,
    starred: false, status: "active", url: `https://example.com/${id}`, flagged: false, source: "linkedin",
    first_seen_at: "2026-11-16 03:00:00", ...more,
  }
}

export function detail(id: number, more: Partial<Detail> = {}): Detail {
  return {
    ...row(id), eligibility: "University students", prize_or_pay: "$5,000",
    breakdown: [{ label: "Interests: AI", points: 40 }, { label: "Place: Ho Chi Minh City", points: 25 }],
    explanation: "+40 interests, +25 place",
    sightings: [{ message_id: "m1", seen_at: "2026-11-14T08:00:00+00:00", subject: "Devpost newsletter",
                  sender_name: "Devpost", gmail_url: "https://mail.google.com/mail/#all/m1" }],
    ...more,
  }
}

type Briefing = components["schemas"]["Briefing"]

/** A saved briefing: an opportunity, an email, and a section that is only a line. */
export function briefing(more: Partial<Briefing> = {}): Briefing {
  return {
    kind: "morning", period: "2026-11-17", created_at: "2026-11-17T00:30:00+00:00", sent_at: "2026-11-17T00:30:05+00:00",
    counts: "1 new pick, 1 urgent email", opening: "Do the hackathon first. Hmph.", reason: null,
    sections: [
      { title: "New picks", empty: "Nothing new.", items: [
        { kind: "opportunity", text: "HCMC AI Hackathon 2026", id: 12, url: "https://example.com/12", due: "2026-11-21", score: 92,
          note: "Online, and it fits your Python work." }] },
      { title: "Urgent emails", empty: "None.", items: [{ kind: "email", text: "Confirm your seat", sender: "Example University" }] },
      { title: "Deadlines tomorrow", empty: "None.", items: [] },
      { title: null, empty: "AI spend today: $0.12", items: [] },
    ],
    ...more,
  }
}
