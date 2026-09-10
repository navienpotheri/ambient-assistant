from __future__ import annotations

import base64
import json
import logging

from fastapi import APIRouter, BackgroundTasks, Header, HTTPException, Request, Response
from pydantic import BaseModel
from sqlalchemy import select

from app.config import settings
from app.db import SessionLocal
from app.ingest.location import record_ping
from app.ingest.run import sync_one_account
from app.models import OAuthAccount
from app.users import get_or_create_owner

router = APIRouter()
log = logging.getLogger(__name__)


def _sync_account_by(*, email: str | None = None, account_id: int | None = None) -> None:
    db = SessionLocal()
    try:
        stmt = select(OAuthAccount).where(OAuthAccount.provider == "google")
        if account_id is not None:
            stmt = stmt.where(OAuthAccount.id == account_id)
        elif email is not None:
            stmt = stmt.where(OAuthAccount.account_email == email)
        else:
            return
        acct = db.scalar(stmt)
        if acct is None:
            log.warning("push for unknown account email=%s id=%s", email, account_id)
            return
        sync_one_account(db, acct, register_watches=False)
    except Exception:
        log.exception("push-triggered sync failed")
    finally:
        db.close()


@router.post("/webhooks/gmail")
async def gmail_push(request: Request, background: BackgroundTasks) -> Response:
    """Google Pub/Sub push subscription target for Gmail mailbox changes."""
    if settings.ingest_token and request.query_params.get("token") != settings.ingest_token:
        return Response(status_code=403)
    envelope = await request.json()
    try:
        raw = base64.b64decode(envelope["message"]["data"]).decode()
        payload = json.loads(raw)
        email = payload.get("emailAddress")
    except (KeyError, ValueError):
        return Response(status_code=204)  # ack malformed so Pub/Sub stops retrying
    if email:
        background.add_task(_sync_account_by, email=email)
    return Response(status_code=204)


@router.post("/webhooks/calendar")
async def calendar_push(
    background: BackgroundTasks,
    x_goog_resource_state: str | None = Header(default=None),
    x_goog_channel_token: str | None = Header(default=None),
) -> Response:
    """Google Calendar push channel notifications (payload-less; we resync on any change)."""
    if x_goog_resource_state in (None, "sync"):
        return Response(status_code=200)
    if x_goog_channel_token and x_goog_channel_token.startswith("acct:"):
        try:
            account_id = int(x_goog_channel_token.split(":", 1)[1])
        except ValueError:
            return Response(status_code=200)
        background.add_task(_sync_account_by, account_id=account_id)
    return Response(status_code=200)


class LocationIn(BaseModel):
    lat: float
    lon: float
    accuracy: float | None = None
    source: str = "manual"


@router.post("/ingest/location")
async def ingest_location(
    body: LocationIn,
    x_ingest_token: str | None = Header(default=None),
) -> dict:
    if not settings.ingest_token or x_ingest_token != settings.ingest_token:
        raise HTTPException(status_code=403, detail="bad or missing X-Ingest-Token")
    db = SessionLocal()
    try:
        user = get_or_create_owner(db)
        ping = record_ping(
            db,
            user.id,
            lat=body.lat,
            lon=body.lon,
            accuracy_m=body.accuracy,
            source=body.source,
        )
        return {"ok": True, "place": ping.place, "area": ping.area}
    finally:
        db.close()
