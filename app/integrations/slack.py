"""Slack - Bot Token + Events API, the same webhook-receiver shape as Meta WhatsApp.

Multi-tenant: each user connects their own workspace via app/routes/slack_oauth.py, which
stores a per-team bot token in SlackInstall. Slack's Events API has one Request URL shared
across every installation of the app, so inbound events are routed by the team_id in the
payload - see app/messaging.py::process_inbound's slack branch.
"""

from __future__ import annotations

import hashlib
import hmac
import logging
import time

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import settings
from app.models import SlackInstall

log = logging.getLogger(__name__)

OAUTH_AUTHORIZE_URL = "https://slack.com/oauth/v2/authorize"
OAUTH_ACCESS_URL = "https://slack.com/api/oauth.v2.access"
BOT_SCOPES = "im:history,im:read,chat:write"


def install_for_team(db: Session, team_id: str) -> SlackInstall | None:
    return db.scalar(select(SlackInstall).where(SlackInstall.team_id == team_id))


def installs_for_user(db: Session, user_id: int) -> list[SlackInstall]:
    return list(
        db.scalars(
            select(SlackInstall).where(SlackInstall.user_id == user_id).order_by(SlackInstall.id)
        ).all()
    )


def send_message(channel: str, body: str, *, bot_token: str | None = None) -> None:
    token = bot_token or settings.slack_bot_token
    if not token:
        log.warning("Slack not configured; would send to %s: %s", channel, body)
        return
    resp = httpx.post(
        "https://slack.com/api/chat.postMessage",
        json={"channel": channel, "text": body},
        headers={"Authorization": f"Bearer {token}"},
        timeout=15.0,
    )
    data = resp.json()
    if not data.get("ok"):
        log.error("Slack send failed: %s", data.get("error"))


def valid_signature(timestamp: str, raw_body: bytes, signature: str) -> bool:
    """Verify Slack's request signature. https://api.slack.com/authentication/verifying-requests-from-slack"""
    if not settings.slack_signing_secret or not timestamp or not signature:
        return False
    try:
        if abs(time.time() - int(timestamp)) > 60 * 5:
            return False  # stale - possible replay
    except ValueError:
        return False
    base = f"v0:{timestamp}:{raw_body.decode('utf-8', errors='replace')}".encode()
    computed = "v0=" + hmac.new(
        settings.slack_signing_secret.encode(), base, hashlib.sha256
    ).hexdigest()
    return hmac.compare_digest(computed, signature)


def parse_inbound(payload: dict) -> tuple[str, str, str] | None:
    """Pull (team_id, channel_id, text) out of an Events API POST body. None if this isn't a
    genuine new DM from a person - filters out the bot's own messages, edits, joins, etc."""
    if payload.get("type") != "event_callback":
        return None
    event = payload.get("event", {})
    if event.get("type") != "message" or event.get("channel_type") != "im":
        return None
    if event.get("bot_id") or event.get("subtype"):
        return None
    text, channel = event.get("text"), event.get("channel")
    team_id = payload.get("team_id")
    if not text or not channel or not team_id:
        return None
    return team_id, channel, text


def exchange_code(code: str) -> dict:
    """oauth.v2.access token exchange - returns Slack's raw JSON response (access_token,
    team{id,name}, bot_user_id, authed_user{id}, scope) so the callback route can validate
    "ok" and surface Slack's own error message before touching the database."""
    resp = httpx.post(
        OAUTH_ACCESS_URL,
        data={
            "client_id": settings.slack_client_id,
            "client_secret": settings.slack_client_secret,
            "code": code,
            "redirect_uri": settings.slack_redirect_uri,
        },
        timeout=15.0,
    )
    resp.raise_for_status()
    return resp.json()
