from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from fastapi import HTTPException

from app import auth
from app.models import OAuthAccount


class FakeRequest:
    def __init__(self, cookies: dict | None = None):
        self.cookies = cookies or {}


def test_create_and_get_session_round_trips(db, user):
    token = auth.create_session(db, user)

    found = auth.get_session_user(db, token)

    assert found is not None
    assert found.id == user.id


def test_get_session_user_returns_none_for_garbage_token(db):
    assert auth.get_session_user(db, "not-a-real-token") is None
    assert auth.get_session_user(db, None) is None


def test_get_session_user_returns_none_once_expired(db, user):
    from app.models import UserSession

    token = auth.create_session(db, user)
    row = db.query(UserSession).filter(UserSession.user_id == user.id).one()
    row.expires_at = datetime.now(timezone.utc) - timedelta(days=1)
    db.commit()

    assert auth.get_session_user(db, token) is None


def test_delete_session_revokes_it(db, user):
    token = auth.create_session(db, user)
    auth.delete_session(db, token)

    assert auth.get_session_user(db, token) is None


def test_get_current_user_raises_401_without_a_valid_cookie(db):
    req = FakeRequest()
    with pytest.raises(HTTPException) as exc:
        auth.get_current_user(req, db)
    assert exc.value.status_code == 401


def test_get_current_user_returns_the_user_for_a_valid_cookie(db, user):
    token = auth.create_session(db, user)
    req = FakeRequest({auth.SESSION_COOKIE_NAME: token})

    found = auth.get_current_user(req, db)

    assert found.id == user.id


def test_get_current_user_optional_returns_none_without_raising(db):
    req = FakeRequest()
    assert auth.get_current_user_optional(req, db) is None


# ---- resolve_or_create_user_by_google ---------------------------------------

def test_resolve_matches_by_existing_google_sub(db, user):
    user.google_sub = "sub-123"
    db.commit()

    found = auth.resolve_or_create_user_by_google(db, google_sub="sub-123", email="anything@x.com")

    assert found.id == user.id


def test_resolve_matches_by_oauth_account_email_and_backfills_sub(db, user):
    """The migration-safety path: the current single owner has an existing OAuthAccount
    from the old connect flow, but no google_sub yet - the very first new-style login must
    land on their existing row, not create a duplicate."""
    db.add(OAuthAccount(
        user_id=user.id, provider="google", account_email="owner@example.com",
        access_token="a", refresh_token="r",
    ))
    db.commit()

    found = auth.resolve_or_create_user_by_google(
        db, google_sub="new-sub-456", email="owner@example.com"
    )

    assert found.id == user.id
    db.refresh(found)
    assert found.google_sub == "new-sub-456"


def test_resolve_matches_by_user_email_fallback_and_backfills_sub(db, user):
    # user fixture has email "you@example.com" and no OAuthAccount row at all
    found = auth.resolve_or_create_user_by_google(
        db, google_sub="sub-789", email="you@example.com"
    )

    assert found.id == user.id
    db.refresh(found)
    assert found.google_sub == "sub-789"


def test_resolve_creates_a_new_user_when_nothing_matches(db, user):
    found = auth.resolve_or_create_user_by_google(
        db, google_sub="brand-new-sub", email="stranger@example.com"
    )

    assert found.id != user.id
    assert found.email == "stranger@example.com"
    assert found.phone is None


def test_resolve_does_not_hijack_a_different_already_linked_account(db, user):
    user.email = "shared@example.com"
    user.google_sub = "original-sub"
    db.commit()

    found = auth.resolve_or_create_user_by_google(
        db, google_sub="attacker-sub", email="shared@example.com"
    )

    # matched by email, but refuses to overwrite an existing different google_sub
    assert found.id == user.id
    db.refresh(found)
    assert found.google_sub == "original-sub"
