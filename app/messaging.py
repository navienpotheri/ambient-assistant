"""Shared inbound-message handling for the SMS, Twilio-WhatsApp, and Meta-WhatsApp webhooks."""

from __future__ import annotations

import logging
from datetime import datetime, timezone

from fastapi import BackgroundTasks, Request, Response

from app.agent.loop import handle_message
from app.config import settings
from app.db import SessionLocal
from app.ingest.location import record_ping
from app.integrations.twilio_client import send_message as twilio_send_message
from app.integrations.twilio_client import valid_signature
from app.phone_link import create_link_token
from app.ratelimit import allow
from app.users import get_or_create_owner, user_for_phone

log = logging.getLogger(__name__)

TWIML_ACK = "<?xml version='1.0' encoding='UTF-8'?><Response></Response>"

# Caps a single sender's agent-loop calls (the expensive part - live Anthropic + Google
# API requests per turn), not conversation pace in general.
MESSAGE_RATE_LIMIT = 10
MESSAGE_RATE_WINDOW_S = 60
RATE_LIMIT_MESSAGE = "You're sending messages faster than I can keep up - give me a minute and try again."

ONBOARDING_MESSAGE = (
    "Thanks for reaching out - this number isn't linked to an account yet. "
    "Tap to connect it: {link}"
)


def _bare(number: str) -> str:
    return number.replace("whatsapp:", "").strip()


def send_on_channel(to: str, body: str, channel: str) -> None:
    """Dispatch an outbound message to the right integration for `channel`."""
    if channel == "meta_whatsapp":
        from app.integrations import meta_whatsapp

        meta_whatsapp.send_message(to, body)
    elif channel == "slack":
        from app.integrations import slack

        slack.send_message(to, body)
    else:
        twilio_send_message(to, body, channel=channel)


def process_inbound(from_raw: str, body: str, channel: str) -> None:
    """Background task: runs the agent loop and replies on the same channel."""
    from_number = _bare(from_raw)
    db = SessionLocal()
    try:
        # Slack is single-tenant (one workspace, installed by the owner) - a stranger can't
        # DM this bot the way anyone could text WhatsApp's public number, so there's no
        # phone number to match against.
        if channel == "slack":
            user = get_or_create_owner(db)
        else:
            user = user_for_phone(db, from_number)
            if user is None:
                log.info("unknown %s number %s - sending onboarding reply", channel, from_number)
                token = create_link_token(db, from_number, channel)
                link = f"{settings.public_base_url}/link-phone?token={token}"
                send_on_channel(from_number, ONBOARDING_MESSAGE.format(link=link), channel)
                return
        if not allow(f"{channel}:{from_number}", max_calls=MESSAGE_RATE_LIMIT, window_s=MESSAGE_RATE_WINDOW_S):
            log.warning("rate limit hit for %s on %s", from_number, channel)
            send_on_channel(from_number, RATE_LIMIT_MESSAGE, channel)
            return
        user.last_inbound_at = datetime.now(timezone.utc)
        db.commit()
        reply = handle_message(db, user_id=user.id, text=body, channel=channel)
        send_on_channel(from_number, reply, channel)
    except Exception:
        log.exception("failed handling %s from %s", channel, from_raw)
        send_on_channel(
            from_number, "Something went wrong on my end. Try again shortly.", channel
        )
    finally:
        db.close()


def process_inbound_location(from_raw: str, lat: float, lon: float, channel: str) -> None:
    """Background task: records a shared WhatsApp location pin and acks it."""
    from_number = _bare(from_raw)
    db = SessionLocal()
    try:
        user = user_for_phone(db, from_number)
        if user is None:
            log.warning("ignoring %s location from unknown number %s", channel, from_number)
            return
        ping = record_ping(db, user.id, lat=lat, lon=lon, source=channel)
        where = ping.place or f"{lat:.4f}, {lon:.4f}"
        send_on_channel(from_number, f"Got it - noted you're near {where}.", channel)
    except Exception:
        log.exception("failed handling %s location from %s", channel, from_raw)
    finally:
        db.close()


async def twilio_webhook(request: Request, background: BackgroundTasks, channel: str) -> Response:
    form = {k: str(v) for k, v in (await request.form()).items()}
    url = f"{settings.public_base_url}/webhooks/{channel}"
    signature = request.headers.get("x-twilio-signature", "")
    if not valid_signature(url, form, signature):
        log.warning("rejected %s webhook: bad signature", channel)
        return Response(status_code=403)

    background.add_task(
        process_inbound, form.get("From", ""), form.get("Body", "").strip(), channel
    )
    return Response(content=TWIML_ACK, media_type="application/xml")
