from __future__ import annotations

import os

# include_granted_scopes=true (in build_flow's authorization_url call) makes Google echo back
# previously-granted scopes alongside newly requested ones on the token exchange. oauthlib
# treats any scope set that doesn't exactly match what was requested as an error unless told
# otherwise - this is Google's own documented workaround for that false positive, not a
# relaxation of anything we actually care about enforcing.
os.environ.setdefault("OAUTHLIB_RELAX_TOKEN_SCOPE", "1")

from datetime import timezone

from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import Flow
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import settings
from app.models import OAuthAccount

TOKEN_URI = "https://oauth2.googleapis.com/token"
AUTH_URI = "https://accounts.google.com/o/oauth2/auth"


class GoogleNotConnected(Exception):
    pass


def build_flow(state: str | None = None) -> Flow:
    flow = Flow.from_client_config(
        {
            "web": {
                "client_id": settings.google_client_id,
                "client_secret": settings.google_client_secret,
                "auth_uri": AUTH_URI,
                "token_uri": TOKEN_URI,
                "redirect_uris": [settings.google_redirect_uri],
            }
        },
        scopes=settings.google_scopes,
        state=state,
    )
    flow.redirect_uri = settings.google_redirect_uri
    return flow


def accounts_for_user(db: Session, user_id: int) -> list[OAuthAccount]:
    return list(
        db.scalars(
            select(OAuthAccount)
            .where(OAuthAccount.user_id == user_id, OAuthAccount.provider == "google")
            .order_by(OAuthAccount.id)
        ).all()
    )


def save_credentials(
    db: Session, user_id: int, creds: Credentials, account_email: str
) -> OAuthAccount:
    acct = db.scalar(
        select(OAuthAccount).where(
            OAuthAccount.user_id == user_id,
            OAuthAccount.provider == "google",
            OAuthAccount.account_email == account_email,
        )
    )
    if acct is None:
        acct = OAuthAccount(user_id=user_id, provider="google", account_email=account_email)
        db.add(acct)
    acct.access_token = creds.token or ""
    if creds.refresh_token:
        acct.refresh_token = creds.refresh_token
    acct.token_expiry = creds.expiry.replace(tzinfo=timezone.utc) if creds.expiry else None
    acct.scopes = " ".join(creds.scopes or settings.google_scopes)
    db.commit()
    return acct


def credentials_for_account(db: Session, account: OAuthAccount) -> Credentials:
    if not account.refresh_token:
        raise GoogleNotConnected(f"{account.account_email or 'account'} has no refresh token")
    creds = Credentials(
        token=account.access_token or None,
        refresh_token=account.refresh_token,
        token_uri=TOKEN_URI,
        client_id=settings.google_client_id,
        client_secret=settings.google_client_secret,
        scopes=account.scopes.split() or settings.google_scopes,
    )
    if not creds.valid:
        creds.refresh(Request())
        account.access_token = creds.token or ""
        account.token_expiry = (
            creds.expiry.replace(tzinfo=timezone.utc) if creds.expiry else None
        )
        db.commit()
    return creds


def primary_credentials(db: Session, user_id: int) -> Credentials:
    accts = accounts_for_user(db, user_id)
    if not accts:
        raise GoogleNotConnected("no Google account connected")
    return credentials_for_account(db, accts[0])
