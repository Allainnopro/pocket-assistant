# Running the engine on a cloud VM

The engine runs on a small Google Cloud VM and is reached only over Tailscale. These are your steps for
the VM itself (steps 1-3 and 6-7 of the move). Copying your data over and connecting the apps come in
between and after; they are in [The move](#the-move-your-pc-and-laptop-steps) below.

Steps marked **verify at set-up** come from Google's and Tailscale's pages as they read on 2026-11-26.
Screens change, so check them as you go.

## 1. Create the VM

In the Google Cloud console, go to Compute Engine, then **Create instance**:

- **Region:** `us-west1` (Oregon). It is one of the three regions with a free e2-micro.
- **Machine:** series E2, type `e2-micro`.
- **Boot disk:** Ubuntu, version **Ubuntu 24.04 LTS**, type **Standard persistent disk**, size **30 GB**.
  (The free tier covers 30 GB-months of standard disk.)
- **Firewall:** leave HTTP and HTTPS **unticked**.
- Leave the external IP on. The VM needs it to reach Gmail and Anthropic.

**Set a $1 budget alert** (do this now): Billing, then Budgets & alerts, then **Create budget**. Amount
$1, and keep the default email alerts. The free tier is not a promise that nothing is charged, for
example the external IP or more than 1 GB of outbound data a month may cost a little.

Connect with the console's **SSH** button for now (the browser window).

## 2. Tailscale, then close the public doors

On the VM:

```bash
curl -fsSL https://tailscale.com/install.sh | sh
sudo tailscale up --ssh
```

The first command downloads and runs Tailscale's install script from tailscale.com. Check it against
Tailscale's current Linux install page (<https://tailscale.com/kb/1031/install-linux>) before you run it
(**verify at set-up**).

The second command prints a link. Open it and sign in to your tailnet. Then publish the API:

```bash
sudo tailscale serve --bg 47615
tailscale serve status
```

Note the VM's name. Its address is `https://<vm-name>.<your-tailnet>.ts.net`. **Verify at set-up:** HTTPS
must be enabled for your tailnet in the Tailscale admin console (DNS page) for `tailscale serve` to work.

**Prove Tailscale SSH works before you close anything.** From your PC (with Tailscale on), run
`ssh <your-user>@<vm-name>`. It must connect.

Then delete the three default Google Cloud rules that let the whole internet in. Go to VPC network, then
Firewall, and delete:

- `default-allow-ssh`
- `default-allow-rdp`
- `default-allow-icmp`

Leave `default-allow-internal`. After this, only Tailscale reaches the VM.

**If Tailscale breaks and you are locked out:** the console's browser SSH button connects from Google's
own range, not from your IP, so "your IP" will not work. In the same Firewall page, add a rule named
`temp-ssh` that allows `tcp:22` from `35.235.240.0/20` (the range Google's browser SSH and Identity-Aware
Proxy use). Use the console's SSH button, fix Tailscale, then **delete `temp-ssh`**.

**Tailscale SSH and `sudo`.** If `sudo` asks for a password you don't have in a Tailscale SSH session,
give your Linux user a sudoers drop-in. On the VM, run:

```bash
echo '<your-user> ALL=(ALL) NOPASSWD:ALL' | sudo tee /etc/sudoers.d/90-tailscale-ssh
sudo chmod 0440 /etc/sudoers.d/90-tailscale-ssh
sudo visudo -cf /etc/sudoers.d/90-tailscale-ssh
```

`visudo -cf` must say the file parsed OK; if it doesn't, delete the file rather than leave a broken one.
Replace `<your-user>` with the Linux user you SSH in as. That line grants passwordless root to that
user, so use it only for the owner's own account.

## 3. Run the set-up script

```bash
sudo apt-get update && sudo apt-get install -y git
git clone https://github.com/Allainnopro/pocket-assistant.git
sudo bash pocket-assistant/deploy/setup.sh
```

This downloads the code from the public GitHub repository and runs its script as root. It is your own
repository; look at `deploy/setup.sh` first if you want to see what it does.

It installs what is needed, creates the `pocket` user, the data folder `/var/lib/pocket-assistant/` (only
`pocket` can open it), a 1 GB swap file, the code in `/opt/pocket-assistant` and the service. You can run
it again safely. **It enables the service (it starts at boot) but does not start it now, so do not reboot
the VM before step 7.** (You can delete the `pocket-assistant` folder you
cloned in your home folder afterwards; the real copy is in `/opt`.)

Before the first start, the data folder needs `config.toml`, `profile.toml` and `assistant.db` (step 5 of
the move). In `config.toml`:

```toml
[storage]
db_path = "/var/lib/pocket-assistant/assistant.db"
[paths]
profile = "/var/lib/pocket-assistant/profile.toml"
[api]
tailnet_host = "<vm-name>.<your-tailnet>.ts.net"
tailnet_login = "you@example.com"   # your Tailscale login
```

`config.example.toml` shows where each goes. Files copied in must belong to `pocket`:


```bash
sudo chown -R pocket:pocket /var/lib/pocket-assistant
sudo chmod 700 /var/lib/pocket-assistant
sudo chmod 600 /var/lib/pocket-assistant/secrets.json   # only if it exists
```

## 6. Secrets on the VM

(Steps 4 and 5, stopping the engine on your PC and copying your files over, are in
[The move](#the-move-your-pc-and-laptop-steps) below.)

Always run these as `pocket` (`sudo -u pocket`). Run as root, they would create a secrets file the service
cannot read. If you see a message about `chmod 600`, do what it says.

First create a **new** Gmail App Password for the VM at <https://myaccount.google.com/apppasswords>. Then:

```bash
sudo -u pocket /opt/pocket-assistant/.venv/bin/assistant --config /var/lib/pocket-assistant/config.toml set-key gmail
sudo -u pocket /opt/pocket-assistant/.venv/bin/assistant --config /var/lib/pocket-assistant/config.toml set-key anthropic
```

Paste each at the hidden prompt. Gmail is tested before it is saved. The keys are stored in
`/var/lib/pocket-assistant/secrets.json`.

To connect a device, show a pairing code (the same way, as `pocket`):

```bash
sudo -u pocket /opt/pocket-assistant/.venv/bin/assistant --config /var/lib/pocket-assistant/config.toml pair
```

Google may send a **security alert** at the first Gmail sign-in from the VM, because it is a US data
centre. Open the alert and confirm it was you.

## 7. Start it and check

```bash
sudo systemctl start pocket-assistant
sudo systemctl status pocket-assistant
sudo -u pocket /opt/pocket-assistant/.venv/bin/assistant --config /var/lib/pocket-assistant/config.toml auth
sudo tail -n 50 /var/lib/pocket-assistant/logs/engine.log
```

Then open `https://<vm-name>.<your-tailnet>.ts.net/api/today` from a device on your tailnet. To stop:
`sudo systemctl stop pocket-assistant` (a job in progress finishes first, up to 150 seconds).

## The move: your PC and laptop steps

These are steps 4, 5 and 8-10 of the move. Steps 4-5 come before step 6, and 8-10 after step 7.

**Step 4, on the PC: make sure the old engine cannot start.**

1. Quit the old Pocket Assistant app.
2. Turn off *Start with Windows* (tray menu).
3. Check that `engine.lock` (next to your `assistant.db`) is gone and no `python` engine is running
   (Task Manager).

**Step 5, copy your files over Tailscale.** From the PC, copy `assistant.db`, `profile.toml` and
`config.toml` to the VM (for example `scp` them into your home folder there), then move them in:

```bash
sudo mv ~/assistant.db ~/profile.toml ~/config.toml /var/lib/pocket-assistant/
```

Edit `/var/lib/pocket-assistant/config.toml`: `db_path`, the profile path and `tailnet_host` as shown in
step 3. Then give the files to `pocket` (the `chown`/`chmod` lines above).

**Step 8, connect the PC and make it the backup keeper.**

1. Install the new app on the PC and connect it with a pairing code (`pair`, step 6).
2. On the VM, find the PC's device id:

   ```bash
   sudo -u pocket /opt/pocket-assistant/.venv/bin/assistant --config /var/lib/pocket-assistant/config.toml devices
   ```

3. In `/var/lib/pocket-assistant/config.toml` set `[backup] keeper_device = <that id>`, then
   `sudo systemctl restart pocket-assistant`. The app tries again each day and when it reconnects, so it
   picks this up without a restart.

**Step 9, connect the laptop.** Install the new app and connect. Its old key should work because the
database came along. If it had to pair again, run `devices` as above and
`... assistant --config /var/lib/pocket-assistant/config.toml devices revoke <old id>` for its old entry.

**Step 10, clean up.**

- Revoke the PC's old Gmail App Password (<https://myaccount.google.com/apppasswords>) and delete it from
  the PC's Credential Manager.
- Keep the PC's Anthropic key for development only (see Development in the main `README.md`).
- Delete the PC's old `assistant.db` once the first backup has downloaded and verified.

## Updating

```bash
sudo bash /opt/pocket-assistant/deploy/update.sh
```

It pulls the newest code, installs it and restarts the service.

### Updating to the universal profile

The profile now holds several levels and several homes, and the opportunity kinds changed. The new code
reads `profile.toml` more strictly, and `update.sh` restarts the engine itself, so check the file and keep a
copy of the database *before* you update. In this order:

1. Make a safety copy of the database (see "Backups and restoring one" below to restore it):
   `sudo -u pocket cp /var/lib/pocket-assistant/assistant.db /var/lib/pocket-assistant/assistant.db.before-universal`
2. Pull and install the new code without restarting yet:
   `sudo git -C /opt/pocket-assistant pull --ff-only` then
   `sudo /opt/pocket-assistant/.venv/bin/pip install -e /opt/pocket-assistant`
3. Check your live profile loads under the new rules:
   `sudo -u pocket /opt/pocket-assistant/.venv/bin/python -c "from assistant.profile import load_profile; load_profile('/var/lib/pocket-assistant/profile.toml')"`
   Nothing printed means it is fine. If it prints an error, fix `/var/lib/pocket-assistant/profile.toml`
   (the error says what to write) and run this check again. Keep the home's name as it is in the old file:
   old database rows tagged `HCMC` match a home named "HCMC" in any capitals, but not a renamed home.
4. Restart on the new code: `sudo bash /opt/pocket-assistant/deploy/update.sh` (it pulls again, which does nothing new).
5. No re-rank is needed: the migration keeps every score as it was, and the engine re-ranks by itself whenever
   `profile.toml` changes. (`assistant rescore` refuses to run while the engine is running; to re-rank by hand,
   use the **Rescore** button in the dashboard's Settings instead.)
6. Rebuild and copy both viewer apps (PC and laptop).

An old app shows a refused save on the Profile tab until it is updated.

### Updating to the desktop agent

The desktop agent adds the command bar on the PC and laptop. The engine side is one new table and one optional key.

1. Update as usual: `sudo bash /opt/pocket-assistant/deploy/update.sh`. On restart the engine applies
   migration v11 by itself: a new `commands` table (the bar's history). Existing data is not changed.
2. Optional: set a YouTube key so "play ..." commands open the first matching video. Without a key, YouTube
   commands open the YouTube search page instead and say why.
   `sudo -u pocket /opt/pocket-assistant/.venv/bin/assistant --config /var/lib/pocket-assistant/config.toml set-key youtube`
   To create the key (verify at set-up; Google's console changes): Google Cloud Console, then APIs & Services,
   enable "YouTube Data API v3", then Credentials, create an API key, and restrict it to that API.
3. Rebuild and copy both viewer apps (PC and laptop). The bar's hotkey defaults to Ctrl+Alt+J; change it
   per computer in Settings.

### Setting up Telegram (M6 part 2a)

1. Update the engine (`sudo bash /opt/pocket-assistant/deploy/update.sh`). The first start runs migration v12 by
   itself: a new `telegram_alerts` table (what was already alerted). Existing data is not changed.
2. In Telegram, open @BotFather, send `/newbot`, and pick a name and a username ending in `bot`. BotFather
   answers with the bot token (digits, a colon, 35 more characters). Keep it secret: it controls the bot.
3. Save it on the VM at the hidden prompt (never paste it into a chat, a file or a command line):
   `sudo -u pocket /opt/pocket-assistant/.venv/bin/assistant --config /var/lib/pocket-assistant/config.toml set-key telegram`
4. Restart the engine so the bot starts: `sudo systemctl restart pocket-assistant`. The log says
   "telegram bot started".
5. In the dashboard: Settings, then Telegram, then Pair. Send the `/start <code>` it shows to your bot within 10
   minutes, from your own private chat. The bot answers "Paired" and from then on talks only to that chat.
6. Try `/status`. Urgent emails and deadlines (0 to 2 days away, starred or "for you") now arrive there;
   deadline alerts wait between 23:00 and 07:00.

To pair a different chat, press Unpair in Settings and pair again. A new token (BotFather `/revoke`) needs
`set-key telegram` and a restart.

### Setting up Spotify (play commands start the song)

Needs Spotify Premium on the account that owns the developer app.

1. Update the engine (`sudo bash /opt/pocket-assistant/deploy/update.sh`).
2. At https://developer.spotify.com/dashboard, sign in with your Spotify account and create an app:
   any name and description, Redirect URI exactly `http://127.0.0.1:8888/callback`, API: Web API.
   In the app's Settings, under User Management, add your own Spotify account if it isn't listed.
3. Copy the app's **Client ID** (32 characters; it is not a secret). On the VM, add it to the config:
   `sudo -u pocket nano /var/lib/pocket-assistant/config.toml`, then at the end:
   ```toml
   [spotify]
   client_id = "<your Client ID>"
   ```
4. Restart: `sudo systemctl restart pocket-assistant`.
5. Sign in once:
   `sudo -u pocket /opt/pocket-assistant/.venv/bin/assistant --config /var/lib/pocket-assistant/config.toml spotify login`
   Open the link it prints in your laptop's browser and approve. The browser lands on a
   `http://127.0.0.1:8888/callback?...` page that doesn't load: copy that whole address and paste it at the
   hidden prompt.
6. Settings shows Spotify as "Connected · sign in again by <date>" (Spotify's sign-in lasts 6 months; run step 5
   again before then). Rebuild the viewer apps, open Spotify on the laptop, and try `play Skyfall on Spotify`.

### Using remote mode (M6 part 2b)

1. Update the engine (migration v13 adds a remote-mode flag per device and a source per command), then rebuild
   both viewer apps.
2. On the laptop: tray icon → tick **Remote mode (Telegram)**, or Settings → Desktop agent → Remote mode **On**.
   While it is on, Windows doesn't go to sleep (the screen still turns off).
3. Send the bot a normal message, e.g. `play Skyfall by Adele on Spotify` or `open Downloads`. The bot answers
   "Sent to <laptop name>", the laptop's bar shows "From Telegram" with the result, and the result comes back to
   the chat. Add `on <name>` to pick a machine when both are in remote mode.
4. Only harmless commands run remotely; closing apps or arranging windows answers "That needs a confirm at the
   laptop". A command no machine takes within a minute expires and the bot says so.

### Alerts where you are, and reports (M6 part 2c)

1. Update the engine (migration v14 adds `devices.active_at` and a `reports_sent` table), then rebuild both apps.
2. Each app tells the engine once a minute whether that computer had keyboard or mouse input in the last 5 minutes
   (only the time, never what was typed). If one did, you count as "at a PC" and that computer is the target.
3. At a PC: deadline alerts and reports pop up in the bar bottom-right without taking focus, and hide after
   8 seconds; a report has an **Open** button for the dashboard. Away: they go to Telegram. Urgent emails go to both.
4. Reports: morning briefing at 07:30, evening wrap-up at 21:30, weekly review on Sunday at 20:00 (Ho Chi Minh City
   time). Each goes once; if the engine was down at that time it goes later the same day (week), never the next.
   Nothing between 23:00 and 07:00.

### Claude Code from the bar (M7 part a)

1. Update the engine (no migration), then rebuild the laptop app.
2. Install the Claude Code program on the laptop with the official installer, in PowerShell:
   `irm https://claude.ai/install.ps1 | iex`
   Open a new terminal and check `claude --version`. If `claude` isn't found, its folder isn't on PATH yet: see
   "Fix your PATH" on https://code.claude.com/docs/en/setup.
3. Sign in once with your Pro/Max subscription: run `claude` in any folder and follow the browser sign-in, choosing
   your subscription account. Don't set `ANTHROPIC_API_KEY`; the app removes it from sessions anyway, so they always
   use the subscription.
4. Quit the tray app and start it again, so it sees the new PATH.
5. Sidebar → Agent → **Projects**: set your projects folder (for example `C:\Users\you\Projects`) and press
   "Use this folder". Every folder inside it is a project; create new ones there, or delete one (it goes to the
   Recycle Bin after you type its name).
6. Press the hotkey and type, for example, `claude: add a dark mode toggle in pocket-assistant` (or name any folder's
   full path, at the laptop only). The bar shows the
   folder and the rewritten prompt; Enter opens Claude Code in a new terminal window there. The laptop stays awake
   until that window closes. Each time Claude finishes a reply, a report comes to the bar if you're at the laptop,
   otherwise to Telegram.

## Backups and restoring one

The engine saves a copy every night at 03:00 (Ho Chi Minh City time) to
`/var/lib/pocket-assistant/backups/assistant-YYYY-MM-DD.db.gz`, and keeps the newest 7. Your PC keeps its
own copies too.

To restore (this replaces the current database):

```bash
sudo gunzip -t /var/lib/pocket-assistant/backups/assistant-2026-11-26.db.gz && echo "backup is intact"
sudo systemctl stop pocket-assistant
sudo -u pocket cp /var/lib/pocket-assistant/assistant.db /var/lib/pocket-assistant/assistant.db.before-restore
sudo -u pocket sh -c 'gunzip -c /var/lib/pocket-assistant/backups/assistant-2026-11-26.db.gz > /var/lib/pocket-assistant/assistant.db'
sudo systemctl start pocket-assistant
```

Change the date to the backup you want (in both commands). Stop if the first command prints an error. To restore from a copy on your PC, copy the `.db.gz` into the
`backups` folder over Tailscale first (`chown pocket:pocket` it).

## After 48 hours

Open Billing, then Reports, and check the cost for the VM, its disk and its IP. Anything above $0 is
worth understanding before the month ends (the $1 alert should catch it). **Verify at set-up:** the free
tier's coverage of the external IP is not confirmed.
