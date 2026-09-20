"""Incremental sync of one connected Google account into the timeline.

`sync_account(...)` is the entry point. It takes reader objects (real ones from
google_api, fakes in tests) so nothing here touches the network directly.
"""

from __future__ import annotations

import logging
import re
from datetime import datetime, timedelta, timezone

from googleapiclient.errors import HttpError
from sqlalchemy.orm import Session

from app.config import settings
from app.ingest import timeline as tl
from app.ingest.google_api import HistoryTooOld, SyncTokenInvalid
from app.models import GoogleSyncState, OAuthAccount

_ADDR_RE = re.compile(r"<([^>]+)>")


def _extract_addr(raw: str) -> str:
    m = _ADDR_RE.search(raw or "")
    return (m.group(1) if m else (raw or "")).strip().lower()

log = logging.getLogger(__name__)

# Gmail's own classifier, already computed - far more reliable than guessing bulk senders
# ourselves. A real inbox is mostly newsletters/receipts; none of that belongs in a timeline
# meant to drive "you owe someone a reply" nudges. Owner-sent mail is never labeled this way.
_BULK_LABELS = {"CATEGORY_PROMOTIONS", "CATEGORY_SOCIAL", "CATEGORY_FORUMS", "CATEGORY_UPDATES"}

# Known order/booking-confirmation senders. Gmail often files these under CATEGORY_UPDATES
# too (same label as pure newsletters), but they carry real transactional value - so they're
# pulled out as their own kind="receipt" *before* the bulk check, rather than dropped by it.
# kind="receipt" (not "email") keeps them out of tlq.emails(), so they never reach the
# promise/deadline/awaiting-reply detectors, which have no use for "your order is confirmed".
_COMMERCE_DOMAINS = {
    "zomato.com": "zomato",
    "zeptonow.com": "zepto",
    "blinkit.com": "blinkit",
    "grofers.com": "blinkit",  # blinkit's former name
    "uber.com": "uber",
    "amazon.in": "amazon",
    "amazon.com": "amazon",
    "pvrcinemas.com": "pvr",
}

# These vendors also send marketing/recommendation mail from the same domain as their real
# order confirmations, so the domain check alone over-matches - "we found something you might
# like" is not an order. Recognized by subject, not sender, since that's all that distinguishes
# them.
_MARKETING_SUBJECT_RE = re.compile(
    r"\b(you might like|recommended for you|based on your|back in stock|price drop|"
    r"deal(s)? (for|on) you|top picks|don'?t miss)\b",
    re.I,
)

# Gmail's own CATEGORY_* labels aren't reliable enough on their own - the same newsletter
# has been observed landing under CATEGORY_UPDATES one day and CATEGORY_PERSONAL the next,
# slipping the bulk-label check and reaching detectors that assume a real person wrote it
# (e.g. awaiting_reply flagging "ETTelecom Latest News is waiting on a reply"). A sender
# address pattern is a second, independent signal that doesn't depend on Gmail's own
# classifier being consistent.
_BULK_SENDER_RE = re.compile(
    r"(?:^|[<.\-_])(no-?reply|newsletter|digest|notifications?|updates?|alerts?)(?:[.\-_@])",
    re.I,
)


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _is_bulk(msg: dict) -> bool:
    if msg.get("is_from_owner"):
        return False
    if _BULK_LABELS.intersection(msg.get("labels", [])):
        return True
    return bool(_BULK_SENDER_RE.search(msg.get("from") or ""))


def _vendor(msg: dict) -> str | None:
    if msg.get("is_from_owner"):
        return None
    if _MARKETING_SUBJECT_RE.search(msg.get("subject") or ""):
        return None
    sender = (msg.get("from") or "").lower()
    for domain, vendor in _COMMERCE_DOMAINS.items():
        if domain in sender:
            return vendor
    return None


def _state(db: Session, account: OAuthAccount) -> GoogleSyncState:
    if account.sync_state is None:
        account.sync_state = GoogleSyncState(account_id=account.id)
        db.add(account.sync_state)
        db.flush()
    return account.sync_state


def _ingest_email(db: Session, user_id: int, msg: dict) -> None:
    vendor = _vendor(msg)
    if vendor is None and _is_bulk(msg):
        return
    tl.upsert_item(
        db,
        user_id,
        source="gmail",
        external_id=msg["id"],
        kind="receipt" if vendor else "email",
        title=msg["subject"],
        body=msg["snippet"],
        from_addr=msg["from"],
        to_addr=msg["to"],
        is_from_owner=bool(msg["is_from_owner"]),
        occurred_at=tl.aware(msg["date"]),
        data={"thread_id": msg.get("thread_id", ""), **({"vendor": vendor} if vendor else {})},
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
        data={"end": e.get("end"), "attendees": e.get("attendees", []), "link": e.get("link")},
    )


