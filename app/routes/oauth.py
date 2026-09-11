from __future__ import annotations

import logging
import time

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from google.oauth2 import id_token
from google.auth.transport import requests as google_requests
from sqlalchemy.orm import Session

from app.config import settings
from app.db import SessionLocal, get_db
from app.integrations.google_oauth import build_flow, save_credentials
from app.ingest.run import sync_one_account
from app.users import get_or_create_owner

router = APIRouter(prefix="/oauth/google")
log = logging.getLogger(__name__)

# PKCE requires the same code_verifier on both legs of the flow, but /start and
# /callback each build a fresh Flow object. Stash the verifier here, keyed by the
# state param, for the ~seconds it takes the user to approve. Good enough for a
# single-process Phase 0 server; a multi-worker deployment would need this in the DB.
_PENDING_VERIFIERS: dict[str, tuple[str, float]] = {}
_VERIFIER_TTL_S = 600


def _remember_verifier(state: str, verifier: str) -> None:
    now = time.time()
    for k in [k for k, (_, exp) in _PENDING_VERIFIERS.items() if exp < now]:
        _PENDING_VERIFIERS.pop(k, None)
    _PENDING_VERIFIERS[state] = (verifier, now + _VERIFIER_TTL_S)


def _pop_verifier(state: str | None) -> str | None:
    if not state:
        return None
    entry = _PENDING_VERIFIERS.pop(state, None)
    return entry[0] if entry else None


@router.get("/start")
def start() -> RedirectResponse:
    if not settings.google_client_id:
        raise HTTPException(500, "GOOGLE_CLIENT_ID is not set")
    flow = build_flow()
    url, state = flow.authorization_url(
        access_type="offline", include_granted_scopes="true", prompt="consent"
    )
    _remember_verifier(state, flow.code_verifier)
    return RedirectResponse(url)


def _initial_sync(account_id: int) -> None:
    db = SessionLocal()
    try:
        from app.models import OAuthAccount

        acct = db.get(OAuthAccount, account_id)
        if acct:
            sync_one_account(db, acct)
    except Exception:
        log.exception("initial sync failed for account %s", account_id)
    finally:
        db.close()


@router.get("/callback")
def callback(
    request: Request, background: BackgroundTasks, db: Session = Depends(get_db)
) -> HTMLResponse:
    if err := request.query_params.get("error"):
        raise HTTPException(400, f"Google returned: {err}")

    flow = build_flow()
    verifier = _pop_verifier(request.query_params.get("state"))
    if verifier:
        flow.code_verifier = verifier
    authorization_response = f"{settings.google_redirect_uri}?{request.url.query}"
    flow.fetch_token(authorization_response=authorization_response)
    creds = flow.credentials

    account_email = ""
    if creds.id_token:
        try:
            info = id_token.verify_oauth2_token(
                creds.id_token, google_requests.Request(), settings.google_client_id
            )
            account_email = info.get("email", "")
        except ValueError:
            log.warning("could not verify id_token; account_email left blank")

    user = get_or_create_owner(db)
    account = save_credentials(db, user.id, creds, account_email)
    log.info("google connected: %s (account %s)", account_email or "?", account.id)
    background.add_task(_initial_sync, account.id)

    return HTMLResponse(
        f"<p>Connected {account_email or 'your Google account'}. Syncing your last "
        f"{settings.gmail_backfill_days} days now &mdash; close this tab and text your assistant.</p>"
        "<p>Connect another account: <a href='/oauth/google/start'>/oauth/google/start</a></p>"
    )
