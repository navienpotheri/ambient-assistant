"""Orchestration: build real API readers per connected account and run sync + watches."""

from __future__ import annotations

import logging

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ingest.google_api import CalendarApiReader, GmailApiReader
from app.ingest.google_sync import sync_account
from app.ingest.watches import ensure_calendar_watch, ensure_gmail_watch
from app.integrations.google_oauth import accounts_for_user, credentials_for_account
from app.models import OAuthAccount

log = logging.getLogger(__name__)


def _readers(db: Session, account: OAuthAccount):
    creds = credentials_for_account(db, account)
    return GmailApiReader(creds), CalendarApiReader(creds)


def _resolve_account_email(db: Session, account: OAuthAccount, gmail: GmailApiReader) -> OAuthAccount:
    """Backfill account_email when the OAuth callback's id_token verification failed.

    If another row for this user already owns the real email (a reconnect that flaked on
    id_token verification, creating a fresh blank-email row instead of reusing the existing
    one), that row is the canonical account: fold this row's newer token into it and drop the
    duplicate. Returns the account to actually sync against.
    """
    real_email = gmail.email_address()
    existing = db.scalar(
        select(OAuthAccount).where(
            OAuthAccount.user_id == account.user_id,
            OAuthAccount.provider == account.provider,
            OAuthAccount.account_email == real_email,
        )
    )
    if existing is not None and existing.id != account.id:
        existing.access_token = account.access_token
        existing.refresh_token = account.refresh_token or existing.refresh_token
        existing.token_expiry = account.token_expiry
        existing.scopes = account.scopes
        db.delete(account)
        db.commit()
        return existing
    account.account_email = real_email
    db.commit()
    return account


def sync_one_account(db: Session, account: OAuthAccount, *, register_watches: bool = True) -> dict:
    gmail, calendar = _readers(db, account)
    if not account.account_email:
        account = _resolve_account_email(db, account, gmail)
        gmail, calendar = _readers(db, account)
    result = sync_account(db, account.user_id, account, gmail=gmail, calendar=calendar)
    if register_watches:
        ensure_gmail_watch(db, account, gmail)
        ensure_calendar_watch(db, account, calendar)
    return result


def sync_user(db: Session, user_id: int, *, register_watches: bool = True) -> dict[str, dict]:
    out: dict[str, dict] = {}
    for account in accounts_for_user(db, user_id):
        try:
            out[account.account_email or f"account-{account.id}"] = sync_one_account(
                db, account, register_watches=register_watches
            )
        except Exception:  # noqa: BLE001 - one bad account shouldn't stop the rest
            log.exception("sync failed for account %s", account.id)
            out[account.account_email or f"account-{account.id}"] = {"error": True}
    return out
