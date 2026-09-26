"""Signal detectors. Each takes a Timeline + `now` and returns Candidates.

Heuristic on purpose: cheap, deterministic, and testable. A detector backed by a small
model would slot in here with the same signature.
"""

from __future__ import annotations

import re
from datetime import datetime, timedelta

from app.proactivity.types import (
    Candidate,
    Timeline,
    TLGoal,
    day_label,
    find_deadline,
    first_name,
    norm_subject,
)

# How long a goal goes untouched before we check in on it - a real cadence decision, not a
# knob to tune casually: too short and this becomes nagging, which is the actual failure mode
# for this detector (unlike the others, there's no inbound event forcing the pace).
_GOAL_CHECK_IN_DAYS = 7

_COMMIT_RE = re.compile(
    r"\b(i['’]?ll|i will|i'?m going to|i can get|promise|will send|will get you|will have)\b",
    re.I,
)
_ASK_RE = re.compile(
    r"\b(please send|please get|please return|need|due|submit|sign|return|reminder)\b", re.I
)
_WANT_REPLY_RE = re.compile(
    r"\?|\b(any update|update on|let me know|lmk|circle back|waiting on|haven't heard|"
    r"can you|could you|need)\b",
    re.I,
)
_URGENT_RE = re.compile(r"\b(urgent|asap|today|tomorrow|end of day|eod)\b", re.I)


def _owner_replied_after(tl: Timeline, other_email: str, after: datetime) -> bool:
    return any(
        e.is_from_owner and e.recipient_email == other_email and e.sent_at > after
        for e in tl.emails
    )


def _counterparty_chased(tl: Timeline, other_email: str, after: datetime):
    later = [
        e
        for e in tl.emails
        if not e.is_from_owner and e.sender_email == other_email and e.sent_at > after
    ]
    return later[0] if later else None


def promise_made(tl: Timeline, now: datetime) -> list[Candidate]:
    out: list[Candidate] = []
    for e in tl.sorted_emails():
        if not e.is_from_owner or not _COMMIT_RE.search(e.body):
            continue
        dl = find_deadline(e.body, e.sent_at)
        if dl is None:
            continue
        if _owner_replied_after(tl, e.recipient_email, e.sent_at):
            continue  # a later message to them - assume handled or superseded

        chase = _counterparty_chased(tl, e.recipient_email, e.sent_at)
        overdue = now >= dl
        soon = timedelta(0) <= (dl - now) <= timedelta(days=2)
        value = 0.9 if overdue else 0.78 if soon else 0.55
        if chase:
            value = min(1.0, value + 0.08)

        name = e.recipient_name or e.recipient_email or "them"
        topic = norm_subject(e.subject) or "what you promised"
        msg = f"You owe {name} the {topic} by {day_label(dl, now)}"
        msg += " - now overdue." if overdue else "."
        if chase:
            msg += f" {first_name(name) or 'They'} just asked for an update."
        msg += " Want me to draft it?"

        out.append(
            Candidate(
                kind="promise_made",
                subject_key=f"{e.recipient_email}|{norm_subject(e.subject)}",
                message=msg,
                value=value,
                evidence=e.body.strip()[:280],
                deadline=dl,
                actionable=True,
                # e.subject (not `topic`) - the original casing/prefix, for a clean "Re:" line
                action={"to": e.recipient_email, "recipient_name": name, "subject": e.subject},
            )
        )
    return out


def deadline_from_email(tl: Timeline, now: datetime) -> list[Candidate]:
    out: list[Candidate] = []
    for e in tl.sorted_emails():
        if e.is_from_owner or not _ASK_RE.search(e.body):
            continue
        dl = find_deadline(e.body, e.sent_at)
        if dl is None:
            continue
        if _owner_replied_after(tl, e.sender_email, e.sent_at):
            continue

        overdue = now >= dl
        soon = timedelta(0) <= (dl - now) <= timedelta(days=2)
        value = 0.85 if overdue else 0.75 if soon else 0.5

        name = e.sender_name or e.sender_email or "Someone"
        topic = norm_subject(e.subject) or "something from you"
        msg = f"{name} needs the {topic} by {day_label(dl, now)}"
        msg += " - overdue." if overdue else "."
        msg += " Want me to help get it out?"

        out.append(
            Candidate(
                kind="deadline_from_email",
                subject_key=f"{e.sender_email}|{norm_subject(e.subject)}",
                message=msg,
                value=value,
                evidence=e.body.strip()[:280],
                deadline=dl,
                actionable=True,
                action={"to": e.sender_email, "recipient_name": name, "subject": e.subject},
            )
        )
    return out


