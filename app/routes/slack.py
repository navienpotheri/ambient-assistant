from __future__ import annotations

import logging

from fastapi import APIRouter, BackgroundTasks, Request, Response

from app.integrations import slack
from app.messaging import process_inbound_slack

router = APIRouter()
log = logging.getLogger(__name__)


@router.post("/webhooks/slack")
async def inbound(request: Request, background: BackgroundTasks) -> Response:
    raw = await request.body()
    if not slack.valid_signature(
        request.headers.get("x-slack-request-timestamp", ""),
        raw,
        request.headers.get("x-slack-signature", ""),
    ):
        log.warning("rejected slack webhook: bad signature")
        return Response(status_code=403)

    payload = await request.json()
    if payload.get("type") == "url_verification":
        # One-time handshake when you save the Events API Request URL in Slack's app config.
        return Response(content=payload.get("challenge", ""), media_type="text/plain")

    parsed = slack.parse_inbound(payload)
    if parsed is not None:
        team_id, channel, text = parsed
        background.add_task(process_inbound_slack, team_id, channel, text)
    return Response(status_code=200)