def _is_rate_limited(exc: HttpError) -> bool:
    if exc.resp.status == 429:
        return True
    if exc.resp.status != 403:
        return False
    reason = ""
    try:
        reason = (exc.error_details or [{}])[0].get("reason", "")
    except (AttributeError, IndexError, TypeError):
        pass
    return exc.resp.status == 403 and ("rateLimitExceeded" in str(exc) or "rateLimitExceeded" in reason)


def _ingest_message(db: Session, user_id: int, reader, mid: str, account_email: str) -> bool:
    """Fetch and ingest one message. Returns False (and logs) if it 404s - Gmail's history
    API can list a message that's since been permanently deleted before we fetch its body,
    and one missing message shouldn't abort the whole sync."""
    try:
        msg = reader.get_message(mid)
        # Gmail's own SENT label is the only signal google_api.py has for is_from_owner,
        # but it depends on the message having gone through Gmail's own send path - a
        # message sent via a third-party client over IMAP can land in the mailbox without
        # ever getting labeled SENT, even though the From address is unmistakably the
        # owner's own. Cross-checking the address catches that case without weakening the
        # existing label-based check (this only ever adds true positives).
        if not msg["is_from_owner"] and _extract_addr(msg.get("from")) == account_email.lower():
            msg["is_from_owner"] = True
        _ingest_email(db, user_id, msg)
        return True
    except HttpError as exc:
        if exc.resp.status == 404:
            log.warning("gmail message %s for %s no longer exists - skipping", mid, account_email)
            return False
        raise


def sync_gmail(db: Session, user_id: int, account: OAuthAccount, reader) -> int:
    state = _state(db, account)
    seen = 0

    if not state.gmail_history_id:
        after = int((_now() - timedelta(days=settings.gmail_backfill_days)).timestamp())
        try:
            for mid in reader.list_message_ids_since(after):
                if _ingest_message(db, user_id, reader, mid, account.account_email):
                    seen += 1
        except HttpError as exc:
            if not _is_rate_limited(exc):
                raise
            # A big mailbox can blow through Gmail's per-minute quota mid-backfill. Stop here
            # rather than crash the whole sync (which would also block calendar sync, since
            # callers run them together) - and still record a history_id so the *next* sweep
            # continues incrementally instead of re-running this same doomed full backfill.
            log.warning(
                "gmail backfill for %s hit a rate limit after %d message(s) - "
                "switching to incremental sync from here",
                account.account_email, seen,
            )
        try:
            state.gmail_history_id = reader.current_history_id()
        except HttpError as exc:
            if not _is_rate_limited(exc):
                raise
            # Also rate-limited - leave history_id unset so the next sweep just retries the
            # backfill, but critically still fall through to the commit below: everything
            # ingested this round (upsert_item never commits on its own) must not be lost
            # just because this one follow-up call also got quota-blocked.
            log.warning(
                "gmail sync for %s also rate-limited fetching current historyId - "
                "will re-attempt backfill next sweep, but keeping %d ingested message(s)",
                account.account_email, seen,
            )
    else:
        try:
            ids, latest = reader.history_since(state.gmail_history_id)
        except HistoryTooOld:
            log.warning("gmail history expired for %s - re-backfilling", account.account_email)
            state.gmail_history_id = None
            db.commit()
            return sync_gmail(db, user_id, account, reader)
        try:
            for mid in ids:
                if _ingest_message(db, user_id, reader, mid, account.account_email):
                    seen += 1
        except HttpError as exc:
            if not _is_rate_limited(exc):
                raise
            # Don't advance history_id past what we actually finished - the unprocessed
            # tail of `ids` would otherwise be silently skipped on the next sync. Whatever
            # got ingested this round still needs to survive via the commit below.
            log.warning(
                "gmail incremental sync for %s hit a rate limit mid-batch - "
                "keeping %d ingested message(s), will retry the rest next sweep",
                account.account_email, seen,
            )
        else:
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
    """Run both syncs independently - a crash in one (e.g. Gmail hitting a quota this code
    can't recover from) must never stop the other from running."""
    result: dict = {}
    try:
        result["gmail"] = sync_gmail(db, user_id, account, gmail)
    except Exception:
        log.exception("gmail sync failed for %s", account.account_email)
        result["gmail"] = None
    try:
        result["calendar"] = sync_calendar(db, user_id, account, calendar)
    except Exception:
        log.exception("calendar sync failed for %s", account.account_email)
        result["calendar"] = None
    return result
