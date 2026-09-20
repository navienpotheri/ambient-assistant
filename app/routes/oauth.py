from __future__ import annotations

import logging
import re
import time

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request, Response
from fastapi.responses import RedirectResponse
from google.oauth2 import id_token
from google.auth.transport import requests as google_requests
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth import (
    SESSION_COOKIE_NAME,
    create_session,
    get_session_user,
    resolve_or_create_user_by_google,
    set_session_cookie,
)
from app.config import settings
from app.db import SessionLocal, get_db
from app.integrations.google_oauth import build_flow, save_credentials
from app.ingest.run import sync_one_account
from app.models import User

router = APIRouter(prefix="/oauth/google")
log = logging.getLogger(__name__)

# PKCE requires the same code_verifier on both legs of the flow, but /start and /callback
# each build a fresh Flow object. Stash the verifier here, keyed by the state param, for the
# ~seconds it takes the user to approve. Good enough for a single-process Phase 0 server; a
# multi-worker deployment - or a redeploy that swaps the process mid-flow - would need this in
# the DB instead. Confirmed live: a deploy landing between /start and /callback wipes this
# dict, so the callback gets no verifier and Google's token exchange fails outright
# ("invalid_grant: Missing code verifier"). Accepted, pre-existing Phase 0 limitation - not
# fixed here, but the pending phone number below is moved out of this fragile dict specifically
# because losing someone's phone silently (no error, just no /welcome) was worse than the
# verifier failing loudly.
_PENDING_VERIFIERS: dict[str, tuple[str, float]] = {}
_VERIFIER_TTL_S = 600

# The pending phone from the landing page form rides in the user's own browser as a cookie
# instead of server memory, so it survives exactly the kind of mid-flow redeploy that can wipe
# _PENDING_VERIFIERS above.
_PENDING_PHONE_COOKIE = "pending_phone"
_PENDING_PHONE_TTL_S = 600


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


def _normalize_phone(raw: str) -> str | None:
    """E.164-ish: digits only, plus a leading '+'. The landing page's own input pattern
    already requires a country code, so this just strips formatting - not a full phone
    validation library, which is overkill for a small trusted beta."""
    digits = re.sub(r"[^0-9]", "", raw)
    if len(digits) < 8:
        return None
    return f"+{digits}"


@router.get("/start")
def start(phone: str = "") -> RedirectResponse:
    if not settings.google_client_id:
        raise HTTPException(500, "GOOGLE_CLIENT_ID is not set")
    normalized_phone = _normalize_phone(phone) if phone else None
    flow = build_flow()
    url, state = flow.authorization_url(
        access_type="offline", include_granted_scopes="true", prompt="consent"
    )
    _remember_verifier(state, flow.code_verifier)
    response = RedirectResponse(url)
    if normalized_phone:
        response.set_cookie(
            _PENDING_PHONE_COOKIE, normalized_phone, max_age=_PENDING_PHONE_TTL_S,
            httponly=True, secure=True, samesite="lax",
        )
    return response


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
) -> Response:
    if err := request.query_params.get("error"):
        raise HTTPException(400, f"Google returned: {err}")

    flow = build_flow()
    verifier = _pop_verifier(request.query_params.get("state"))
    if verifier:
        flow.code_verifier = verifier
    pending_phone = request.cookies.get(_PENDING_PHONE_COOKIE)
    authorization_response = f"{settings.google_redirect_uri}?{request.url.query}"
    flow.fetch_token(authorization_response=authorization_response)
    creds = flow.credentials

    account_email, google_sub = "", None
    if creds.id_token:
        try:
            info = id_token.verify_oauth2_token(
                creds.id_token, google_requests.Request(), settings.google_client_id
            )
            account_email = info.get("email", "")
            google_sub = info.get("sub")
        except ValueError:
            log.warning("could not verify id_token; account_email left blank")

    # Already logged in: this is "connect another Google account", not a fresh sign-in -
    # attach it to the current session's user rather than resolving/creating a new identity.
    current_user = get_session_user(db, request.cookies.get(SESSION_COOKIE_NAME))
    new_session_token: str | None = None
    if current_user is not None:
        user = current_user
    else:
        if not google_sub:
            raise HTTPException(400, "couldn't verify your Google identity - please try again")
        user = resolve_or_create_user_by_google(db, google_sub=google_sub, email=account_email)
        new_session_token = create_session(db, user)

    account = save_credentials(db, user.id, creds, account_email)
    log.info("google connected: %s (account %s)", account_email or "?", account.id)
    background.add_task(_initial_sync, account.id)

    # Only offer the WhatsApp welcome step when we actually just attached a fresh number -
    # never overwrite an existing one, and never show it again on a "connect another Google
    # account" round trip for an already-linked user.
    show_welcome = False
    if pending_phone and user.phone is None:
        holder = db.scalar(select(User).where(User.phone == pending_phone))
        if holder is not None and holder.id != user.id:
            log.warning("phone %s from sign-up form already linked to user %s - not reassigning",
                        pending_phone, holder.id)
        else:
            user.phone = pending_phone
            db.commit()
            show_welcome = True

    response = RedirectResponse("/welcome" if show_welcome else "/app", status_code=303)
    if pending_phone:
        response.delete_cookie(_PENDING_PHONE_COOKIE)
    if new_session_token:
        set_session_cookie(response, new_session_token)
    return response
