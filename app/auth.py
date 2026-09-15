"""Web login sessions and Google-identity resolution.

Parallel to app/users.py (which still serves Slack's single-workspace owner lookup) - this
module is for real per-request identity: a browser session cookie, and matching a Google
sign-in to the right User row.
"""

from __future__ import annotations

import hashlib
import logging
import secrets
from datetime import datetime, timedelta, timezone

from fastapi import Depends, HTTPException, Request, Response
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.config import settings
from app.db import get_db
from app.models import OAuthAccount, User, UserSession

log = logging.getLogger(__name__)

SESSION_COOKIE_NAME = "session_token"


def _hash_token(raw: str) -> str:
    return hashlib.sha256(raw.encode()).hexdigest()


def _aware(dt: datetime) -> datetime:
    """SQLite drops tzinfo on DateTime(timezone=True) columns on read-back - Postgres
    doesn't, but this keeps comparisons safe on both."""
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def create_session(db: Session, user: User) -> str:
    """Create a new session for `user` and return the raw token (only ever seen once,
    for the cookie - the DB only ever stores its hash)."""
    raw = secrets.token_urlsafe(32)
    now = datetime.now(timezone.utc)
    db.add(
        UserSession(
            token_hash=_hash_token(raw),
            user_id=user.id,
            created_at=now,
            expires_at=now + timedelta(days=settings.session_ttl_days),
        )
    )
    db.commit()
    return raw


def get_session_user(db: Session, raw_token: str | None) -> User | None:
    if not raw_token:
        return None
    session = db.scalar(
        select(UserSession).where(UserSession.token_hash == _hash_token(raw_token))
    )
    if session is None or _aware(session.expires_at) < datetime.now(timezone.utc):
        return None
    session.last_seen_at = datetime.now(timezone.utc)
    db.commit()
    return session.user


def delete_session(db: Session, raw_token: str | None) -> None:
    if not raw_token:
        return
    session = db.scalar(
        select(UserSession).where(UserSession.token_hash == _hash_token(raw_token))
    )
    if session is not None:
        db.delete(session)
        db.commit()


def get_current_user(request: Request, db: Session = Depends(get_db)) -> User:
    user = get_session_user(db, request.cookies.get(SESSION_COOKIE_NAME))
    if user is None:
        raise HTTPException(status_code=401, detail="not signed in")
    return user


def get_current_user_optional(request: Request, db: Session = Depends(get_db)) -> User | None:
    return get_session_user(db, request.cookies.get(SESSION_COOKIE_NAME))


def set_session_cookie(response: Response, raw_token: str) -> None:
    response.set_cookie(
        SESSION_COOKIE_NAME,
        raw_token,
        httponly=True,
        secure=settings.app_env != "dev",
        samesite="lax",
        max_age=settings.session_ttl_days * 86400,
    )


def clear_session_cookie(response: Response) -> None:
    response.delete_cookie(SESSION_COOKIE_NAME)


def resolve_or_create_user_by_google(db: Session, *, google_sub: str, email: str) -> User:
    """Find-or-create the User a Google sign-in belongs to, most-reliable match first.

    Checking a matching OAuthAccount before User.email matters for migrating the original
    single-owner deployment: that account's OAuthAccount.account_email is already populated
    by the existing connect flow regardless of whether User.email/OWNER_EMAIL was ever set
    correctly, so it's the safer signal for "this is the same person's existing data".
    """
    user = db.scalar(select(User).where(User.google_sub == google_sub))
    if user is not None:
        return user

    email_lower = email.lower()
    account = db.scalar(
        select(OAuthAccount).where(
            OAuthAccount.provider == "google",
            func.lower(OAuthAccount.account_email) == email_lower,
        )
    )
    if account is not None:
        user = db.get(User, account.user_id)
    else:
        user = db.scalar(select(User).where(func.lower(User.email) == email_lower))

    if user is not None:
        if user.google_sub is None:
            user.google_sub = google_sub
            db.commit()
        elif user.google_sub != google_sub:
            log.warning(
                "google sign-in email %s matched user %s but its google_sub differs - "
                "not overwriting to avoid hijacking the wrong account",
                email, user.id,
            )
        return user

    user = User(email=email, google_sub=google_sub, phone=None)
    db.add(user)
    db.commit()
    return user
