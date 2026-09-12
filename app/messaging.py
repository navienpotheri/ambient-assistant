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
from app.users import get_or_create_owner

log = logging.getLogger(__name__)

TWIML_ACK = "<?xml version='1.0' encoding='UTF-8'?><Response></Response>"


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
        owner = get_or_create_owner(db)
        # Slack is single-tenant (one workspace, installed by the owner) - a stranger can't
        # DM this bot the way anyone could text WhatsApp's public number, so there's no
        # phone number to match against.
        if channel != "slack" and from_number != _bare(owner.phone):
            log.warning("ignoring %s from unknown number %s", channel, from_number)
            return
        owner.last_inbound_at = datetime.now(timezone.utc)
        db.commit()
        reply = handle_message(db, user_id=owner.id, text=body)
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
        owner = get_or_create_owner(db)
        if from_number != _bare(owner.phone):
            log.warning("ignoring %s location from unknown number %s", channel, from_number)
            return
        ping = record_ping(db, owner.id, lat=lat, lon=lon, source=channel)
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
