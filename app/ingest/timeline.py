"""Read/write helpers for the canonical timeline (TimelineItem)."""

from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import TimelineItem
from app.proactivity.types import TLEmail, TLEvent


def aware(dt: datetime) -> datetime:
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def upsert_item(db: Session, user_id: int, *, source: str, external_id: str, **fields) -> TimelineItem:
    item = db.scalar(
        select(TimelineItem).where(
            TimelineItem.user_id == user_id,
            TimelineItem.source == source,
            TimelineItem.external_id == external_id,
        )
    )
    if item is None:
        item = TimelineItem(user_id=user_id, source=source, external_id=external_id)
        db.add(item)
    for key, value in fields.items():
        setattr(item, key, value)
    item.ingested_at = datetime.now(timezone.utc)
    return item


def delete_item(db: Session, user_id: int, source: str, external_id: str) -> None:
    item = db.scalar(
        select(TimelineItem).where(
            TimelineItem.user_id == user_id,
            TimelineItem.source == source,
            TimelineItem.external_id == external_id,
        )
    )
    if item is not None:
        db.delete(item)


def emails(db: Session, user_id: int) -> list[TimelineItem]:
    return list(
        db.scalars(
            select(TimelineItem).where(
                TimelineItem.user_id == user_id, TimelineItem.kind == "email"
            )
        ).all()
    )


def receipts(db: Session, user_id: int, limit: int = 20) -> list[TimelineItem]:
    return list(
        db.scalars(
            select(TimelineItem)
            .where(TimelineItem.user_id == user_id, TimelineItem.kind == "receipt")
            .order_by(TimelineItem.occurred_at.desc())
            .limit(limit)
        ).all()
    )


def events(db: Session, user_id: int) -> list[TimelineItem]:
    return list(
        db.scalars(
            select(TimelineItem)
            .where(TimelineItem.user_id == user_id, TimelineItem.kind == "event")
            .order_by(TimelineItem.occurred_at)
        ).all()
    )


# ---- adapters to the proactivity timeline types --------------------------

def to_tl_email(item: TimelineItem, owner_email: str) -> TLEmail:
    if item.is_from_owner:
        sender = item.from_addr or owner_email
        recipient = item.to_addr or ""
    else:
        sender = item.from_addr or ""
        recipient = item.to_addr or owner_email
    return TLEmail(
        sender=sender,
        recipient=recipient,
        subject=item.title,
        body=item.body,
        sent_at=aware(item.occurred_at),
        is_from_owner=item.is_from_owner,
    )


def to_tl_event(item: TimelineItem) -> TLEvent:
    end_raw = (item.data or {}).get("end")
    try:
        end = aware(datetime.fromisoformat(end_raw)) if end_raw else aware(item.occurred_at)
    except ValueError:
        end = aware(item.occurred_at)
    return TLEvent(
        title=item.title,
        location=item.location,
        start_at=aware(item.occurred_at),
        end_at=end,
    )
