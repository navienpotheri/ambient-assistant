"""Register and renew Google push channels.

Push is an optimization on top of polling: Gmail needs a Pub/Sub topic
(GOOGLE_PUBSUB_TOPIC), Calendar needs a verified public HTTPS callback. When either
isn't configured we skip it and the poller keeps things fresh.
"""

from __future__ import annotations

import logging
import secrets
from datetime import datetime, timezone

from sqlalchemy.orm import Session

from app.config import settings
from app.ingest.google_sync import _state
from app.models import OAuthAccount

log = logging.getLogger(__name__)

RENEW_WITHIN_HOURS = 24


def _ms_to_dt(ms) -> datetime:
    return datetime.fromtimestamp(int(ms) / 1000, tz=timezone.utc)


def _expiring(dt: datetime | None) -> bool:
    if dt is None:
        return True
    # SQLite drops tzinfo on round-trip even for DateTime(timezone=True) columns.
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    remaining = dt - datetime.now(timezone.utc)
    return remaining.total_seconds() < RENEW_WITHIN_HOURS * 3600


def ensure_gmail_watch(db: Session, account: OAuthAccount, reader, *, force: bool = False) -> bool:
    if not settings.google_pubsub_topic:
        return False
    state = _state(db, account)
    if not force and not _expiring(state.gmail_watch_expiration):
        return False
    try:
        res = reader.start_watch(settings.google_pubsub_topic)
    except Exception as exc:  # noqa: BLE001
        log.warning("gmail watch failed for %s: %s", account.account_email, exc)
        return False
    state.gmail_watch_expiration = _ms_to_dt(res["expiration"])
    if not state.gmail_history_id:
        state.gmail_history_id = str(res.get("historyId", "")) or None
    db.commit()
    log.info("gmail watch set for %s until %s", account.account_email, state.gmail_watch_expiration)
    return True


def ensure_calendar_watch(db: Session, account: OAuthAccount, reader, *, force: bool = False) -> bool:
    callback = f"{settings.public_base_url}/webhooks/calendar"
    if not callback.startswith("https://"):
        return False
    state = _state(db, account)
    if not force and not _expiring(state.calendar_channel_expiration):
        return False
    if state.calendar_channel_id and state.calendar_resource_id:
        try:
            reader.stop_channel(state.calendar_channel_id, state.calendar_resource_id)
        except Exception as exc:  # noqa: BLE001
            log.debug("stop old channel failed: %s", exc)
    channel_id = secrets.token_urlsafe(16)
    token = f"acct:{account.id}"
    try:
        res = reader.start_watch(callback, channel_id, token)
    except Exception as exc:  # noqa: BLE001
        log.warning("calendar watch failed for %s: %s", account.account_email, exc)
        return False
    state.calendar_channel_id = channel_id
    state.calendar_resource_id = res.get("resourceId")
    state.calendar_channel_expiration = _ms_to_dt(res["expiration"]) if res.get("expiration") else None
    db.commit()
    log.info("calendar watch set for %s (channel %s)", account.account_email, channel_id)
    return True
