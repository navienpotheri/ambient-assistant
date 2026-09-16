"""Tokens backing the WhatsApp "Confirm & Pay" button - same hashed-token pattern as
app/phone_link.py. A WebActionSession row is created once a cart is built and ready for
review; the token identifies which row a button tap resolves to, without the raw token ever
living in the DB.
"""

from __future__ import annotations

import hashlib
import secrets
from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import WebActionSession

TOKEN_TTL_MINUTES = 30


def _hash_token(raw: str) -> str:
    return hashlib.sha256(raw.encode()).hexdigest()


def _aware(dt: datetime) -> datetime:
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def create_pending_session(
    db: Session,
    user_id: int,
    *,
    task: str,
    context_id: str | None = None,
    provider_session_id: str | None = None,
    live_view_url: str | None = None,
    kind: str = "cart_review",
) -> tuple[WebActionSession, str]:
    """Create a row awaiting confirmation and return (row, raw_token) - the raw token is
    what goes in the WhatsApp button id, never persisted itself. `kind` distinguishes the
    one-time login handoff from the recurring cart-review/payment one - same mechanics,
    different meaning for what a button tap should do."""
    now = datetime.now(timezone.utc)
    raw = secrets.token_urlsafe(24)
    session = WebActionSession(
        user_id=user_id,
        token_hash=_hash_token(raw),
        context_id=context_id,
        provider_session_id=provider_session_id,
        live_view_url=live_view_url,
        task=task,
        kind=kind,
        status="awaiting_confirmation",
        created_at=now,
        expires_at=now + timedelta(minutes=TOKEN_TTL_MINUTES),
    )
    db.add(session)
    db.commit()
    return session, raw


def get_pending_session(
    db: Session, raw_token: str, *, kind: str | None = None
) -> WebActionSession | None:
    """Look up a still-valid, not-yet-confirmed session by its raw token. None if it doesn't
    exist, already resolved, expired, or (when `kind` is given) is the wrong kind of session
    for the caller - callers should treat all of those as "can't confirm this anymore" rather
    than distinguishing why."""
    session = db.scalar(
        select(WebActionSession).where(WebActionSession.token_hash == _hash_token(raw_token))
    )
    if session is None or session.status != "awaiting_confirmation":
        return None
    if kind is not None and session.kind != kind:
        return None
    if _aware(session.expires_at) < datetime.now(timezone.utc):
        session.status = "expired"
        db.commit()
        return None
    return session


def finish_login(db: Session, session: WebActionSession, user) -> None:
    """Persist the now-logged-in context onto the user and resolve the session - the login
    itself already happened on Browserbase's side the moment the user signed in (the context
    was created with persist=True), so there's nothing left to verify here beyond recording
    which context to reuse for future orders."""
    user.swiggy_context_id = session.context_id
    session.status = "confirmed"
    session.confirmed_at = datetime.now(timezone.utc)
    db.commit()


def get_awaiting_otp_session(db: Session, user_id: int) -> WebActionSession | None:
    """The session a user's *next plain-text reply* should be treated as the answer to - the
    prompt/response pairing that avoids ambiguity: only set once we've actually asked for a
    code (see mark_awaiting_otp), and cleared the moment it's resolved either way."""
    session = db.scalar(
        select(WebActionSession)
        .where(WebActionSession.user_id == user_id, WebActionSession.status == "awaiting_otp")
        .order_by(WebActionSession.id.desc())
    )
    if session is None:
        return None
    if _aware(session.expires_at) < datetime.now(timezone.utc):
        session.status = "expired"
        db.commit()
        return None
    return session


def mark_awaiting_otp(db: Session, session: WebActionSession) -> None:
    """Transition to awaiting_otp and give the user a fresh window to reply - time already
    spent on cart review and the Confirm & Pay round trip shouldn't eat into it."""
    session.status = "awaiting_otp"
    session.expires_at = datetime.now(timezone.utc) + timedelta(minutes=TOKEN_TTL_MINUTES)
    db.commit()
