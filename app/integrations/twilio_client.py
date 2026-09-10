from __future__ import annotations

import logging

from twilio.request_validator import RequestValidator
from twilio.rest import Client

from app.config import settings

log = logging.getLogger(__name__)

# Carriers segment long SMS automatically; this is a sanity cap, not a hard limit.
MAX_SMS_CHARS = 1500


def _client() -> Client:
    return Client(settings.twilio_account_sid, settings.twilio_auth_token)


def send_sms(to: str, body: str) -> None:
    if len(body) > MAX_SMS_CHARS:
        body = body[: MAX_SMS_CHARS - 1] + "…"
    if not settings.twilio_account_sid:
        log.warning("Twilio not configured; would send to %s: %s", to, body)
        return
    _client().messages.create(to=to, from_=settings.twilio_from_number, body=body)


def valid_signature(url: str, params: dict, signature: str) -> bool:
    if not settings.validate_twilio_signature:
        return True
    if not settings.twilio_auth_token:
        log.warning("cannot validate Twilio signature without TWILIO_AUTH_TOKEN")
        return False
    return RequestValidator(settings.twilio_auth_token).validate(url, params, signature or "")
