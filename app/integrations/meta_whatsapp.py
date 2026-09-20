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


def _wamid(resp: httpx.Response) -> str | None:
    """Pull the outbound message id out of a successful send response, so a caller can later
    match it against a status-webhook callback (delivered/read/failed). None if the body
    doesn't parse as expected - callers must treat that as "can't track it", not an error."""
    try:
        return resp.json()["messages"][0]["id"]
    except (KeyError, IndexError, ValueError, TypeError, AttributeError):
        return None


def send_message(to: str, body: str) -> str | None:
    if not settings.meta_whatsapp_token or not settings.meta_whatsapp_phone_number_id:
        log.warning("Meta WhatsApp not configured; would send to %s: %s", to, body)
        return None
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
    return _wamid(resp)


def send_template_message(to: str, template_name: str, language: str, body_text: str) -> str | None:
    """Send a Meta-approved template message - the only way to reach a user outside the
    24h customer-service window (see app/proactivity/engine.py::_deliver). `body_text` fills
    the template's single {{1}} variable; the template itself must already be approved in
    Meta Business Manager under exactly `template_name`/`language`."""
    if not settings.meta_whatsapp_token or not settings.meta_whatsapp_phone_number_id:
        log.warning("Meta WhatsApp not configured; would send template to %s: %s", to, body_text)
        return None
    url = _graph_url(f"{settings.meta_whatsapp_phone_number_id}/messages")
    payload = {
        "messaging_product": "whatsapp",
        "to": _to_e164_digits(to),
        "type": "template",
        "template": {
            "name": template_name,
            "language": {"code": language},
            "components": [
                {"type": "body", "parameters": [{"type": "text", "text": body_text}]}
            ],
        },
    }
    headers = {"Authorization": f"Bearer {settings.meta_whatsapp_token}"}
    resp = httpx.post(url, json=payload, headers=headers, timeout=15.0)
    if resp.status_code >= 400:
        log.error("Meta WhatsApp template send failed (%s): %s", resp.status_code, resp.text[:500])
        resp.raise_for_status()
    return _wamid(resp)


def send_image_message(to: str, image_bytes: bytes, caption: str = "") -> None:
    """Upload an image (Meta's two-step media flow: upload the bytes, then send a message
    referencing the returned media id) and send it, e.g. a cart screenshot."""
    if not settings.meta_whatsapp_token or not settings.meta_whatsapp_phone_number_id:
        log.warning("Meta WhatsApp not configured; would send image to %s", to)
        return
    headers = {"Authorization": f"Bearer {settings.meta_whatsapp_token}"}

    upload_url = _graph_url(f"{settings.meta_whatsapp_phone_number_id}/media")
    files = {"file": ("screenshot.jpg", image_bytes, "image/jpeg")}
    data = {"messaging_product": "whatsapp", "type": "image/jpeg"}
    upload_resp = httpx.post(upload_url, data=data, files=files, headers=headers, timeout=30.0)
    if upload_resp.status_code >= 400:
        log.error("Meta WhatsApp media upload failed (%s): %s", upload_resp.status_code, upload_resp.text[:500])
        upload_resp.raise_for_status()
    media_id = upload_resp.json()["id"]

    send_url = _graph_url(f"{settings.meta_whatsapp_phone_number_id}/messages")
    payload = {
        "messaging_product": "whatsapp",
        "to": _to_e164_digits(to),
        "type": "image",
        "image": {"id": media_id, "caption": caption},
    }
    send_resp = httpx.post(send_url, json=payload, headers=headers, timeout=15.0)
    if send_resp.status_code >= 400:
        log.error("Meta WhatsApp image send failed (%s): %s", send_resp.status_code, send_resp.text[:500])
        send_resp.raise_for_status()


