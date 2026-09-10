from __future__ import annotations

from fastapi import APIRouter, BackgroundTasks, Request, Response

from app.messaging import twilio_webhook

router = APIRouter()


@router.post("/webhooks/sms")
async def inbound_sms(request: Request, background: BackgroundTasks) -> Response:
    return await twilio_webhook(request, background, "sms")
