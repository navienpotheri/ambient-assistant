"""WhatsApp via Meta's Cloud API directly - no Twilio, no trial-account template lock.

App in "Development" mode can message up to 5 test recipients (added under
WhatsApp > API Setup > "To") with plain freeform text - no business verification
and no message templates required. That's the free path to testing on your phone.
"""

from __future__ import annotations

import logging

import httpx

from app.config import settings

log = logging.getLogger(__name__)


def _graph_url(path: str) -> str:
    return f"https://graph.facebook.com/{settings.meta_graph_version}/{path}"


def _to_e164_digits(phone: str) -> str:
    """Meta wants digits only, no '+': '+919000000000' -> '919000000000'."""
    return phone.lstrip("+").replace(" ", "").replace("-", "")


def send_message(to: str, body: str) -> None:
    if not settings.meta_whatsapp_token or not settings.meta_whatsapp_phone_number_id:
        log.warning("Meta WhatsApp not configured; would send to %s: %s", to, body)
        return
    url = _graph_url(f"{settings.meta_whatsapp_phone_number_id}/messages")
    payload = {
        "messaging_product": "whatsapp",
        "to": _to_e164_digits(to),
        "type": "text",
        "text": {"body": body, "preview_url": False},
    }
    headers = {"Authorization": f"Bearer {settings.meta_whatsapp_token}"}
    resp = httpx.post(url, json=payload, headers=headers, timeout=15.0)
    if resp.status_code >= 400:
        log.error("Meta WhatsApp send failed (%s): %s", resp.status_code, resp.text[:500])
        resp.raise_for_status()


def verify_webhook(mode: str | None, token: str | None, challenge: str | None) -> str | None:
    """Handshake for GET /webhooks/meta-whatsapp. Returns the challenge to echo, or None."""
    if mode == "subscribe" and token and token == settings.meta_whatsapp_verify_token:
        return challenge or ""
    return None


def parse_inbound(payload: dict) -> tuple[str, str] | None:
    """Pull (from_e164, body) out of a Meta webhook POST body. None if not a user text message."""
    try:
        entry = payload["entry"][0]
        change = entry["changes"][0]
        value = change["value"]
        messages = value.get("messages")
        if not messages:
            return None  # status callbacks (sent/delivered/read) land here too - ignore
        msg = messages[0]
        if msg.get("type") != "text":
            return None
        from_digits = msg["from"]
        body = msg["text"]["body"]
    except (KeyError, IndexError, TypeError):
        log.warning("could not parse Meta WhatsApp webhook payload: %r", payload)
        return None
    return f"+{from_digits.lstrip('+')}", body
