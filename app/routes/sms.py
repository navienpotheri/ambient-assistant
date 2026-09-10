from __future__ import annotations

import logging

from fastapi import APIRouter, BackgroundTasks, Depends, Form, Header, Request, Response
from sqlalchemy.orm import Session

from app.agent.loop import handle_message
from app.config import settings
from app.db import SessionLocal, get_db
from app.integrations.twilio_client import send_sms, valid_signature
from app.users import get_or_create_owner, user_for_phone

router = APIRouter()
log = logging.getLogger(__name__)

_TWIML_ACK = "<?xml version='1.0' encoding='UTF-8'?><Response></Response>"


def _process(from_number: str, body: str) -> None:
    """Runs in a background task so Twilio's webhook returns immediately."""
    db = SessionLocal()
    try:
        user = user_for_phone(db, from_number)
        if user is None:
            return
        reply = handle_message(db, user_id=user.id, text=body)
        send_sms(from_number, reply)
    except Exception:
        log.exception("failed handling sms from %s", from_number)
        send_sms(from_number, "Something went wrong on my end. Try again shortly.")
    finally:
        db.close()


@router.post("/webhooks/sms")
async def inbound_sms(
    request: Request,
    background: BackgroundTasks,
    From: str = Form(...),
    Body: str = Form(""),
    x_twilio_signature: str | None = Header(default=None),
    db: Session = Depends(get_db),
) -> Response:
    form = {k: str(v) for k, v in (await request.form()).items()}
    url = f"{settings.public_base_url}/webhooks/sms"
    if not valid_signature(url, form, x_twilio_signature or ""):
        log.warning("rejected sms webhook: bad signature")
        return Response(status_code=403)

    owner = get_or_create_owner(db)
    if From != owner.phone:
        log.warning("ignoring sms from unknown number %s", From)
        return Response(content=_TWIML_ACK, media_type="application/xml")

    background.add_task(_process, From, Body.strip())
    return Response(content=_TWIML_ACK, media_type="application/xml")
