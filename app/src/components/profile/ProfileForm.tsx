import { useState } from "react"
import { useProfileForm } from "@/api/useProfileForm"
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs"
import { AboutTab } from "./AboutTab"
import { AdvancedTab, RawEditor } from "./AdvancedTab"
import { KeywordsTab } from "./KeywordsTab"
import { LocationTab } from "./LocationTab"

/** The profile as four tabs. Edits save themselves; the status sits top-right. */
export function ProfileForm() {
  const { form, error, status, update, flush, discard, disabled } = useProfileForm()
  const [tab, setTab] = useState("about")
  // A broken or missing profile.toml has no form: show why, and the raw file to fix it.
  if (!form) return error ? (
    <div className="flex flex-col gap-3">
      <p role="alert" className="text-xs break-words text-alert">{error}</p>
      <RawEditor onSaved={discard} />
    </div>
  ) : null
  const props = { form, update, disabled }
  const text = status === "pending" && disabled ? "Waiting for the engine…" : status === "pending" || status === "saving" ? "Saving…" : status === "saved" ? "Saved ✓" : typeof status === "object" ? `Couldn't save: ${status.error}` : ""
  // The raw file shows what's on the engine, so save pending form edits before it loads.
  const open = async (next: string) => {
    if (next === "advanced") await flush()
    setTab(next)
  }
  return (
    <Tabs value={tab} onValueChange={(v) => void open(v)}>
      <div className="flex items-center justify-between gap-4">
        <TabsList>
          <TabsTrigger value="about">About you</TabsTrigger>
          <TabsTrigger value="location">Location</TabsTrigger>
          <TabsTrigger value="keywords">Keywords</TabsTrigger>
          <TabsTrigger value="advanced">Advanced</TabsTrigger>
        </TabsList>
        <span role="status" className={typeof status === "object" ? "text-xs break-words text-alert" : "text-xs text-mist-2"}>{text}</span>
      </div>
      <TabsContent value="about"><AboutTab {...props} /></TabsContent>
      <TabsContent value="location"><LocationTab {...props} /></TabsContent>
      <TabsContent value="keywords"><KeywordsTab {...props} /></TabsContent>
      <TabsContent value="advanced"><AdvancedTab {...props} discard={discard} /></TabsContent>
    </Tabs>
  )
}
