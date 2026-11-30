import type { ProfileFormData } from "@/api/useProfileForm"
import { Pills } from "./Pills"
import { TagInput } from "./TagInput"

export type TabProps = { form: ProfileFormData; update: (change: (f: ProfileFormData) => ProfileFormData) => void; disabled: boolean }

const LEVELS = ["student", "intern", "fresher", "junior"]

export function Field({ title, children }: { title: string; children: React.ReactNode }) {
  return <div className="flex flex-col gap-1.5"><h3 className="text-sm font-medium">{title}</h3>{children}</div>
}

export function AboutTab({ form, update, disabled }: TabProps) {
  // A level the pills don't know stays selected as its own pill until another is picked.
  const levels = LEVELS.includes(form.level) ? LEVELS : [...LEVELS, form.level]
  return (
    <div className="flex flex-col gap-5">
      <Field title="Level">
        <Pills options={levels.map((l) => ({ value: l, label: l }))} value={form.level} disabled={disabled}
          onChange={(level) => update((f) => ({ ...f, level }))} />
      </Field>
      <Field title="Interests">
        <TagInput label="Interests" placeholder="Add an interest, press Enter" values={form.interests} disabled={disabled}
          onChange={(interests) => update((f) => ({ ...f, interests }))} />
      </Field>
      <Field title="Show me">
        <Pills multiple options={form.all_kinds.map((k) => ({ value: k, label: k }))} value={form.open_to} disabled={disabled}
          onChange={(open_to) => update((f) => ({ ...f, open_to }))} />
      </Field>
    </div>
  )
}