def send_button_message(to: str, body: str, buttons: list[tuple[str, str]]) -> None:
    """Send up to 3 tappable Reply Buttons (WhatsApp's own hard cap). Each tuple is
    (button_id, title) - title is shown to the user and capped at 20 chars by WhatsApp
    itself; button_id comes back verbatim in the button_reply webhook payload, so it's
    where a caller embeds whatever it needs to resolve the tap (see parse_inbound_button)."""
    if not settings.meta_whatsapp_token or not settings.meta_whatsapp_phone_number_id:
        log.warning("Meta WhatsApp not configured; would send buttons to %s: %s", to, body)
        return
    if not 1 <= len(buttons) <= 3:
        raise ValueError("WhatsApp Reply Buttons support 1-3 buttons")
    url = _graph_url(f"{settings.meta_whatsapp_phone_number_id}/messages")
    payload = {
        "messaging_product": "whatsapp",
        "to": _to_e164_digits(to),
        "type": "interactive",
        "interactive": {
            "type": "button",
            "body": {"text": body},
            "action": {
                "buttons": [
                    {"type": "reply", "reply": {"id": bid, "title": title[:20]}}
                    for bid, title in buttons
                ]
            },
        },
    }
    headers = {"Authorization": f"Bearer {settings.meta_whatsapp_token}"}
    resp = httpx.post(url, json=payload, headers=headers, timeout=15.0)
    if resp.status_code >= 400:
        log.error("Meta WhatsApp button send failed (%s): %s", resp.status_code, resp.text[:500])
        resp.raise_for_status()


def verify_webhook(mode: str | None, token: str | None, challenge: str | None) -> str | None:
    """Handshake for GET /webhooks/meta-whatsapp. Returns the challenge to echo, or None."""
    if mode == "subscribe" and token and token == settings.meta_whatsapp_verify_token:
        return challenge or ""
    return None


def _first_message(payload: dict) -> dict | None:
    try:
        messages = payload["entry"][0]["changes"][0]["value"].get("messages")
        return messages[0] if messages else None
    except (KeyError, IndexError, TypeError):
        return None


def parse_inbound(payload: dict) -> tuple[str, str] | None:
    """Pull (from_e164, body) out of a Meta webhook POST body. None if not a user text message."""
    msg = _first_message(payload)
    if msg is None or msg.get("type") != "text":
        return None
    try:
        from_digits = msg["from"]
        body = msg["text"]["body"]
    except (KeyError, TypeError):
        log.warning("could not parse Meta WhatsApp text payload: %r", payload)
        return None
    return f"+{from_digits.lstrip('+')}", body


def parse_inbound_button(payload: dict) -> tuple[str, str] | None:
    """Pull (from_e164, button_id) out of a tapped Reply Button. None if this payload isn't
    a button_reply - a normal text message or a status callback both fall through here."""
    msg = _first_message(payload)
    if msg is None or msg.get("type") != "interactive":
        return None
    try:
        from_digits = msg["from"]
        interactive = msg["interactive"]
        if interactive.get("type") != "button_reply":
            return None
        button_id = interactive["button_reply"]["id"]
    except (KeyError, TypeError):
        log.warning("could not parse Meta WhatsApp button payload: %r", payload)
        return None
    return f"+{from_digits.lstrip('+')}", button_id


def extract_statuses(payload: dict) -> list[dict]:
    """Delivery-status callbacks Meta sends for messages we sent (sent/delivered/read/failed),
    distinct from inbound user messages. Empty list if this payload carries none."""
    try:
        return payload["entry"][0]["changes"][0]["value"].get("statuses", []) or []
    except (KeyError, IndexError, TypeError):
        return []


def parse_inbound_location(payload: dict) -> tuple[str, float, float] | None:
    """Pull (from_e164, lat, lon) out of a Meta webhook POST body. None if not a location share."""
    msg = _first_message(payload)
    if msg is None or msg.get("type") != "location":
        return None
    try:
        from_digits = msg["from"]
        loc = msg["location"]
        return f"+{from_digits.lstrip('+')}", float(loc["latitude"]), float(loc["longitude"])
    except (KeyError, TypeError, ValueError):
        log.warning("could not parse Meta WhatsApp location payload: %r", payload)
        return None
