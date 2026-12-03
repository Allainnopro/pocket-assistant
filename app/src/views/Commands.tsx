import { CommandHistory } from "@/components/CommandHistory"
import { step } from "@/lib/motion"

/** What the owner asked the bar (and Telegram), newest first. */
export function Commands() {
  return (
    <div className="h-full overflow-y-auto px-8 py-7">
      <section className="flex max-w-3xl flex-col gap-4">
        <h1 className="arrive font-serif text-2xl font-normal text-mist" style={step(0)}>Command history</h1>
        <CommandHistory />
      </section>
    </div>
  )
}
