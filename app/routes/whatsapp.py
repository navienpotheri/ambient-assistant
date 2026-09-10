from __future__ import annotations

from fastapi import APIRouter, BackgroundTasks, Request, Response

from app.messaging import twilio_webhook

router = APIRouter()


@router.post("/webhooks/whatsapp")
async def inbound_whatsapp(request: Request, background: BackgroundTasks) -> Response:
    return await twilio_webhook(request, background, "whatsapp")