def awaiting_reply(tl: Timeline, now: datetime) -> list[Candidate]:
    out: list[Candidate] = []
    for e in tl.sorted_emails():
        if e.is_from_owner or not _WANT_REPLY_RE.search(e.body):
            continue
        if _owner_replied_after(tl, e.sender_email, e.sent_at):
            continue
        age_days = (now - e.sent_at).days
        if age_days < 1:
            continue

        value = min(0.65, 0.32 + 0.08 * age_days)
        if _URGENT_RE.search(e.body):
            value = min(0.8, value + 0.12)

        name = e.sender_name or e.sender_email or "Someone"
        first_line = " ".join(e.body.strip().split())[:90]
        msg = f'{name} is waiting on a reply: "{first_line}" - sent {age_days}d ago.'

        out.append(
            Candidate(
                kind="awaiting_reply",
                subject_key=f"{e.sender_email}|{norm_subject(e.subject)}",
                message=msg,
                value=value,
                evidence=first_line,
            )
        )
    return out


def meeting_prep(tl: Timeline, now: datetime, window_hours: int = 3) -> list[Candidate]:
    out: list[Candidate] = []
    window_end = now + timedelta(hours=window_hours)
    known = {e.sender_name: e.sender_email for e in tl.emails if not e.is_from_owner}

    for ev in tl.events:
        if not (now < ev.start_at <= window_end):
            continue
        who_name = next((n for n in known if n and n.split()[0].lower() in ev.title.lower()), None)
        last_note = ""
        if who_name:
            notes = sorted(
                (e for e in tl.emails if e.sender_name == who_name),
                key=lambda e: e.sent_at,
            )
            if notes:
                last_note = " ".join(notes[-1].body.strip().split())[:110]

        mins = max(1, int((ev.start_at - now).total_seconds() // 60))
        msg = f'"{ev.title}" starts in {mins} min.'
        if last_note:
            msg += f' Last from {first_name(who_name)}: "{last_note}"'

        out.append(
            Candidate(
                kind="meeting_prep",
                subject_key=f"meeting|{ev.title}|{ev.start_at.date()}",
                message=msg,
                value=0.7,
                evidence=last_note,
                deadline=ev.start_at,
            )
        )
    return out


def is_goal_due_for_checkin(goal: TLGoal, now: datetime) -> bool:
    """Shared by life_journey (deciding whether to emit a candidate) and the engine's
    _touch_goal_check_ins (deciding whether to persist last_checked_at) - one place owns the
    cadence rule so the two can never drift out of sync."""
    from app.ingest.timeline import aware

    last = goal.last_checked_at or goal.created_at
    return (aware(now) - aware(last)) >= timedelta(days=_GOAL_CHECK_IN_DAYS)


def life_journey(tl: Timeline, now: datetime) -> list[Candidate]:
    """A quiet, periodic check-in on a goal the user explicitly told the assistant about (see
    app.models.Goal) - not a reaction to any single email or event, unlike every other
    detector here. Deliberately low value: this always lands in the digest, never a real-time
    nudge, and always reads as a question, never a claim about the user's progress - v1 has no
    way to tell whether a goal actually moved forward, only how long it's been since it was
    last raised. Detecting real, relevant activity for a goal (an email or event that actually
    relates to it) is a natural v2, not attempted here."""
    out: list[Candidate] = []
    for g in tl.goals:
        if not is_goal_due_for_checkin(g, now):
            continue
        out.append(
            Candidate(
                kind="life_journey",
                subject_key=f"goal|{g.id}",
                message=f'Just checking in - is "{g.title}" still something you\'re working on?',
                value=0.45,
                evidence=g.description or "",
            )
        )
    return out


ALL_DETECTORS = [promise_made, deadline_from_email, awaiting_reply, meeting_prep, life_journey]
