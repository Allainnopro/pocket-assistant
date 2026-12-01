import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { Check, TriangleAlert } from "lucide-react"
import { useEffect, type CSSProperties, type ReactNode } from "react"
import { useAuth } from "@/api/auth"
import { unwrap } from "@/api/client"
import { keys } from "@/api/keys"
import { useOnline } from "@/api/online"
import { CommandHistory } from "@/components/CommandHistory"
import { DesktopAgent } from "@/components/DesktopAgent"
import { LoadError } from "@/components/EmptyState"
import { ProfileForm } from "@/components/profile/ProfileForm"
import { toast } from "@/components/Toast"
import { Button } from "@/components/ui/button"
import { step } from "@/lib/motion"
import { clock } from "@/lib/time"

// A plain list: big bold headings split the sections; no boxes.
const section = "flex flex-col"
const heading = "arrive mb-2 text-lg font-semibold text-mist"
const money = (usd: number) => `$${usd.toFixed(2)}`

/** A command or path the browser can't run or open: shown, with a Copy button. */
function Copyable({ text }: { text: string }) {
  async function copy() {
    try {
      await navigator.clipboard.writeText(text)
      toast("Copied")
    } catch {
      toast("Couldn't copy. Select the text instead.", "alert")
    }
  }
  return (
    <span data-copy className="flex min-w-0 items-center gap-2">
      <code className="min-w-0 truncate rounded bg-hover px-1.5 py-0.5 text-xs text-mist" title={text}>{text}</code>
      <Button size="xs" variant="outline" onClick={copy}>Copy</Button>
    </span>
  )
}

function Connection({ name, detail, children, style }: { name: string; detail?: string; children: ReactNode; style: CSSProperties }) {
  return (
    <div data-connection style={style} className="arrive flex items-center justify-between gap-4 border-t border-line py-2.5">
      <span className="flex min-w-0 flex-col">
        <span className="text-sm text-mist">{name}</span>
        {detail && <span className="truncate text-xs text-mist-2">{detail}</span>}
      </span>
      <span className="flex shrink-0 items-center gap-3 text-sm">{children}</span>
    </div>
  )
}

const ok = (words: string) => <span className="flex items-center gap-1.5 text-mist-2"><Check className="size-4" aria-hidden />{words}</span>
const needsFix = (words: string, command: string) => (
  <>
    <span data-severity="alert" className="flex items-center gap-1.5 text-alert"><TriangleAlert className="size-4" aria-hidden />{words}</span>
    <Copyable text={command} />
  </>
)

const SPOTIFY_LOGIN = "on the VM, as pocket: assistant spotify login (see deploy/README.md)"

/** An older engine sends no spotify field: treat it as not set up. */
function SpotifyStatus({ spotify }: { spotify?: { signed_in: boolean; renew_by: string | null; expired: boolean } }) {
  if (!spotify?.signed_in) return needsFix("Not set up", SPOTIFY_LOGIN)
  if (spotify.expired) return needsFix("Sign-in expired", SPOTIFY_LOGIN)
  return ok(spotify.renew_by ? `Connected · sign in again by ${spotify.renew_by}` : "Connected")
}

const PAIR_POLL_MS = 3000
type TelegramState = { paired: boolean; blocked: boolean; token_saved: boolean }

/** Pairing the bot: a one-time code the owner sends it as /start <code>, valid 10 minutes. */
function TelegramStatus({ telegram }: { telegram: TelegramState }) {
  const { client } = useAuth()
  const queryClient = useQueryClient()
  const pair = useMutation({
    mutationFn: () => unwrap(client.POST("/api/telegram/pair")),
    onError: () => toast("Couldn't make a pairing code. Try again.", "alert"),
  })
  const unpair = useMutation({
    mutationFn: () => unwrap(client.POST("/api/telegram/unpair")),
    onSuccess: () => { pair.reset(); void queryClient.invalidateQueries({ queryKey: keys.settings }) },
    onError: () => toast("Couldn't unpair. Try again.", "alert"),
  })
  const code = pair.data && Date.parse(pair.data.expires_at) > Date.now() ? pair.data : null
  const waiting = code !== null && !telegram.paired
  useEffect(() => {  // while a code is out, look for the pairing every few seconds; drop it once it expires
    if (!waiting) return
    const timer = setInterval(() => {
      if (Date.parse(code.expires_at) <= Date.now()) pair.reset()
      else void queryClient.invalidateQueries({ queryKey: keys.settings })
    }, PAIR_POLL_MS)
    return () => clearInterval(timer)
  }, [waiting, code, pair, queryClient])
  if (!telegram.token_saved) return needsFix("No bot token yet", "on the VM, as pocket: assistant set-key telegram (see deploy/README.md)")
  const unpairButton = <Button size="sm" variant="outline" disabled={unpair.isPending} onClick={() => unpair.mutate()}>Unpair</Button>
  if (telegram.blocked) {
    return (
      <>
        <span data-severity="alert" className="flex items-center gap-1.5 text-alert"><TriangleAlert className="size-4" aria-hidden />Bot blocked</span>
        <span className="text-xs text-mist-2">press Start in your Telegram chat with the bot</span>
        {unpairButton}
      </>
    )
  }
  if (telegram.paired) return <>{ok("Paired")}{unpairButton}</>
  if (code) {
    return (
      <span className="text-xs text-mist-2">
        Send <code className="text-mist">/start {code.code}</code> to your bot, until {clock(code.expires_at)}
      </span>
    )
  }
  return <Button size="sm" variant="outline" disabled={pair.isPending} onClick={() => pair.mutate()}>Pair</Button>
}

