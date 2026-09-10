from __future__ import annotations

import logging

from twilio.request_validator import RequestValidator
from twilio.rest import Client

from app.config import settings

log = logging.getLogger(__name__)

# Carriers segment long SMS automatically; this is a sanity cap, not a hard limit.
MAX_CHARS = 1500


def _client() -> Client:
    return Client(settings.twilio_account_sid, settings.twilio_auth_token)


def _from_for(channel: str) -> str:
    if channel == "whatsapp":
        return settings.whatsapp_from
    return settings.twilio_from_number


def send_message(to: str, body: str, *, channel: str = "sms") -> None:
    """Send on `channel` ('sms' | 'whatsapp'). `to` is a bare E.164 number."""
    if len(body) > MAX_CHARS:
        body = body[: MAX_CHARS - 1] + "…"

    from_ = _from_for(channel)
    dest = f"whatsapp:{to}" if channel == "whatsapp" else to

    if not settings.twilio_account_sid or not from_:
        log.warning("Twilio %s not configured; would send to %s: %s", channel, dest, body)
        return
    _client().messages.create(to=dest, from_=from_, body=body)


def send_sms(to: str, body: str) -> None:
    send_message(to, body, channel="sms")


def valid_signature(url: str, params: dict, signature: str) -> bool:
    if not settings.validate_twilio_signature:
        return True
    if not settings.twilio_auth_token:
        log.warning("cannot validate Twilio signature without TWILIO_AUTH_TOKEN")
        return False
    return RequestValidator(settings.twilio_auth_token).validate(url, params, signature or "")
