# Connecting Gmail, Calendar, WhatsApp, Instagram and your phone

Run all of this **on your own computer** (needs a browser and your phone).
Never paste tokens or secrets into chat or commit them; keep them in
`~/.openjarvis/config.toml` or environment variables.

Prefix every `jarvis ...` command with `uv run` (from the repo folder), or run
`source .venv/bin/activate` first.

Status: Gmail, Calendar, WhatsApp and Twilio SMS are steps taken from this
repo's docs and source. They were **not tested** here. Instagram has no
built-in support (see section 4). Voice calls are not supported (see section 5).

---

## 1. Gmail

### Option A: App password (simplest, read-only)
1. Turn on 2-Step Verification: https://myaccount.google.com/signinoptions/two-step-verification
2. Create an App Password for "Mail": https://myaccount.google.com/apppasswords
3. Make sure IMAP is enabled: Gmail > Settings > Forwarding and POP/IMAP
4. Run:
   ```bash
   uv run jarvis connect gmail_imap
   ```
   Enter your email and the 16-character app password.

### Option B: Google OAuth (shared with Calendar, see section 2)
Do the Google Cloud setup in section 2, then:
```bash
uv run jarvis connect gmail
```
A browser window opens for consent. Tokens are saved under `~/.openjarvis/connectors/`.

---

## 2. Google Calendar

1. Create or choose a project: https://console.cloud.google.com/projectcreate
2. Enable the **Google Calendar API** (and **Gmail API** if using Option B above):
   - https://console.cloud.google.com/apis/library/calendar-json.googleapis.com
   - https://console.cloud.google.com/apis/library/gmail.googleapis.com
3. Credentials > Create Credentials > **OAuth 2.0 Client ID** > type **Desktop app**.
   Copy the Client ID and Client Secret.
4. OAuth consent screen > **Test users** > add your own Gmail address.
5. On the OAuth client, add the redirect URI: `http://localhost:8789/callback`
6. Run:
   ```bash
   uv run jarvis connect gcalendar
   ```
   Paste the Client ID and Secret when asked. The browser opens for consent.

Check what is connected:
```bash
uv run jarvis connect --list
```

Troubleshooting: "Access blocked" means you skipped step 4.
`redirect_uri_mismatch` means you skipped step 5.

---

## 3. WhatsApp

### Option A: Your personal WhatsApp (QR code, Baileys bridge)
Requires Node.js 22+ (already present where `jarvis doctor` showed it).
WhatsApp has no official personal API, so this uses the WhatsApp Web
protocol. That is against WhatsApp's terms and can get the number banned.
A spare number is safer.

1. Add to `~/.openjarvis/config.toml`:
   ```toml
   [channel]
   default_channel = "whatsapp_baileys"

   [channel.whatsapp_baileys]
   assistant_name = "Jarvis"
   # true only if the assistant runs on its own dedicated WhatsApp number
   assistant_has_own_number = false
   ```
2. Start the channel (it prints a QR code):
   ```python
   from openjarvis.channels.whatsapp_baileys import WhatsAppBaileysChannel
   ch = WhatsAppBaileysChannel(assistant_name="Jarvis")
   ch.connect()
   ```
3. On your phone: WhatsApp > Settings > **Linked Devices** > Link a device > scan the QR.
4. Auth is saved in `~/.openjarvis/whatsapp_baileys_bridge/auth/`, so you only scan once.
5. Test by sending to yourself. Format: `<countrycode><number>@s.whatsapp.net`
   (e.g. `919876543210@s.whatsapp.net`):
   ```bash
   uv run jarvis channel send --channel-type whatsapp_baileys "919876543210@s.whatsapp.net" "Hello from Jarvis"
   ```

### Option B: Official WhatsApp Business Cloud API (no ban risk)
1. Create a Meta developer app with the WhatsApp product: https://developers.facebook.com/
2. Get a permanent **access token** and the **phone number ID**.
3. Config:
   ```toml
   [channel]
   default_channel = "whatsapp"

   [channel.whatsapp]
   access_token = "..."        # keep secret
   phone_number_id = "..."
   ```
4. Incoming messages need a public webhook, e.g. `ngrok http 9001`, then register
   `https://<your-ngrok-host>/webhooks/whatsapp` in the Meta dashboard.

---

## 4. Instagram: not supported out of the box

There is no Instagram connector or channel in OpenJarvis. Options:
- **Official route:** Instagram Messaging API via the Meta Graph API. It only
  works for an Instagram **Business/Creator** account linked to a Facebook Page,
  and a Meta app (with review for production). It can message people who
  contacted you. It cannot read your personal feed or all DMs.
  The repo's `messenger` channel (Facebook Messenger, page access token) is the
  closest starting point for a new `instagram` channel.
- **Not recommended:** scraping or unofficial login tools break often and can
  get the account banned.

Ask for a custom `instagram` channel if you want it built.

---

## 5. Phone number: updates by SMS (voice calls not supported)

OpenJarvis has no voice-call channel, so it cannot ring you. It can text you.

### Twilio SMS
1. Create a Twilio account and buy or verify a number: https://www.twilio.com/
   (a trial account can only text numbers you have verified).
2. Set environment variables (add to your shell profile; do not commit):
   ```bash
   export TWILIO_ACCOUNT_SID="..."
   export TWILIO_AUTH_TOKEN="..."
   export TWILIO_PHONE_NUMBER="+1XXXXXXXXXX"   # your Twilio number
   ```
3. Install the SDK: `uv pip install twilio`
4. Test (use your own number in E.164 format, e.g. `+919876543210`):
   ```bash
   uv run jarvis channel send --channel-type twilio_sms "+919876543210" "Jarvis test"
   ```
5. To text Jarvis back, expose the server and point Twilio's incoming-message
   webhook at `https://<public-url>/webhooks/twilio`.

Alternative: SendBlue (iMessage/SMS), documented in
`docs/user-guide/channels-and-connectors.md`.

For real phone calls you would need a custom Twilio Voice integration. That
is not in the repo today.

---

## 6. Scheduled updates

Once Gmail, Calendar and a messaging channel work, the `morning-digest-linux`
preset (a daily briefing from email and calendar) is the closest built-in match.
See `docs/user-guide/morning-digest.md`:
```bash
uv run jarvis init --preset morning-digest-linux --force
```
