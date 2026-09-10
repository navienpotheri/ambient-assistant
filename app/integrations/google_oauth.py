from __future__ import annotations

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


def _get_account(db: Session, user_id: int) -> OAuthAccount | None:
    return db.scalar(
        select(OAuthAccount).where(
            OAuthAccount.user_id == user_id, OAuthAccount.provider == "google"
        )
    )


def save_credentials(db: Session, user_id: int, creds: Credentials) -> None:
    acct = _get_account(db, user_id)
    if acct is None:
        acct = OAuthAccount(user_id=user_id, provider="google")
        db.add(acct)
    acct.access_token = creds.token or ""
    if creds.refresh_token:
        acct.refresh_token = creds.refresh_token
    acct.token_expiry = (
        creds.expiry.replace(tzinfo=timezone.utc) if creds.expiry else None
    )
    acct.scopes = " ".join(creds.scopes or settings.google_scopes)
    db.commit()


def get_google_credentials(db: Session, user_id: int) -> Credentials:
    acct = _get_account(db, user_id)
    if acct is None or not acct.refresh_token:
        raise GoogleNotConnected

    creds = Credentials(
        token=acct.access_token or None,
        refresh_token=acct.refresh_token,
        token_uri=TOKEN_URI,
        client_id=settings.google_client_id,
        client_secret=settings.google_client_secret,
        scopes=acct.scopes.split() or settings.google_scopes,
    )
    if not creds.valid:
        creds.refresh(Request())
        save_credentials(db, user_id, creds)
    return creds
