from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import JSON, DateTime, Float, ForeignKey, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db import Base


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(primary_key=True)
    # Nullable: a web-only signup (Google sign-in, no messaging channel linked yet) has no
    # phone. Postgres unique indexes allow multiple NULLs, so this is safe alongside phone-only
    # legacy rows.
    phone: Mapped[str | None] = mapped_column(String(32), unique=True, index=True, nullable=True)
    email: Mapped[str | None] = mapped_column(String(320), index=True, nullable=True)
    # Google's stable subject claim - unlike email, it never changes hands or gets reused,
    # so it's the reliable key for "is this the same person logging in again".
    google_sub: Mapped[str | None] = mapped_column(String(255), unique=True, index=True, nullable=True)
    # Freeform, user-stated address for deliveries/bookings (e.g. "make a note of my
    # address..."). Distinct from LocationPing, which is live GPS - this is a durable note
    # the user explicitly asked to be remembered, not a location fix.
    address: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Browserbase persistent context id for the user's own, already-logged-in Swiggy session -
    # set once via the login handoff (see app/integrations/web_action.py), reused for every
    # order after that so the agent never sees or handles the actual login.
    swiggy_context_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    last_inbound_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    oauth_accounts: Mapped[list[OAuthAccount]] = relationship(
        back_populates="user", cascade="all, delete-orphan"
    )
    messages: Mapped[list[Message]] = relationship(
        back_populates="user", cascade="all, delete-orphan"
    )
    sessions: Mapped[list[UserSession]] = relationship(
        back_populates="user", cascade="all, delete-orphan"
    )


