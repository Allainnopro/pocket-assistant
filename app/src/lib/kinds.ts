import { Award, Banknote, Bell, BookOpen, Briefcase, Dot, GraduationCap, HandHeart, HeartHandshake, Landmark, Lightbulb, Mic, Plane, Presentation, Rocket, Scale, Trophy, Users, Zap, type LucideIcon } from "lucide-react"

// The engine's kinds (src/assistant/models.py OPPORTUNITY_KINDS, same order). Told apart by icon shape, never by colour.
export type Kind =
  | "hackathon"
  | "ideathon"
  | "competition"
  | "case_competition"
  | "internship"
  | "job"
  | "job_fair"
  | "scholarship"
  | "fellowship_grant"
  | "award"
  | "conference"
  | "seminar"
  | "workshop_course"
  | "exchange"
  | "volunteering"
  | "mentorship"
  | "startup_program"
  | "uni_notice"
  | "other"

export const KINDS: Record<Kind, { label: string; Icon: LucideIcon }> = {
  hackathon: { label: "Hackathon", Icon: Zap },
  ideathon: { label: "Ideathon", Icon: Lightbulb },
  competition: { label: "Competition", Icon: Trophy },
  case_competition: { label: "Case competition", Icon: Scale },
  internship: { label: "Internship", Icon: GraduationCap },
  job: { label: "Job", Icon: Briefcase },
  job_fair: { label: "Job fair", Icon: Users },
  scholarship: { label: "Scholarship", Icon: Landmark },
  fellowship_grant: { label: "Fellowship or grant", Icon: Banknote },
  award: { label: "Award", Icon: Award },
  conference: { label: "Conference", Icon: Mic },
  seminar: { label: "Seminar", Icon: Presentation },
  workshop_course: { label: "Workshop or course", Icon: BookOpen },
  exchange: { label: "Exchange", Icon: Plane },
  volunteering: { label: "Volunteering", Icon: HandHeart },
  mentorship: { label: "Mentorship", Icon: HeartHandshake },
  startup_program: { label: "Startup program", Icon: Rocket },
  uni_notice: { label: "University notice", Icon: Bell },
  other: { label: "Other", Icon: Dot },
}

export function kindOf(kind: string): Kind {
  return kind in KINDS ? (kind as Kind) : "other"
}
