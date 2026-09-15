"""Pure read (and one narrow, safe mutation) queries for displaying proactivity state -
e.g. in the dashboard's proactivity panel. Deliberately separate from engine.py: every
query there is fused with a delivery side effect (marks sent, advances dedup state), which
makes them unsafe to reuse for a plain "show me what's pending" GET endpoint.
"""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Nudge, Reminder


def list_pending_nudges(db: Session, user_id: int) -> list[Nudge]:
    return list(
        db.scalars(
            select(Nudge)
            .where(Nudge.user_id == user_id, Nudge.status == "pending")
            .order_by(Nudge.created_at.desc())
        ).all()
    )


def list_pending_reminders(db: Session, user_id: int) -> list[Reminder]:
    return list(
        db.scalars(
            select(Reminder)
            .where(Reminder.user_id == user_id, Reminder.status == "pending")
            .order_by(Reminder.due_at.asc())
        ).all()
    )


def dismiss_nudge(db: Session, user_id: int, nudge_id: int) -> Nudge | None:
    """Scoped by both id and user_id - never trust the id alone. Only mutates a nudge
    that's still "pending"; if the sweep already delivered it (or it was already
    dismissed) between a dashboard poll and this call, treat it as a harmless no-op
    rather than an error - not a bug the caller needs to handle specially."""
    nudge = db.scalar(
        select(Nudge).where(Nudge.id == nudge_id, Nudge.user_id == user_id)
    )
    if nudge is None:
        return None
    if nudge.status == "pending":
        nudge.status = "dismissed"
        db.commit()
    return nudge
