"""Linking a messaging-channel phone number to a Google-signed-in web account.

An unrecognized WhatsApp/SMS number gets an onboarding reply with a tappable link (the
same popup-link pattern as app/routes/share.py and /oauth/google/start). Opening it while
signed in attaches that phone number to the current User; opening it signed out sends them
to Google sign-in first, then back to the same link from their chat.
"""

from __future__ import annotations

import hashlib
import logging
import secrets
from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import PhoneLinkToken, User

log = logging.getLogger(__name__)

TOKEN_TTL_MINUTES = 30


def _hash_token(raw: str) -> str:
    return hashlib.sha256(raw.encode()).hexdigest()


def _aware(dt: datetime) -> datetime:
    """Same SQLite tzinfo-round-trip fix as app/auth.py::_aware."""
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def create_link_token(db: Session, phone: str, channel: str) -> str:
    """Return a fresh raw link token for `phone`. Called once per onboarding reply - the
    raw token can't be recovered from a prior row's hash, so each call mints a new one."""
    now = datetime.now(timezone.utc)
    raw = secrets.token_urlsafe(24)
    db.add(
        PhoneLinkToken(
            phone=phone,
            token_hash=_hash_token(raw),
            channel=channel,
            created_at=now,
            expires_at=now + timedelta(minutes=TOKEN_TTL_MINUTES),
        )
    )
    db.commit()
    return raw


def get_link_token(db: Session, raw_token: str) -> PhoneLinkToken | None:
    token = db.scalar(select(PhoneLinkToken).where(PhoneLinkToken.token_hash == _hash_token(raw_token)))
    if token is None or token.consumed_at is not None:
        return None
    if _aware(token.expires_at) < datetime.now(timezone.utc):
        return None
    return token


def link_phone_to_user(db: Session, user: User, raw_token: str) -> tuple[str | None, str | None]:
    """Attach the token's phone number to `user`. Returns (phone, None) on success, or
    (None, error) - error is one of "expired" | "conflict"."""
    token = get_link_token(db, raw_token)
    if token is None:
        return None, "expired"

    holder = db.scalar(select(User).where(User.phone == token.phone))
    if holder is not None and holder.id != user.id:
        log.warning("phone %s already linked to user %s - refusing to reassign to user %s",
                    token.phone, holder.id, user.id)
        return None, "conflict"

    user.phone = token.phone
    token.consumed_at = datetime.now(timezone.utc)
    db.commit()
    return token.phone, None
