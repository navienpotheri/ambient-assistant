"""Slack - Bot Token + Events API, the same webhook-receiver shape as Meta WhatsApp.

A single-tenant app (one workspace, installed by the owner) - unlike WhatsApp's public bot
number, a stranger can't DM this bot, so inbound messages don't need an owner-identity check
the way process_inbound()'s phone match does for WhatsApp/SMS.
"""

from __future__ import annotations

import hashlib
import hmac
import logging
import time

import httpx

from app.config import settings

log = logging.getLogger(__name__)


def send_message(channel: str, body: str) -> None:
    if not settings.slack_bot_token:
        log.warning("Slack not configured; would send to %s: %s", channel, body)
        return
    resp = httpx.post(
        "https://slack.com/api/chat.postMessage",
        json={"channel": channel, "text": body},
        headers={"Authorization": f"Bearer {settings.slack_bot_token}"},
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


def parse_inbound(payload: dict) -> tuple[str, str] | None:
    """Pull (channel_id, text) out of an Events API POST body. None if this isn't a genuine
    new DM from a person - filters out the bot's own messages, edits, joins, etc."""
    if payload.get("type") != "event_callback":
        return None
    event = payload.get("event", {})
    if event.get("type") != "message" or event.get("channel_type") != "im":
        return None
    if event.get("bot_id") or event.get("subtype"):
        return None
    text, channel = event.get("text"), event.get("channel")
    if not text or not channel:
        return None
    return channel, text