class OAuthAccount(Base):
    __tablename__ = "oauth_accounts"
    __table_args__ = (
        UniqueConstraint("user_id", "provider", "account_email", name="uq_oauth_account"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    provider: Mapped[str] = mapped_column(String(32), default="google")
    account_email: Mapped[str] = mapped_column(String(320), default="")
    access_token: Mapped[str] = mapped_column(Text)
    refresh_token: Mapped[str | None] = mapped_column(Text, nullable=True)
    token_expiry: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    scopes: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow
    )

    user: Mapped[User] = relationship(back_populates="oauth_accounts")
    sync_state: Mapped[GoogleSyncState | None] = relationship(
        back_populates="account", cascade="all, delete-orphan", uselist=False
    )


class GoogleSyncState(Base):
    """Per-connected-account incremental-sync cursors and push-channel bookkeeping."""

    __tablename__ = "google_sync_state"

    id: Mapped[int] = mapped_column(primary_key=True)
    account_id: Mapped[int] = mapped_column(
        ForeignKey("oauth_accounts.id", ondelete="CASCADE"), unique=True
    )
    gmail_history_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    gmail_watch_expiration: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    calendar_sync_token: Mapped[str | None] = mapped_column(Text, nullable=True)
    calendar_channel_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    calendar_resource_id: Mapped[str | None] = mapped_column(String(256), nullable=True)
    calendar_channel_expiration: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    last_gmail_sync_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_calendar_sync_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    account: Mapped[OAuthAccount] = relationship(back_populates="sync_state")


class TimelineItem(Base):
    """The canonical event log: every ingested email, calendar event, or seeded row."""

    __tablename__ = "timeline_items"
    __table_args__ = (
        UniqueConstraint("user_id", "source", "external_id", name="uq_timeline_item"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    source: Mapped[str] = mapped_column(String(24))  # gmail | gcal | seed | local
    external_id: Mapped[str] = mapped_column(String(256))
    kind: Mapped[str] = mapped_column(String(24))  # email | event
    title: Mapped[str] = mapped_column(Text, default="")
    body: Mapped[str] = mapped_column(Text, default="")
    from_addr: Mapped[str] = mapped_column(String(400), default="")
    to_addr: Mapped[str] = mapped_column(String(400), default="")
    is_from_owner: Mapped[bool] = mapped_column(default=False)
    location: Mapped[str | None] = mapped_column(Text, nullable=True)
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    ingested_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    data: Mapped[dict] = mapped_column(JSON, default=dict)


class LocationPing(Base):
    """A location fix pushed from the user's phone (iOS Shortcut, OwnTracks, WhatsApp pin)."""

    __tablename__ = "location_pings"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    lat: Mapped[float] = mapped_column(Float)
    lon: Mapped[float] = mapped_column(Float)
    accuracy_m: Mapped[float | None] = mapped_column(Float, nullable=True)
    source: Mapped[str] = mapped_column(String(32), default="manual")
    place: Mapped[str | None] = mapped_column(Text, nullable=True)  # reverse-geocoded label
    area: Mapped[str | None] = mapped_column(Text, nullable=True)  # neighborhood / city
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    ingested_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class Message(Base):
    __tablename__ = "messages"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    role: Mapped[str] = mapped_column(String(16))  # "user" | "assistant"
    text: Mapped[str] = mapped_column(Text)
    channel: Mapped[str] = mapped_column(String(16), default="sms")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    user: Mapped[User] = relationship(back_populates="messages")


class Draft(Base):
    """An email draft. Google-backed drafts also live in Gmail; this is the local record."""

    __tablename__ = "drafts"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    to_addr: Mapped[str] = mapped_column(String(320))
    subject: Mapped[str] = mapped_column(Text)
    body: Mapped[str] = mapped_column(Text)
    external_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class Entity(Base):
    """A person the user exchanges email with - durable across sweeps, unlike a timeline scan."""

    __tablename__ = "entities"
    __table_args__ = (UniqueConstraint("user_id", "email", name="uq_entity_email"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(200), default="")
    email: Mapped[str] = mapped_column(String(320), index=True)
    first_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    interaction_count: Mapped[int] = mapped_column(default=0)
    last_topic: Mapped[str] = mapped_column(Text, default="")


class OpenLoop(Base):
    """A persisted commitment or ask, reconciled each sweep from the promise/deadline/reply
    detectors. Unlike a Nudge (one delivered message), this is the durable current state of
    the loop - open, resolved once the owner replies, or re-opened if it recurs."""

    __tablename__ = "open_loops"
    __table_args__ = (UniqueConstraint("user_id", "subject_key", name="uq_open_loop_subject"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    kind: Mapped[str] = mapped_column(String(40))  # detector name
    subject_key: Mapped[str] = mapped_column(String(400), index=True)
    counterparty: Mapped[str] = mapped_column(String(320), default="")
    topic: Mapped[str] = mapped_column(Text, default="")
    message: Mapped[str] = mapped_column(Text, default="")
    evidence: Mapped[str] = mapped_column(Text, default="")
    deadline: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    status: Mapped[str] = mapped_column(String(16), default="open")  # open | resolved
    opened_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class Reminder(Base):
    """A user-requested reminder, delivered by the proactivity sweep once due."""

    __tablename__ = "reminders"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    message: Mapped[str] = mapped_column(Text)
    due_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    status: Mapped[str] = mapped_column(String(16), default="pending")  # pending | sent
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # The provider's message id for the "sent" attempt above - lets the WhatsApp status
    # webhook (delivered/read/failed, arriving later and asynchronously) tell us what actually
    # happened to THIS reminder, not just that our own send call didn't error. Only meta_whatsapp
    # gives us this; None on other channels or if the provider didn't return one.
    wamid: Mapped[str | None] = mapped_column(String(128), index=True, nullable=True)
    # sent | delivered | read | failed - None until the first status callback arrives, which
    # may be seconds after `status`/`sent_at` above are already set.
    delivery_status: Mapped[str | None] = mapped_column(String(16), nullable=True)
    delivery_status_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class Contact(Base):
    """A person the user mentioned - name plus whatever contact details they gave (email,
    phone, freeform notes) - kept durable so the assistant never has to ask twice for e.g. a
    colleague's email when booking a meeting with them. Looked up by name, case-insensitive,
    via save_contact/find_contact in app/agent/tools.py."""

    __tablename__ = "contacts"
    __table_args__ = (UniqueConstraint("user_id", "name", name="uq_contact_user_name"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(200))
    email: Mapped[str | None] = mapped_column(String(320), nullable=True)
    phone: Mapped[str | None] = mapped_column(String(32), nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class Goal(Base):
    """A longer-horizon intention the user explicitly told the assistant about ("get back into
    shape this year") - never inferred and created silently, always offered and confirmed
    first (see save_goal in app/agent/tools.py). Distinct from Reminder (a one-off, time-bound
    ping) and from the reactive proactivity detectors (which fire off a single email/event) -
    this is the durable thing a future life-journey detector checks in on over weeks or months,
    not something resolved in one sweep.

    last_checked_at lets that future detector gate itself to a slow cadence (e.g. once a day
    per goal) instead of re-evaluating on every 15-minute sweep - nagging is the failure mode
    to design against here, not missed coverage."""

    __tablename__ = "goals"
    __table_args__ = (UniqueConstraint("user_id", "title", name="uq_goal_user_title"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    title: Mapped[str] = mapped_column(String(200))
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(String(16), default="active")  # active | paused | achieved
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)
    last_checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class Nudge(Base):
    """A proactive item the engine surfaced: sent as an SMS ('nudge') or held for the digest."""

    __tablename__ = "nudges"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    kind: Mapped[str] = mapped_column(String(40))  # detector name
    disposition: Mapped[str] = mapped_column(String(16))  # "nudge" | "digest" | "queued_action"
    subject_key: Mapped[str] = mapped_column(String(400), index=True)
    message: Mapped[str] = mapped_column(Text)
    evidence: Mapped[str] = mapped_column(Text, default="")
    value: Mapped[float] = mapped_column(Float, default=0.0)
    status: Mapped[str] = mapped_column(String(16), default="pending")  # pending | sent | dismissed
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class SlackInstall(Base):
    """One workspace's bot install, linked to the User who connected it. Slack's Events API
    has a single Request URL shared across every installation - inbound events carry the
    workspace's team_id, which this table maps back to the right user and bot token."""

    __tablename__ = "slack_installs"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    team_id: Mapped[str] = mapped_column(String(32), unique=True, index=True)
    team_name: Mapped[str] = mapped_column(String(200), default="")
    bot_token: Mapped[str] = mapped_column(Text)
    bot_user_id: Mapped[str] = mapped_column(String(32), default="")
    authed_user_id: Mapped[str] = mapped_column(String(32), default="")
    scopes: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class PhoneLinkToken(Base):
    """A one-tap link sent to an unrecognized number's onboarding reply, letting a
    Google-signed-in web user attach that phone number to their account. See app/phone_link.py."""

    __tablename__ = "phone_link_tokens"

    id: Mapped[int] = mapped_column(primary_key=True)
    phone: Mapped[str] = mapped_column(String(32), index=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    channel: Mapped[str] = mapped_column(String(16))  # sms | whatsapp | meta_whatsapp
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    consumed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class WebActionSession(Base):
    """A paused browser-automation task, waiting on the user - either to log into a site
    themselves (see app/integrations/web_action.py's Browserbase persistent-context flow) or
    to confirm a built cart before the agent drives the final payment click. `token_hash`
    backs the WhatsApp "Confirm & Pay" button id, same hashed-token pattern as
    PhoneLinkToken - the raw token never lives in the DB, only its hash."""

    __tablename__ = "web_action_sessions"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    # Browserbase's persistent context id for this user's logged-in session - reused on every
    # order, not just this one, so it outlives any single WebActionSession row.
    context_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    provider_session_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    live_view_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    task: Mapped[str] = mapped_column(Text, default="")
    # cart_review (default, the existing "confirm this cart and pay" flow) | login (the
    # one-time "I've logged into Swiggy myself" handoff - same pause/resume/token mechanics,
    # different meaning for the button tap and no automated driving in between).
    kind: Mapped[str] = mapped_column(String(24), default="cart_review")
    # awaiting_confirmation | awaiting_otp | confirmed | expired | failed
    status: Mapped[str] = mapped_column(String(24), default="awaiting_confirmation")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    confirmed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class UserSession(Base):
    """A logged-in web session. Revocation is just deleting the row - no JWT/blocklist needed."""

    __tablename__ = "user_sessions"

    id: Mapped[int] = mapped_column(primary_key=True)
    # SHA-256 hex of the raw cookie token, never the token itself - a DB read/leak shouldn't
    # hand out a live session.
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    last_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    user: Mapped[User] = relationship(back_populates="sessions")
