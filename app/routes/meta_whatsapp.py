from __future__ import annotations

import logging

from fastapi import APIRouter, BackgroundTasks, HTTPException, Request, Response

from app.integrations import meta_whatsapp
from app.messaging import (
    process_inbound,
    process_inbound_button,
    process_inbound_location,
    process_status_update,
)

router = APIRouter()
log = logging.getLogger(__name__)


@router.get("/webhooks/meta-whatsapp")
async def verify(request: Request) -> Response:
    """Meta calls this once when you save the webhook config, to prove you own the URL."""
    challenge = meta_whatsapp.verify_webhook(
        request.query_params.get("hub.mode"),
        request.query_params.get("hub.verify_token"),
        request.query_params.get("hub.challenge"),
    )
    if challenge is None:
        raise HTTPException(status_code=403, detail="verify token mismatch")
    return Response(content=challenge, media_type="text/plain")


@router.post("/webhooks/meta-whatsapp")
async def inbound(request: Request, background: BackgroundTasks) -> Response:
    payload = await request.json()
    parsed = meta_whatsapp.parse_inbound(payload)
    if parsed is not None:
        from_number, body = parsed
        background.add_task(process_inbound, from_number, body, "meta_whatsapp")
        return Response(status_code=200)

    button = meta_whatsapp.parse_inbound_button(payload)
    if button is not None:
        from_number, button_id = button
        background.add_task(process_inbound_button, from_number, button_id, "meta_whatsapp")
        return Response(status_code=200)

    loc = meta_whatsapp.parse_inbound_location(payload)
    if loc is not None:
        from_number, lat, lon = loc
        background.add_task(process_inbound_location, from_number, lat, lon, "meta_whatsapp")
        return Response(status_code=200)

    for status in meta_whatsapp.extract_statuses(payload):
        if status.get("status") == "failed":
            log.error("Meta WhatsApp delivery failed: %s", status.get("errors"))
        else:
            log.info("Meta WhatsApp status: %s", status)
        wamid, state = status.get("id"), status.get("status")
        if wamid and state:
            background.add_task(process_status_update, wamid, state)
    return Response(status_code=200)
