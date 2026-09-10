"""The sweep: triggers -> detectors -> candidates -> policy -> outputs.

Runs on a clock (see scripts/run_sweep.py), not on a request. Phase 0 works on the
synthetic timeline; a Google-backed timeline is a Phase 1 add.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import settings
from app.integrations.twilio_client import send_sms
from app.models import Message, Nudge, SyntheticEmail, SyntheticEvent, User
from app.proactivity.detectors import ALL_DETECTORS, meeting_prep
from app.proactivity.policy import PolicyConfig, decide
from app.proactivity.types import Candidate, TLEmail, TLEvent, Timeline

log = logging.getLogger(__name__)


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _aware(dt: datetime) -> datetime:
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


@dataclass
class SweepResult:
    now: datetime
    candidates: list[Candidate] = field(default_factory=list)
    nudges: list[str] = field(default_factory=list)
    digest_items: list[str] = field(default_factory=list)
    skipped: str | None = None


def _load_timeline(db: Session, user_id: int) -> Timeline:
    emails = [
        TLEmail(
            sender=r.sender,
            recipient=r.recipient,
            subject=r.subject,
            body=r.body,
            sent_at=_aware(r.sent_at),
            is_from_owner=r.is_from_owner,
        )
        for r in db.scalars(
            select(SyntheticEmail).where(SyntheticEmail.user_id == user_id)
        ).all()
    ]
    events = [
        TLEvent(title=r.title, location=r.location, start_at=_aware(r.start_at), end_at=_aware(r.end_at))
        for r in db.scalars(
            select(SyntheticEvent).where(SyntheticEvent.user_id == user_id)
        ).all()
    ]
    owner_email = settings.owner_email or "you@example.com"
    return Timeline(owner_email=owner_email.lower(), emails=emails, events=events)


def _recent_keys(db: Session, user_id: int, now: datetime, days: int) -> set[str]:
    cutoff = now - timedelta(days=days)
    rows = db.scalars(
        select(Nudge.subject_key).where(
            Nudge.user_id == user_id, Nudge.created_at >= cutoff
        )
    ).all()
    return set(rows)


def _sent_last_24h(db: Session, user_id: int, now: datetime) -> int:
    cutoff = now - timedelta(hours=24)
    rows = db.scalars(
        select(Nudge.id).where(
            Nudge.user_id == user_id,
            Nudge.disposition == "nudge",
            Nudge.status == "sent",
            Nudge.sent_at.is_not(None),
            Nudge.sent_at >= cutoff,
        )
    ).all()
    return len(rows)


def run_sweep(
    db: Session, user_id: int, *, now: datetime | None = None, send: bool = True
) -> SweepResult:
    now = now or _utcnow()
    if settings.context_source != "synthetic":
        return SweepResult(now=now, skipped="proactivity runs on the synthetic timeline only in Phase 0")

    tl = _load_timeline(db, user_id)

    candidates: list[Candidate] = []
    for detector in ALL_DETECTORS:
        if detector is meeting_prep:
            candidates += detector(tl, now, settings.proactivity_prep_window_hours)
        else:
            candidates += detector(tl, now)

    # one candidate per subject_key - keep the highest-value read
    best: dict[str, Candidate] = {}
    for c in sorted(candidates, key=lambda x: x.value, reverse=True):
        best.setdefault(c.subject_key, c)
    candidates = list(best.values())

    recent = _recent_keys(db, user_id, now, settings.proactivity_dedup_days)
    fresh = [c for c in candidates if c.subject_key not in recent]
    sent24 = _sent_last_24h(db, user_id, now)

    decisions = decide(fresh, now=now, sent_last_24h=sent24, cfg=PolicyConfig.from_settings())

    result = SweepResult(now=now, candidates=candidates)
    owner = db.get(User, user_id)

    for d in decisions:
        if d.disposition == "suppress":
            continue
        nudge = Nudge(
            user_id=user_id,
            kind=d.candidate.kind,
            disposition=d.disposition,
            subject_key=d.candidate.subject_key,
            message=d.candidate.message,
            evidence=d.candidate.evidence,
            value=d.candidate.value,
            status="pending",
            created_at=now,  # honor an injected clock so dedup lines up
        )
        db.add(nudge)
        db.flush()

        if d.disposition == "nudge":
            if send and owner and owner.phone:
                send_sms(owner.phone, d.candidate.message)
                db.add(Message(user_id=user_id, role="assistant", text=d.candidate.message))
            nudge.status = "sent"
            nudge.sent_at = now
            result.nudges.append(d.candidate.message)
        else:
            result.digest_items.append(d.candidate.message)

    db.commit()
    log.info(
        "sweep for user %s: %d candidates, %d nudged, %d held",
        user_id,
        len(candidates),
        len(result.nudges),
        len(result.digest_items),
    )
    return result


def build_digest(
    db: Session, user_id: int, *, now: datetime | None = None, send: bool = True
) -> str | None:
    now = now or _utcnow()
    pending = list(
        db.scalars(
            select(Nudge)
            .where(
                Nudge.user_id == user_id,
                Nudge.disposition == "digest",
                Nudge.status == "pending",
            )
            .order_by(Nudge.value.desc())
        ).all()
    )
    if not pending:
        return None

    lines = ["A few things when you have a sec:"]
    lines += [f"{i}. {n.message}" for i, n in enumerate(pending, 1)]
    text = "\n".join(lines)

    owner = db.get(User, user_id)
    if send and owner and owner.phone:
        send_sms(owner.phone, text)
        db.add(Message(user_id=user_id, role="assistant", text=text))
    for n in pending:
        n.status = "sent"
        n.sent_at = now
    db.commit()
    return text
