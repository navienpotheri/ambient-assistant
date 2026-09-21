from __future__ import annotations

from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict

GOOGLE_SCOPES = [
    "openid",
    "https://www.googleapis.com/auth/userinfo.email",
    "https://www.googleapis.com/auth/gmail.readonly",
    "https://www.googleapis.com/auth/gmail.compose",
    "https://www.googleapis.com/auth/calendar.events",
    "https://www.googleapis.com/auth/documents",
    "https://www.googleapis.com/auth/spreadsheets",
    "https://www.googleapis.com/auth/presentations",
    "https://www.googleapis.com/auth/tasks",
]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    app_env: str = "dev"
    public_base_url: str = "http://localhost:8000"
    database_url: str = "postgresql+psycopg://assistant:assistant@localhost:5432/assistant"
    session_ttl_days: int = 30

    anthropic_api_key: str = ""
    # Switched from claude-sonnet-5 at the user's explicit request to cut cost - verified
    # live first (5 representative real queries: 4/5 picked the exact right tool, the 5th
    # asked a reasonable clarifying question instead of guessing an ambiguous destination).
    # Revert by changing just this value if reply quality noticeably regresses in practice.
    anthropic_model: str = "claude-haiku-4-5-20251001"
    # The browser-driving step loop (app/integrations/web_action.py) already runs at
    # effort="low" - it's a mechanical "pick one action from this numbered list" decision,
    # not open-ended conversation, and a real order can easily take 15-35 of these calls. A
    # cheap, fast model here matters a lot more for cost than for the main assistant.
    web_action_model: str = "claude-haiku-4-5-20251001"

    # "google" syncs real Gmail/Calendar; "synthetic" runs on the seeded demo dataset.
    # Both read from the same timeline table.
    context_source: str = "google"

    # Ingestion.
    gmail_backfill_days: int = 90
    calendar_backfill_days: int = 30
    google_pubsub_topic: str = ""  # projects/<proj>/topics/<topic> - for Gmail push
    ingest_token: str = ""  # shared secret for /ingest/* and /webhooks/* endpoints
    nominatim_url: str = "https://nominatim.openstreetmap.org"
    nominatim_user_agent: str = "ambient-assistant/0.1 (beta)"

    # IANA name, e.g. "Asia/Kolkata" - the user's own local time. Calendar writes send this
    # to Google alongside dateTime, since a naive "2026-09-15T15:00:00" from the agent is
    # ambiguous to Google's API without it (it 400s on "missing time zone definition").
    user_timezone: str = "Asia/Kolkata"

    # Computer-use action agent. 18 was tuned against the lightweight local mock sites (a
    # full flow completes in ~6-8 steps there); a real, JS-heavy production site like Swiggy
    # needs meaningfully more room (address-picker modals, category navigation, search,
    # menu browsing) - confirmed live, a real order ran out of steps at 18 before reaching
    # the cart. Raised again to 55 after a real run legitimately used all 35 on genuine
    # progress (address set, item added to cart, reached checkout) rather than thrashing,
    # then had to redo the whole flow after a Swiggy-side cart/outlet inconsistency emptied
    # the cart at checkout - needs enough room left to recover from a hiccup like that too.
    web_action_headless: bool = True
    web_action_max_steps: int = 55

    # Browserbase - hosted remote browser with persistent contexts (cookies/login survive
    # across separate sessions) and a live-view URL a human can open to watch or take over.
    # Empty = falls back to local headless Playwright (fine for the mock sites in tests, not
    # for anything needing a real logged-in account, like Swiggy ordering). See
    # app/integrations/web_action.py.
    browserbase_api_key: str = ""
    browserbase_project_id: str = ""
    # ISO 3166-1 alpha-2 country to pin the Browserbase session's egress IP to (e.g. "IN") -
    # Swiggy geo-blocks by IP, so without this it shows "not serviceable at this location"
    # before the user can even log in. Empty = no proxy (default egress). Requires a paid
    # Browserbase plan - proxies 402 on the free tier - so this stays unset until upgraded.
    browserbase_proxy_country: str = ""
    # Where Browserbase actually runs the browser's compute, distinct from the proxy's egress
    # country above. Confirmed live (2026-09-21): sessions defaulted to "us-west-2" even while
    # every site we automate is India-only - every keystroke/frame in the live-view login
    # handoff, and every step of the agent's own driving loop, paid a US round trip on top of
    # the India proxy hop. Reported as "cursor blinking, no keyboard" during a real login
    # attempt. "ap-southeast-1" (Singapore) is the closest option the API offers to India.
    browserbase_region: str = "ap-southeast-1"

    # Proactivity engine.
    proactivity_max_per_day: int = 5
    # Above this value, an *actionable* candidate (see Candidate.actionable) gets the work
    # done - a Gmail draft created - rather than just asked about. Deliberately higher than
    # nudge_threshold: taking a real action needs more confidence than sending a text.
    proactivity_queued_action_threshold: float = 0.85
    proactivity_dedup_days: int = 7
    proactivity_nudge_threshold: float = 0.75
    proactivity_digest_floor: float = 0.40
    proactivity_prep_window_hours: int = 3

    twilio_account_sid: str = ""
    twilio_auth_token: str = ""
    twilio_from_number: str = ""
    validate_twilio_signature: bool = True

    # WhatsApp (Twilio). Sandbox default number is +14155238886.
    whatsapp_from: str = ""  # e.g. "whatsapp:+14155238886"

    # WhatsApp (Meta Cloud API) - the free path; no Twilio account needed.
    meta_whatsapp_token: str = ""  # temporary or system-user access token
    meta_whatsapp_phone_number_id: str = ""  # from the app's WhatsApp > API Setup page
    meta_whatsapp_verify_token: str = ""  # a string you invent; must match the webhook config
    meta_graph_version: str = "v21.0"
    # The actual dialable number (e.g. "+15556672323") - meta_whatsapp_phone_number_id above is
    # an opaque Graph API resource id, not a number a wa.me link or a human can use. Confirmed
    # live via GET /{phone_number_id}?fields=display_phone_number - not derivable from the id.
    # Used to build the "start chatting on WhatsApp" deep link on the onboarding welcome page.
    whatsapp_display_number: str = ""

    # A Meta-approved message template, used instead of free-form text for proactive sends
    # once the 24h customer-service window has closed (see app/proactivity/engine.py). Empty
    # = not configured yet; proactive sends outside the window will keep failing (and
    # retrying every sweep) until a template is approved and its name set here.
    whatsapp_proactive_template_name: str = ""
    whatsapp_proactive_template_lang: str = "en"

    # Slack - Events API webhook shape matches Meta WhatsApp's. Per-workspace install (see
    # app/routes/slack_oauth.py) - slack_bot_token below is a fallback for the pre-multi-
    # tenant single-workspace deployment; new connects go through OAuth and store their own
    # bot token in the slack_installs table instead.
    slack_bot_token: str = ""  # xoxb-... from OAuth & Permissions, after adding im:history/im:read
    slack_signing_secret: str = ""  # from Basic Information > App Credentials - one per Slack App
    slack_client_id: str = ""  # from Basic Information > App Credentials
    slack_client_secret: str = ""
    slack_redirect_uri: str = "http://localhost:8000/oauth/slack/callback"

    # Which channel the proactivity engine sends on: "sms" | "whatsapp" | "meta_whatsapp" | "slack".
    primary_channel: str = "sms"

    assistant_name: str = "Caff2"

    owner_phone: str = ""
    owner_email: str = ""

    google_client_id: str = ""
    google_client_secret: str = ""
    google_redirect_uri: str = "http://localhost:8000/oauth/google/callback"

    # Uber Ride Request deep links - self-serve client_id, no credentials, no Uber approval
    # needed (unlike the fully-automated Rides API endpoint). See app/integrations/uber.py.
    uber_client_id: str = ""

    # Ola Ride Request deep links - same zero-credential pattern as Uber, but the utm_source
    # affiliate token is invite-only (email affiliates@olacabs.com), not self-serve. Preferred
    # over Uber when set, since Ola is the more natural default for the Indian market.
    ola_utm_source: str = ""

    # Ignav flight search - self-serve signup (email+password only; Duffel's signup form
    # has no India option, which is why we're not on Duffel). Search + real booking links,
    # never becomes the merchant of record. See app/integrations/ignav.py.
    ignav_api_key: str = ""

    # SerpApi's Google Shopping engine - general "cheapest on the web" product search
    # across retailers, not scoped to one category. Free tier: 250 searches/month.
    # See app/integrations/shopping.py.
    serpapi_api_key: str = ""

    # TypeSafe AI's Jev - a cheap typed-decision model used as a pre-check gate in front of
    # expensive agent work (e.g. is a food-order request specific enough to act on before
    # spinning up a full browser-driving session). Get a key at console.typesafe.ai. See
    # app/integrations/typesafe.py.
    typesafe_api_key: str = ""

    # Error monitoring (Sentry) - free tier, sentry.io. Empty = disabled; every existing
    # log.exception() call across the app is auto-captured once a DSN is set, no other
    # code changes needed. See app/main.py.
    sentry_dsn: str = ""

    @property
    def google_scopes(self) -> list[str]:
        return list(GOOGLE_SCOPES)


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
