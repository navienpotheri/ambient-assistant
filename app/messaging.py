"""Shared inbound-message handling for the SMS and WhatsApp Twilio webhooks."""

from __future__ import annotations

import logging
from datetime import datetime, timezone

from fastapi import BackgroundTasks, Request, Response

from app.agent.loop import handle_message
from app.config import settings
from app.db import SessionLocal
from app.integrations.twilio_client import send_message, valid_signature
from app.users import get_or_create_owner

log = logging.getLogger(__name__)

TWIML_ACK = "<?xml version='1.0' encoding='UTF-8'?><Response></Response>"


def _bare(number: str) -> str:
    return number.replace("whatsapp:", "").strip()


def process_inbound(from_raw: str, body: str, channel: str) -> None:
    """Background task: runs the agent loop and replies on the same channel."""
    from_number = _bare(from_raw)
    db = SessionLocal()
    try:
        owner = get_or_create_owner(db)
        if from_number != _bare(owner.phone):
            log.warning("ignoring %s from unknown number %s", channel, from_number)
            return
        owner.last_inbound_at = datetime.now(timezone.utc)
        db.commit()
        reply = handle_message(db, user_id=owner.id, text=body)
        send_message(from_number, reply, channel=channel)
    except Exception:
        log.exception("failed handling %s from %s", channel, from_raw)
        send_message(
            from_number, "Something went wrong on my end. Try again shortly.", channel=channel
        )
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