function Limit({ label, value, setting, style }: { label: string; value: string; setting: string; style: CSSProperties }) {
  return (
    <div style={style} className="arrive flex items-center justify-between border-t border-line py-2 text-sm">
      <span className="text-mist">{label}</span>
      <span className="flex items-center gap-4">
        <code className="text-xs text-mist-2">{setting}</code>
        <span className="w-14 text-right text-mist tabular-nums">{value}</span>
      </span>
    </div>
  )
}

export function Settings() {
  const { client } = useAuth()
  const online = useOnline()
  const queryClient = useQueryClient()
  const { data, isError, refetch } = useQuery({ queryKey: keys.settings, queryFn: () => unwrap(client.GET("/api/settings")) })
  const rescore = useMutation({
    mutationFn: () => unwrap(client.POST("/api/settings/rescore")),
    onSuccess: (result) => {
      toast(`Rescored ${result.rescored} · ${result.expired} expired`)
      void queryClient.invalidateQueries({ queryKey: ["opportunities"] })
      void queryClient.invalidateQueries({ queryKey: ["tabCount"] })
      void queryClient.invalidateQueries({ queryKey: ["today"] })
    },
    onError: () => toast("Couldn't rescore. Try again.", "alert"),
  })
  if (!data) return isError ? <LoadError retry={refetch} /> : null
  const { gmail, anthropic, youtube, spotify, telegram } = data.connections

  return (
    <div className="h-full overflow-y-auto px-8 py-7">
      <div className="flex max-w-3xl flex-col gap-8">
        <h1 className="arrive font-serif text-2xl font-normal text-mist" style={step(0)}>Settings</h1>

        <section className={section}>
          <h2 className={heading} style={step(1)}>Connected accounts</h2>
          <Connection name="Gmail" detail={gmail.address} style={step(2)}>
            {gmail.signed_in ? ok("Signed in") : needsFix("Sign-in expired", "on the VM, as pocket: assistant set-key gmail (see deploy/README.md)")}
          </Connection>
          <Connection name="Anthropic" style={step(3)}>
            {anthropic.key_saved ? ok("Key saved") : needsFix("No key yet", "on the VM, as pocket: assistant set-key anthropic (see deploy/README.md)")}
          </Connection>
          <Connection name="YouTube" detail="Finds the exact video for play commands" style={step(4)}>
            {youtube?.key_saved ? ok("Key saved") : needsFix("No key yet", "on the VM, as pocket: assistant set-key youtube (see deploy/README.md)")}
          </Connection>
          <Connection name="Spotify" detail="Starts songs and playlists for play commands" style={step(4)}>
            <SpotifyStatus spotify={spotify} />
          </Connection>
          <Connection name="Telegram" style={step(4)}>
            <TelegramStatus telegram={telegram} />
          </Connection>
        </section>

        <section className={section}>
          <h2 className={heading} style={step(3)}>Desktop agent</h2>
          <DesktopAgent style={step} />
        </section>

        <section className={section}>
          <h2 className={heading} style={step(3)}>Command history</h2>
          <CommandHistory />
        </section>

        <section className={section}>
          <h2 className={heading} style={step(3)}>Limits</h2>
          <Limit label="Monthly soft cap" value={money(data.caps.monthly_soft_usd)} setting="[llm] monthly_soft_cap_usd" style={step(4)} />
          <Limit label="Daily cap" value={money(data.caps.daily_usd)} setting="[llm] daily_cap_usd" style={step(5)} />
          <Limit label="For you minimum score" value={String(data.for_you_min_score)} setting="[dashboard] for_you_min_score" style={step(6)} />
          <p className="arrive pt-1 text-xs text-mist-2" style={step(7)}>Restart the engine after changing config.toml.</p>
        </section>

        <section className={section}>
          <h2 className={heading} style={step(5)}>Profile</h2>
          <div style={step(6)} className="arrive">
            <ProfileForm />
          </div>
          <div style={step(7)} className="arrive mt-3 flex items-center justify-between gap-4 border-t border-line pt-3">
            <span className="flex min-w-0 items-center gap-2">
              <Copyable text={data.profile_path} />
            </span>
            <Button size="sm" variant="outline" disabled={rescore.isPending || !online} onClick={() => rescore.mutate()}>Rescore</Button>
          </div>
          <p className="arrive pt-1 text-xs text-mist-2" style={step(8)}>Saved changes re-rank everything within 30 seconds.</p>
        </section>
      </div>
    </div>
  )
}
