# Ambient Assistant

An AI assistant you text. It ingests your Gmail, Calendar, and phone location into one
timeline, answers from it, drafts email, books things via a browser agent, and nudges you
proactively.

```
SMS  ->  /webhooks/sms  ->  agent loop (Claude + tools)  ->  SMS reply

Gmail push / poll  ->  \
Calendar watch / poll ->  timeline_items  ->  agent tools + proactivity sweep
/ingest/location    ->  /
```

## Stack

FastAPI · Postgres + pgvector · Anthropic SDK · Twilio SMS · Google OAuth (Gmail + Calendar,
multi-account) · Playwright (computer use). No GPU, no self-hosted models. Tables created on
boot; Alembic in Phase 1.

## Setup

Prereqs: Python 3.11+, Docker, an [ngrok](https://ngrok.com) account, and accounts with
Anthropic, Twilio, and Google Cloud.

```bash
python -m venv .venv
.venv\Scripts\activate           # Windows;  source .venv/bin/activate on macOS/Linux
pip install -e ".[dev]"
python -m playwright install chromium   # for the reservation-booking action
cp .env.example .env             # then fill it in
```

Start Postgres:

```bash
docker compose up -d
```

Run the app:

```bash
uvicorn app.main:app --reload --port 8000
```

Expose it (new terminal):

```bash
ngrok http 8000
```

Put the `https://…ngrok…` URL into `.env` as `PUBLIC_BASE_URL`, and set
`GOOGLE_REDIRECT_URI` to `<that URL>/oauth/google/callback`. Restart uvicorn.

### Twilio — SMS

Buy a number, then set its **A message comes in** webhook to
`https://<ngrok>/webhooks/sms` (HTTP POST). Put the number in `.env` as
`TWILIO_FROM_NUMBER` and your mobile as `OWNER_PHONE` (E.164, e.g. `+14155550123`).

### Twilio — WhatsApp (sandbox)

1. Console → **Messaging → Try it out → Send a WhatsApp message**
2. From your phone's WhatsApp, send the `join <code>` phrase to `+1 415 523 8886`
3. Set the sandbox **"When a message comes in"** webhook to
   `https://<ngrok>/webhooks/whatsapp`
4. `.env`: `WHATSAPP_FROM=whatsapp:+14155238886`, `PRIMARY_CHANNEL=whatsapp`

Same `OWNER_PHONE`. The SMS and WhatsApp webhooks share one handler; replies go back on
whichever channel the message came in on. Proactive nudges use `PRIMARY_CHANNEL`.

> WhatsApp only allows free-form business-initiated messages within 24h of the user's last
> message; outside that window production needs an approved template. The engine logs a
> warning for now — templating is a pre-launch task.

### Google

In Google Cloud: create an OAuth **Web application** client, enable the Gmail API and
Google Calendar API, add `<ngrok>/oauth/google/callback` as an authorized redirect URI,
and add yourself as a test user on the consent screen. Put the client id/secret in `.env`.

Then visit `https://<ngrok>/oauth/google/start` and approve — repeat for **each** Google
account you want ingested. Connecting an account kicks off a backfill of the last
`GMAIL_BACKFILL_DAYS` (default 90).

## Ingestion

Everything the assistant reads lives in one table, `timeline_items`.

```bash
python -m scripts.sync_google              # poll all accounts + renew push channels
python -m scripts.sync_google --no-watches # poll only
```

Wire `sync_google` to cron every ~10-15 min. **Push** (lower latency) is optional and
layered on top:

- **Gmail** — needs a Pub/Sub topic. Set `GOOGLE_PUBSUB_TOPIC=projects/<p>/topics/<t>`, grant
  `gmail-api-push@system.gserviceaccount.com` the Publisher role, add a push subscription to
  `https://<domain>/webhooks/gmail?token=<INGEST_TOKEN>`.
- **Calendar** — needs a verified public HTTPS domain (Google Cloud → Domain verification).
  Once `PUBLIC_BASE_URL` is `https://` and verified, `sync_google` registers the channel.

Until you have a verified domain, polling covers both.

### Location

`POST /ingest/location` with header `X-Ingest-Token: <INGEST_TOKEN>` and body
`{"lat":..., "lon":..., "accuracy":..., "source":"shortcut"}`. Drive it from an iOS/Android
Shortcut automation, OwnTracks, or a WhatsApp location pin (once WhatsApp is wired). Coords
are reverse-geocoded via OSM Nominatim. The `where_is_the_user` tool reads the latest fix.

## Use

Text your Twilio number:

- "what's on my calendar tomorrow?"
- "did Sam ever reply about the deck?"
- "draft a reply to Priya saying I'll have the SOW Friday"
- "book us dinner Thursday at 7 near 210 Bryant St"
- "order me thai food to the office"
- "book 2 movie tickets near me tonight"

## Demo mode (no Google needed)

For the pitch demo, run against a seeded inbox + calendar and the local mock booking site
instead of real Google:

```bash
# in .env
CONTEXT_SOURCE=synthetic
WEB_ACTION_HEADLESS=false          # show the browser so it's filmable
```

```bash
python -m scripts.seed_demo        # loads the demo scenario for OWNER_PHONE
uvicorn app.main:app --reload --port 8000
```

The scenario (`app/context/scenarios.py`) seeds `timeline_items` (source `seed`) covering all
four demo beats. The `book_reservation` / `order_food` / `book_movie` tools drive a real
Chromium against `/mock/resy`, `/mock/food`, `/mock/movies` — self-contained fake sites — so
the action flows are reproducible across takes.

## Proactivity engine

Runs on a clock, not on a request. `triggers → detectors → candidates → decision policy →
outputs`.

```bash
python -m scripts.run_sweep --dry-run     # detect + decide, print, don't send
python -m scripts.run_sweep               # send SMS nudges, hold the rest
python -m scripts.send_digest             # bundle held items into one SMS
python -m scripts.run_sweep --at 2026-09-17T15:45   # simulate a clock (meeting prep)
```

Wire `run_sweep` to cron (~every 15 min) and `send_digest` to a morning slot.

- **Detectors** (`app/proactivity/detectors.py`) — `promise_made`, `deadline_from_email`,
  `awaiting_reply`, `meeting_prep`. Heuristic and deterministic; a small-model detector drops
  in with the same signature.
- **Decision policy** (`policy.py`) — value vs. noise, dedup by `subject_key` over the last 7
  days, max 3 SMS nudges / 24h (rest fall to the digest), always buzz on a deadline < 24h.
- Nudges are also written to the message history, so replying "yes, draft it" flows through
  the normal agent loop.

On the demo scenario the sweep produces the beat-4 nudge:
*"You owe Sam Okafor the board deck by tomorrow. Sam just asked for an update. Want me to
draft it?"*

## Test

```bash
pytest
```

Tests use a fake Anthropic client and fake Google readers — no network, no keys needed.
`test_web_action` drives a real headless Chromium against the mock sites (skipped if Chromium
isn't installed).

## Layout

```
app/
  main.py              FastAPI app + table creation
  config.py  db.py  models.py  users.py
  agent/               loop.py · tools.py · prompts.py
  context/
    base.py            ContextProvider protocol + EmailHit / CalEvent / LocationView
    provider.py        TimelineProvider - reads timeline_items, writes drafts/events
    ranking.py         email query scoring
    scenarios.py       the demo dataset (seeds timeline_items)
  ingest/
    timeline.py        upsert/query helpers + adapters
    google_api.py      Gmail/Calendar API wrappers (network)
    google_sync.py     backfill + incremental sync logic (network-free, takes readers)
    watches.py         register/renew Gmail Pub/Sub + Calendar push channels
    location.py        record ping + OSM reverse geocode
    run.py             per-account orchestration
  integrations/        google_oauth.py · gmail.py · gcal.py · twilio_client.py · web_action.py
  mock/                resy.html · food.html · movies.html
  proactivity/         detectors.py · policy.py · engine.py
  routes/
    sms.py oauth.py mock.py health.py
    ingest.py          /webhooks/gmail · /webhooks/calendar · /ingest/location
scripts/
  seed_demo.py         seed the demo timeline
  sync_google.py       poll accounts + renew watches (cron)
  run_sweep.py         one proactivity sweep
  send_digest.py       bundle held items into one SMS
```

## Notes / limitations

- Twilio webhook returns immediately; the reply is sent from a background task after the
  model finishes. Fine for one user, not for scale (Phase 5).
- Message history is the last 10 turns as plain text. Tool call transcripts are not
  persisted yet.
- OAuth tokens are stored in plaintext in Postgres. Encrypt at rest before anyone but you
  uses this.
- `web_action.py` is snapshot-driven (text, not screenshots) and tuned for the mock site.
  Real-world sites need retry/verification hardening and a GUI-grounding model (Phase 4).
