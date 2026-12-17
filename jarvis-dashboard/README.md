# Jarvis dashboard (clap to wake, Hindi voice)

Run on **your own computer** (needs your microphone), then open the page in Chrome or Edge.

```bash
cd OpenJarvis
uv sync && uv pip install twilio
uv run python jarvis-dashboard/server.py      # http://localhost:8765
```
1. Open http://localhost:8765 and click **Jarvis चालू करें** once (browsers require a click to allow the mic).
2. Clap twice. Jarvis speaks your updates in Hindi, then asks if you want to ask anything and listens in Hindi.
3. Keep the tab open. Tune with the sensitivity slider; untick the box for single-clap mode (more false triggers).

Hindi voice: needs a `hi-IN` voice installed in your OS/browser (Windows, macOS, Android have one; many Linux setups don't).

## Real data (Gmail + Calendar)
`data/updates.json` ships as SAMPLE data. Fill it with your real data:
```bash
uv run jarvis connect gcalendar     # once, see ../SETUP-CONNECTIONS.md (also: jarvis connect gmail)
uv run python jarvis-dashboard/sync_updates.py             # one sync
uv run python jarvis-dashboard/sync_updates.py --every 15  # keep it fresh (+ --hindi for Hindi email summaries via jarvis serve)
```
Read-only calls: today's events from your calendars and unread important emails from the last 2 days.
WhatsApp and tasks can be added by hand in `data/manual.json` as `{"whatsapp":[{"from":"..","text":".."}],"tasks":["..."]}`.

## Questions answered by a model
Hindi answers come from the OpenJarvis server. Start it in another terminal: `uv run jarvis serve`
(it needs a model backend such as Ollama). Set `JARVIS_API_URL` / `JARVIS_MODEL` if not default.

## Phone calls in Hindi (Twilio)
Needs a Twilio account + number, and a public HTTPS URL to the server (e.g. `ngrok http 8765`).
```bash
export TWILIO_ACCOUNT_SID=... TWILIO_AUTH_TOKEN=... TWILIO_PHONE_NUMBER=+1...
export MY_PHONE_NUMBER=+91...   JARVIS_PUBLIC_URL=https://<your-ngrok-host>
uv run python jarvis-dashboard/server.py        # (same env vars set)
uv run python jarvis-dashboard/call_me.py       # rings you
```
Twilio trial accounts can only call numbers you verified. Webhooks reject requests without a valid Twilio signature.
Answers you speak on the call are logged to `data/call_answers.jsonl`.
