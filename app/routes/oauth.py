from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlalchemy.orm import Session

from app.config import settings
from app.db import get_db
from app.integrations.google_oauth import build_flow, save_credentials
from app.users import get_or_create_owner

router = APIRouter(prefix="/oauth/google")
log = logging.getLogger(__name__)


@router.get("/start")
def start() -> RedirectResponse:
    if not settings.google_client_id:
        raise HTTPException(500, "GOOGLE_CLIENT_ID is not set")
    flow = build_flow()
    url, _state = flow.authorization_url(
        access_type="offline", include_granted_scopes="true", prompt="consent"
    )
    return RedirectResponse(url)


@router.get("/callback")
def callback(request: Request, db: Session = Depends(get_db)) -> HTMLResponse:
    if err := request.query_params.get("error"):
        raise HTTPException(400, f"Google returned: {err}")

    flow = build_flow()
    # Rebuild the redirected URL from the configured redirect URI so token exchange
    # works even when the app sits behind a proxy/tunnel.
    authorization_response = f"{settings.google_redirect_uri}?{request.url.query}"
    flow.fetch_token(authorization_response=authorization_response)

    user = get_or_create_owner(db)
    save_credentials(db, user.id, flow.credentials)
    log.info("google connected for user %s", user.id)
    return HTMLResponse(
        "<p>Google connected. Close this tab and text your assistant.</p>"
    )
