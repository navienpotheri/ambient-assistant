"""Per-user Slack workspace connect - "Add to Slack" OAuth, mirroring the Google connect
flow in app/routes/oauth.py. Unlike Google, this only ever runs in "connect another
account" mode: Slack isn't a sign-in method here, so a session is required up front, and
the callback always attaches the new install to the already-signed-in user.
"""

from __future__ import annotations

import logging
from urllib.parse import urlencode

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import RedirectResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth import get_current_user
from app.config import settings
from app.db import get_db
from app.integrations import slack
from app.models import SlackInstall, User

router = APIRouter(prefix="/oauth/slack")
log = logging.getLogger(__name__)


@router.get("/start")
def start(user: User = Depends(get_current_user)) -> RedirectResponse:
    if not settings.slack_client_id:
        raise HTTPException(500, "SLACK_CLIENT_ID is not set")
    params = {
        "client_id": settings.slack_client_id,
        "scope": slack.BOT_SCOPES,
        "redirect_uri": settings.slack_redirect_uri,
    }
    return RedirectResponse(f"{slack.OAUTH_AUTHORIZE_URL}?{urlencode(params)}")


@router.get("/callback")
def callback(
    code: str | None = None,
    error: str | None = None,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> RedirectResponse:
    if error:
        raise HTTPException(status_code=400, detail=f"Slack returned: {error}")
    if not code:
        raise HTTPException(status_code=400, detail="missing code")

    data = slack.exchange_code(code)
    if not data.get("ok"):
        raise HTTPException(status_code=400, detail=f"Slack OAuth failed: {data.get('error')}")

    team = data.get("team") or {}
    team_id = team.get("id")
    if not team_id:
        raise HTTPException(status_code=400, detail="Slack response missing team id")

    install = db.scalar(select(SlackInstall).where(SlackInstall.team_id == team_id))
    if install is not None and install.user_id != user.id:
        # Same non-destructive guard as resolve_or_create_user_by_google's hijack check -
        # a second user connecting a workspace someone else already claimed must not
        # silently reassign it and redirect their messages to the wrong account.
        log.warning(
            "Slack team %s already connected to user %s - refusing to reassign to user %s",
            team_id, install.user_id, user.id,
        )
        raise HTTPException(
            status_code=409, detail="This Slack workspace is already connected to another account."
        )

    if install is None:
        install = SlackInstall(user_id=user.id, team_id=team_id)
        db.add(install)

    install.team_name = team.get("name", "")
    install.bot_token = data.get("access_token", "")
    install.bot_user_id = data.get("bot_user_id", "")
    install.authed_user_id = (data.get("authed_user") or {}).get("id", "")
    install.scopes = data.get("scope", "")
    db.commit()

    log.info("Slack connected: team %s (%s) for user %s", team_id, install.team_name, user.id)
    return RedirectResponse("/app", status_code=303)
