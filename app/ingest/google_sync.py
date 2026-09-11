"""Incremental sync of one connected Google account into the timeline.

`sync_account(...)` is the entry point. It takes reader objects (real ones from
google_api, fakes in tests) so nothing here touches the network directly.
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone

from sqlalchemy.orm import Session

from app.config import settings
from app.ingest import timeline as tl
from app.ingest.google_api import HistoryTooOld, SyncTokenInvalid
from app.models import GoogleSyncState, OAuthAccount

log = logging.getLogger(__name__)

# Gmail's own classifier, already computed - far more reliable than guessing bulk senders
# ourselves. A real inbox is mostly newsletters/receipts; none of that belongs in a timeline
# meant to drive "you owe someone a reply" nudges. Owner-sent mail is never labeled this way.
_BULK_LABELS = {"CATEGORY_PROMOTIONS", "CATEGORY_SOCIAL", "CATEGORY_FORUMS", "CATEGORY_UPDATES"}


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _is_bulk(msg: dict) -> bool:
    return not msg.get("is_from_owner") and _BULK_LABELS.intersection(msg.get("labels", []))


def _state(db: Session, account: OAuthAccount) -> GoogleSyncState:
    if account.sync_state is None:
        account.sync_state = GoogleSyncState(account_id=account.id)
        db.add(account.sync_state)
        db.flush()
    return account.sync_state


def _ingest_email(db: Session, user_id: int, msg: dict) -> None:
    if _is_bulk(msg):
        return
    tl.upsert_item(
        db,
        user_id,
        source="gmail",
        external_id=msg["id"],
        kind="email",
        title=msg["subject"],
        body=msg["snippet"],
        from_addr=msg["from"],
        to_addr=msg["to"],
        is_from_owner=bool(msg["is_from_owner"]),
        occurred_at=tl.aware(msg["date"]),
        data={"thread_id": msg.get("thread_id", "")},
    )


def _ingest_event(db: Session, user_id: int, e: dict) -> None:
    if e["status"] == "cancelled":
        tl.delete_item(db, user_id, "gcal", e["id"])
        return
    start_raw = e.get("start")
    if not start_raw:
        return
    try:
        start = tl.aware(datetime.fromisoformat(start_raw.replace("Z", "+00:00")))
    except ValueError:
        return
    tl.upsert_item(
        db,
        user_id,
        source="gcal",
        external_id=e["id"],
        kind="event",
        title=e["summary"],
        body=e.get("description", ""),
        location=e.get("location"),
        from_addr=e.get("organizer", ""),
        is_from_owner=bool(e.get("self_organized")),
        occurred_at=start,
        data={"end": e.get("end"), "attendees": e.get("attendees", [])},
    )


def sync_gmail(db: Session, user_id: int, account: OAuthAccount, reader) -> int:
    state = _state(db, account)
    seen = 0

    if not state.gmail_history_id:
        after = int((_now() - timedelta(days=settings.gmail_backfill_days)).timestamp())
        for mid in reader.list_message_ids_since(after):
            _ingest_email(db, user_id, reader.get_message(mid))
            seen += 1
        state.gmail_history_id = reader.current_history_id()
    else:
        try:
            ids, latest = reader.history_since(state.gmail_history_id)
        except HistoryTooOld:
            log.warning("gmail history expired for %s - re-backfilling", account.account_email)
            state.gmail_history_id = None
            db.commit()
            return sync_gmail(db, user_id, account, reader)
        for mid in ids:
            _ingest_email(db, user_id, reader.get_message(mid))
            seen += 1
        state.gmail_history_id = latest

    state.last_gmail_sync_at = _now()
    db.commit()
    log.info("gmail sync %s: %d message(s)", account.account_email, seen)
    return seen


def sync_calendar(db: Session, user_id: int, account: OAuthAccount, reader) -> int:
    state = _state(db, account)
    time_min = None if state.calendar_sync_token else _now() - timedelta(
        days=settings.calendar_backfill_days
    )
    try:
        items, token = reader.list_events(sync_token=state.calendar_sync_token, time_min=time_min)
    except SyncTokenInvalid:
        log.warning("calendar sync token invalid for %s - full resync", account.account_email)
        state.calendar_sync_token = None
        items, token = reader.list_events(
            sync_token=None, time_min=_now() - timedelta(days=settings.calendar_backfill_days)
        )

    for e in items:
        _ingest_event(db, user_id, e)
    if token:
        state.calendar_sync_token = token
    state.last_calendar_sync_at = _now()
    db.commit()
    log.info("calendar sync %s: %d event(s)", account.account_email, len(items))
    return len(items)


def sync_account(db: Session, user_id: int, account: OAuthAccount, *, gmail, calendar) -> dict:
    return {
        "gmail": sync_gmail(db, user_id, account, gmail),
        "calendar": sync_calendar(db, user_id, account, calendar),
    }
