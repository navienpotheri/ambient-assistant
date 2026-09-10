# Ambient Assistant — Phase 0

An AI assistant you text. It answers from your Gmail and Google Calendar, and can draft
(never send) email. One user — you.

```
SMS  ->  /webhooks/sms  ->  agent loop (Claude + tools)  ->  SMS reply
                                   |
                     search_email / get_calendar / draft_email  ->  Google APIs
```

**Phase 0 exit criterion:** you text a question and get a useful answer grounded in your mail.

## Stack

FastAPI · Postgres (pgvector image, for Phase 1) · Anthropic SDK · Twilio SMS ·
Google OAuth. Tables are created on boot; Alembic comes in Phase 1.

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

### Twilio

Buy a number, then set its **A message comes in** webhook to
`https://<ngrok>/webhooks/sms` (HTTP POST). Put the number in `.env` as
`TWILIO_FROM_NUMBER` and your mobile as `OWNER_PHONE` (E.164, e.g. `+14155550123`).

### Google

In Google Cloud: create an OAuth **Web application** client, enable the Gmail API and
Google Calendar API, add `<ngrok>/oauth/google/callback` as an authorized redirect URI,
and add yourself as a test user on the consent screen. Put the client id/secret in `.env`.

Then visit `https://<ngrok>/oauth/google/start` in a browser and approve.

## Use

Text your Twilio number:

- "what's on my calendar tomorrow?"
- "did Sam ever reply about the invoice?"
- "draft a reply to the last email from Priya saying I'll have it Friday"
- "book us dinner Thursday at 7 near 210 Bryant St"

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

The scenario (`app/context/scenarios.py`) covers all four demo beats: a Priya SOW thread, a
deck promised to Sam by Friday, a lease reminder, a flight confirmation, and a calendar with
room Thursday evening. The `book_reservation` tool drives a real Chromium against
`/mock/resy` — a self-contained fake reservation site — so the booking flow is reproducible
across takes.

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

Tests use a fake Anthropic client — no network, no keys needed. `test_web_action` drives a
real headless Chromium against the mock site (skipped if Chromium isn't installed).

## Layout

```
app/
  main.py              FastAPI app + table creation
  config.py            env-backed settings
  db.py  models.py     SQLAlchemy engine and models
  users.py             owner lookup
  agent/
    loop.py            the tool-calling loop
    tools.py           tool specs + dispatch
    prompts.py         system prompt
  context/
    base.py            ContextProvider protocol + EmailHit / CalEvent
    google_provider.py real Gmail + Calendar
    synthetic_provider.py  seeded demo data (search, events, drafts)
    scenarios.py       the demo dataset
  integrations/
    google_oauth.py    OAuth flow + credential refresh
    gmail.py  gcal.py  Gmail search / draft, Calendar list
    twilio_client.py   send SMS, validate webhook signature
    web_action.py      computer-use loop (Claude + Playwright over an a11y snapshot)
  mock/resy.html       self-contained fake reservation site for the demo
  proactivity/
    detectors.py       signal detectors over the timeline
    policy.py          value-vs-noise / dedup / rate-limit gate
    engine.py          the sweep + morning digest
  routes/
    sms.py             inbound webhook -> background task -> reply
    oauth.py           /oauth/google/start + /callback
    mock.py            serves /mock/resy
    health.py          / and /health
scripts/
  seed_demo.py         seed the synthetic inbox + calendar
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
