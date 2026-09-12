from __future__ import annotations

from app.ingest.run import _resolve_account_email
from app.models import OAuthAccount


class _FakeGmail:
    def __init__(self, email: str):
        self._email = email

    def email_address(self) -> str:
        return self._email


def _account(db, user, **kw):
    acct = OAuthAccount(
        user_id=user.id, provider="google", account_email="",
        access_token="old-token", refresh_token="old-refresh", scopes="old scopes",
        **kw,
    )
    db.add(acct)
    db.commit()
    return acct


def test_backfills_email_when_no_conflict(db, user):
    acct = _account(db, user)
    resolved = _resolve_account_email(db, acct, _FakeGmail("me@example.com"))

    assert resolved.id == acct.id
    assert resolved.account_email == "me@example.com"


def test_merges_into_existing_row_on_email_conflict(db, user):
    existing = OAuthAccount(
        user_id=user.id, provider="google", account_email="me@example.com",
        access_token="stale-token", refresh_token="stale-refresh", scopes="old scopes",
    )
    db.add(existing)
    db.commit()
    existing_id = existing.id

    blank = OAuthAccount(
        user_id=user.id, provider="google", account_email="",
        access_token="fresh-token", refresh_token="fresh-refresh", scopes="new scopes",
    )
    db.add(blank)
    db.commit()
    blank_id = blank.id

    resolved = _resolve_account_email(db, blank, _FakeGmail("me@example.com"))

    assert resolved.id == existing_id
    assert resolved.access_token == "fresh-token"
    assert resolved.refresh_token == "fresh-refresh"
    assert resolved.scopes == "new scopes"
    assert db.get(OAuthAccount, blank_id) is None  # duplicate dropped
    assert db.query(OAuthAccount).filter(OAuthAccount.user_id == user.id).count() == 1


def test_merge_keeps_old_refresh_token_if_new_one_is_missing(db, user):
    existing = OAuthAccount(
        user_id=user.id, provider="google", account_email="me@example.com",
        access_token="stale-token", refresh_token="stale-refresh", scopes="old scopes",
    )
    db.add(existing)
    db.commit()

    blank = OAuthAccount(
        user_id=user.id, provider="google", account_email="",
        access_token="fresh-token", refresh_token=None, scopes="new scopes",
    )
    db.add(blank)
    db.commit()

    resolved = _resolve_account_email(db, blank, _FakeGmail("me@example.com"))

    # Google only issues a refresh_token on first consent - a reconnect's token response
    # often omits it, so don't overwrite a working one with nothing.
    assert resolved.refresh_token == "stale-refresh"
