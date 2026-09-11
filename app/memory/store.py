"""Durable memory: reconciles the proactivity detectors' output into persisted state.

Detectors re-derive candidates from the full timeline on every sweep (cheap, stateless,
easy to test). This module turns that ephemeral output into a durable ledger: OpenLoop rows
that persist across sweeps and resolve themselves when a detector stops flagging them, and
Entity rows tracking who the user actually corresponds with. Both are queryable independent
of any one sweep - e.g. by the `list_open_loops` agent tool during a live conversation.
"""

from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Entity, OpenLoop
from app.proactivity.types import Candidate, Timeline, norm_subject

OPEN_LOOP_KINDS = {"promise_made", "deadline_from_email", "awaiting_reply"}


def _aware(dt: datetime) -> datetime:
    """SQLite drops tzinfo on round-trip even for DateTime(timezone=True) columns."""
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def reconcile_open_loops(
    db: Session, user_id: int, candidates: list[Candidate], now: datetime
) -> None:
    fresh = {c.subject_key: c for c in candidates if c.kind in OPEN_LOOP_KINDS}

    existing = {
        ol.subject_key: ol
        for ol in db.scalars(
            select(OpenLoop).where(OpenLoop.user_id == user_id, OpenLoop.status == "open")
        )
    }

    for key, c in fresh.items():
        counterparty, _, topic = key.partition("|")
        ol = existing.get(key)
        if ol is None:
            db.add(
                OpenLoop(
                    user_id=user_id,
                    kind=c.kind,
                    subject_key=key,
                    counterparty=counterparty,
                    topic=topic,
                    message=c.message,
                    evidence=c.evidence,
                    deadline=c.deadline,
                    status="open",
                    opened_at=now,
                    last_seen_at=now,
                )
            )
        else:
            ol.kind = c.kind
            ol.message = c.message
            ol.evidence = c.evidence
            ol.deadline = c.deadline
            ol.last_seen_at = now

    for key, ol in existing.items():
        if key not in fresh:
            ol.status = "resolved"
            ol.resolved_at = now


def upsert_entities(db: Session, user_id: int, tl: Timeline, now: datetime) -> None:
    stats: dict[str, dict] = {}
    for e in tl.emails:
        email = e.recipient_email if e.is_from_owner else e.sender_email
        name = e.recipient_name if e.is_from_owner else e.sender_name
        if not email or email == tl.owner_email:
            continue
        s = stats.setdefault(
            email, {"name": name, "count": 0, "first": e.sent_at, "last": e.sent_at, "topic": ""}
        )
        s["count"] += 1
        if name:
            s["name"] = name
        if e.sent_at < s["first"]:
            s["first"] = e.sent_at
        if e.sent_at >= s["last"]:
            s["last"] = e.sent_at
            s["topic"] = norm_subject(e.subject)

    if not stats:
        return

    existing = {
        ent.email: ent
        for ent in db.scalars(
            select(Entity).where(Entity.user_id == user_id, Entity.email.in_(stats.keys()))
        )
    }
    for email, s in stats.items():
        ent = existing.get(email)
        if ent is None:
            db.add(
                Entity(
                    user_id=user_id,
                    name=s["name"] or email,
                    email=email,
                    first_seen_at=s["first"],
                    last_seen_at=s["last"],
                    interaction_count=s["count"],
                    last_topic=s["topic"],
                )
            )
        else:
            ent.name = s["name"] or ent.name
            ent.interaction_count = s["count"]
            ent.first_seen_at = min(_aware(ent.first_seen_at), s["first"])
            ent.last_seen_at = max(_aware(ent.last_seen_at), s["last"])
            ent.last_topic = s["topic"] or ent.last_topic


def list_open_loops(
    db: Session, user_id: int, status: str = "open", limit: int = 10
) -> list[OpenLoop]:
    q = select(OpenLoop).where(OpenLoop.user_id == user_id)
    if status != "all":
        q = q.where(OpenLoop.status == status)
    q = q.order_by(OpenLoop.last_seen_at.desc()).limit(limit)
    return list(db.scalars(q).all())
