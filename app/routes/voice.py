"""Phone-call interaction via Twilio Voice: a turn-based <Gather>/<Say> loop that
runs each transcribed utterance through the same agent loop text messages use.

Twilio's webhook timeout means a slow agent turn (a tool call that hits a slow API)
can outrun the caller's patience before TwiML even comes back - this is fine for
quick answers but not yet tuned for anything that triggers a long tool chain.
"""

from __future__ import annotations

import logging
from xml.sax.saxutils import escape

from fastapi import APIRouter, Request, Response

from app.agent.loop import handle_message
from app.config import settings
from app.db import SessionLocal
from app.integrations.twilio_client import valid_signature
from app.users import get_or_create_owner

router = APIRouter()
log = logging.getLogger(__name__)

_GATHER_ACTION = "/webhooks/voice/gather"


def _twiml_gather(prompt: str) -> Response:
    xml = (
        "<?xml version='1.0' encoding='UTF-8'?>"
        "<Response>"
        f"<Gather input='speech' action='{_GATHER_ACTION}' method='POST' speechTimeout='auto'>"
        f"<Say>{escape(prompt)}</Say>"
        "</Gather>"
        "<Say>I didn't hear anything - goodbye.</Say>"
        "</Response>"
    )
    return Response(content=xml, media_type="application/xml")


def _twiml_reject(message: str) -> Response:
    xml = (
        "<?xml version='1.0' encoding='UTF-8'?>"
        f"<Response><Say>{escape(message)}</Say></Response>"
    )
    return Response(content=xml, media_type="application/xml")


async def _validated_form(request: Request, path: str) -> dict | None:
    form = {k: str(v) for k, v in (await request.form()).items()}
    url = f"{settings.public_base_url}{path}"
    signature = request.headers.get("x-twilio-signature", "")
    if not valid_signature(url, form, signature):
        log.warning("rejected voice webhook %s: bad signature", path)
        return None
    return form


@router.post("/webhooks/voice")
async def voice_incoming(request: Request) -> Response:
    form = await _validated_form(request, "/webhooks/voice")
    if form is None:
        return Response(status_code=403)

    caller = form.get("From", "").strip()
    db = SessionLocal()
    try:
        owner = get_or_create_owner(db)
        if caller != owner.phone.strip():
            log.warning("rejected voice call from unknown number %s", caller)
            return _twiml_reject("Sorry, this line isn't available to you.")
    finally:
        db.close()

    return _twiml_gather(f"Hi, this is {settings.assistant_name}. What can I help with?")


@router.post("/webhooks/voice/gather")
async def voice_gather(request: Request) -> Response:
    form = await _validated_form(request, "/webhooks/voice/gather")
    if form is None:
        return Response(status_code=403)

    text = form.get("SpeechResult", "").strip()
    if not text:
        return _twiml_gather("Sorry, I didn't catch that - could you say it again?")

    db = SessionLocal()
    try:
        owner = get_or_create_owner(db)
        reply = handle_message(db, user_id=owner.id, text=text)
    except Exception:
        log.exception("voice call agent turn failed")
        reply = "Something went wrong on my end - try again in a moment."
    finally:
        db.close()

    return _twiml_gather(reply)
