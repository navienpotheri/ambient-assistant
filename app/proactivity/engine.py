"""The sweep: triggers -> detectors -> candidates -> policy -> outputs.

Runs on a clock (see scripts/run_sweep.py), not on a request. Reads the canonical
timeline, so it works the same whether items were seeded or ingested from Google.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import settings
from app.ingest import timeline as tlq
from app.models import Message, Nudge, Reminder, User
from app.proactivity.detectors import ALL_DETECTORS, meeting_prep
from app.proactivity.policy import PolicyConfig, decide
from app.proactivity.types import Candidate, Timeline, TLGoal, first_name

log = logging.getLogger(__name__)


def _compose_draft_body(kind: str, recipient_name: str) -> str:
    """Template body for a queued-action draft - no LLM call from inside the sweep (a
    cron job, not a conversation turn). A real starting point the user edits before
    sending, not a finished reply - drafts are never auto-sent, same as the chat tool."""
    name = first_name(recipient_name) or "there"
    if kind == "promise_made":
        return f"Hi {name},\n\nFollowing up as promised - this is on its way shortly.\n\n"
    return f"Hi {name},\n\nThanks for the note - I'm on this and will have it to you shortly.\n\n"


def _take_action(db: Session, user_id: int, candidate: Candidate) -> str:
    """Perform an actionable candidate's action (currently: draft a Gmail reply - never
    auto-sent) and return the message informing the user what was done. Falls back to the
    candidate's own ask-style message if the action can't be taken for any reason - a
    queued_action must still result in *something* being sent, not silently drop."""
    if not candidate.action or not candidate.action.get("to"):
        return candidate.message

    to = candidate.action["to"]
    recipient_name = candidate.action.get("recipient_name") or to
    raw_subject = (candidate.action.get("subject") or "").strip()
    subject = raw_subject if raw_subject.lower().startswith("re:") else f"Re: {raw_subject}".strip()
    body = _compose_draft_body(candidate.kind, recipient_name)

    try:
        from app.context.provider import TimelineProvider

        return TimelineProvider(db, user_id).create_draft(to, subject, body)
    except Exception:
        log.exception("failed to create queued-action draft for user %s", user_id)
        return candidate.message


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _aware(dt: datetime) -> datetime:
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def _deliver(db: Session, owner: User, text: str, now: datetime) -> tuple[bool, str | None]:
    """Send a proactive message on the primary channel and log it to history. Returns
    (delivered, wamid) - wamid is the provider's message id when the channel is meta_whatsapp
    and the send returned one, letting a caller track real delivery/read status later via the
    status webhook; None on other channels or if the provider didn't return one.

    Returns delivered=False (without raising) if the send itself failed - a dead channel token
    must never crash the sweep: that would not only drop this message but also leave
    the triggering nudge/reminder row un-marked, so it gets retried (and crashes again)
    every subsequent sweep forever, blocking everything else in the run too.
    """
    from app.messaging import send_on_channel  # local import - avoids a circular import

    channel = settings.primary_channel
    outside_window = False
    if channel in ("whatsapp", "meta_whatsapp") and owner.last_inbound_at is not None:
        gap = now - _aware(owner.last_inbound_at)
        outside_window = gap > timedelta(hours=24)

    wamid: str | None = None
    try:
        if outside_window and channel == "meta_whatsapp" and settings.whatsapp_proactive_template_name:
            from app.integrations import meta_whatsapp

            wamid = meta_whatsapp.send_template_message(
                owner.phone,
                settings.whatsapp_proactive_template_name,
                settings.whatsapp_proactive_template_lang,
                text,
            )
        else:
            if outside_window:
                # Business-initiated WhatsApp outside the 24h window needs an approved
                # template; none is configured, so this free-form send will likely be
                # rejected by the provider. Attempted anyway (sandbox/test numbers are
                # lenient about it) so the failure path below still handles it cleanly.
                log.warning(
                    "proactive %s send is outside the 24h window (%s) and no template "
                    "is configured - attempting free-form anyway, likely to be rejected",
                    channel, gap,
                )
            wamid = send_on_channel(owner.phone, text, channel)
    except Exception:
        log.exception("proactive delivery on %s failed - will retry next sweep", channel)
        return False, None
    db.add(Message(user_id=owner.id, role="assistant", text=text, channel=channel))
    return True, wamid


@dataclass
class SweepResult:
    now: datetime
    candidates: list[Candidate] = field(default_factory=list)
    nudges: list[str] = field(default_factory=list)
    actions: list[str] = field(default_factory=list)
    digest_items: list[str] = field(default_factory=list)
    skipped: str | None = None


def _load_goals(db: Session, user_id: int) -> list[TLGoal]:
    from app.models import Goal

    rows = db.scalars(
        select(Goal).where(Goal.user_id == user_id, Goal.status == "active")
    ).all()
    return [
        TLGoal(
            id=g.id, title=g.title, description=g.description,
            created_at=g.created_at, last_checked_at=g.last_checked_at,
        )
        for g in rows
    ]


def _load_timeline(db: Session, user_id: int) -> Timeline:
    owner_email = (settings.owner_email or "you@example.com").lower()
    emails = [tlq.to_tl_email(it, owner_email) for it in tlq.emails(db, user_id)]
    events = [tlq.to_tl_event(it) for it in tlq.events(db, user_id)]
    goals = _load_goals(db, user_id)
    return Timeline(owner_email=owner_email, emails=emails, events=events, goals=goals)


def _touch_goal_check_ins(db: Session, user_id: int, goals: list[TLGoal], now: datetime) -> None:
    """Persist "we checked this goal in this sweep" for every goal the life_journey detector
    considered due (see detectors.is_goal_due_for_checkin) - detectors themselves never write
    to the DB, so this is the engine's side of that contract. Runs regardless of whether a
    candidate was actually emitted, so a goal that was just checked doesn't get re-evaluated
    again until the next cadence window."""
    from app.models import Goal
    from app.proactivity.detectors import is_goal_due_for_checkin

    due_ids = [g.id for g in goals if is_goal_due_for_checkin(g, now)]
    if not due_ids:
        return
    rows = db.scalars(select(Goal).where(Goal.id.in_(due_ids), Goal.user_id == user_id)).all()
    for row in rows:
        row.last_checked_at = now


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
    tl = _load_timeline(db, user_id)
    if not tl.emails and not tl.events and not tl.goals:
        return SweepResult(now=now, skipped="timeline is empty - nothing to sweep")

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

    # Durable ledger, independent of the nudge/digest/suppress policy below - reflects the
    # detectors' current view of reality regardless of whether anything gets sent this sweep.
    # Local import: app.memory.store imports app.proactivity.types, which would otherwise
    # cycle back through this module via app.proactivity's package __init__.
    from app.memory.store import reconcile_open_loops, upsert_entities

    reconcile_open_loops(db, user_id, candidates, now)
    upsert_entities(db, user_id, tl, now)
    _touch_goal_check_ins(db, user_id, tl.goals, now)

    recent = _recent_keys(db, user_id, now, settings.proactivity_dedup_days)
    fresh = [c for c in candidates if c.subject_key not in recent]
    sent24 = _sent_last_24h(db, user_id, now)

    decisions = decide(fresh, now=now, sent_last_24h=sent24, cfg=PolicyConfig.from_settings())

    result = SweepResult(now=now, candidates=candidates)
    owner = db.get(User, user_id)

    for d in decisions:
        if d.disposition == "suppress":
            continue

        # For queued_action on a real run, do the work now - everything downstream (the
        # preview list, the Nudge row, the delivered text) describes what was actually
        # done ("Drafted a reply to..."), not the original ask-style candidate.message. A
        # dry run must never trigger the real side effect (a Gmail draft), so it previews
        # the original message instead - it's a preview, not a commitment either way.
        message = (
            _take_action(db, user_id, d.candidate)
            if d.disposition == "queued_action" and send
            else d.candidate.message
        )

        if d.disposition == "nudge":
            result.nudges.append(message)
        elif d.disposition == "queued_action":
            result.actions.append(message)
        else:
            result.digest_items.append(message)

        if not send:
            # A dry run previews what WOULD happen; it must not write a Nudge row, since
            # that would count toward the 24h send-rate cap even though nothing was
            # actually delivered.
            continue

        nudge = Nudge(
            user_id=user_id,
            kind=d.candidate.kind,
            disposition=d.disposition,
            subject_key=d.candidate.subject_key,
            message=message,
            evidence=d.candidate.evidence,
            value=d.candidate.value,
            status="pending",
            created_at=now,  # honor an injected clock so dedup lines up
        )
        db.add(nudge)
        db.flush()

        if d.disposition in ("nudge", "queued_action"):
            delivered = True
            if owner and owner.phone:
                delivered, _ = _deliver(db, owner, message, now)
            if delivered:
                nudge.status = "sent"
                nudge.sent_at = now

    db.commit()
    log.info(
        "sweep for user %s: %d candidates, %d nudged, %d actioned, %d held",
        user_id,
        len(candidates),
        len(result.nudges),
        len(result.actions),
        len(result.digest_items),
    )
    return result


def check_due_reminders(
    db: Session, user_id: int, *, now: datetime | None = None, send: bool = True
) -> list[str]:
    """Deliver any reminder whose due_at has passed. Returns the messages sent."""
    now = now or _utcnow()
    due = list(
        db.scalars(
            select(Reminder).where(
                Reminder.user_id == user_id,
                Reminder.status == "pending",
                Reminder.due_at <= now,
            )
        ).all()
    )
    if not due:
        return []

    owner = db.get(User, user_id)
    sent: list[str] = []
    for r in due:
        sent.append(r.message)
        if not send:
            # A dry run previews what WOULD fire; it must not mark the reminder sent, or
            # the real reminder would be silently lost the next time this actually runs.
            continue
        delivered = True
        wamid = None
        if owner and owner.phone:
            delivered, wamid = _deliver(db, owner, r.message, now)
        if delivered:
            r.status = "sent"
            r.sent_at = now
            r.wamid = wamid
        # else: leave it pending - it'll retry (and hopefully succeed) next sweep
    db.commit()
    return sent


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
    delivered = True
    if send and owner and owner.phone:
        delivered, _ = _deliver(db, owner, text, now)
    if send and delivered:
        for n in pending:
            n.status = "sent"
            n.sent_at = now
    db.commit()
    return text
