from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.context.base import CalEvent, EmailHit
from app.models import Draft, SyntheticEmail, SyntheticEvent

_FROM_RE = re.compile(r"from:(\S+)", re.I)
_NEWER_RE = re.compile(r"newer_than:(\d+)d", re.I)
_STOPWORDS = {"the", "a", "an", "to", "from", "on", "about", "did", "what", "was", "is", "for"}


def _fmt(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%a %d %b %Y %H:%M UTC")


class SyntheticContextProvider:
    def __init__(self, db: Session, user_id: int) -> None:
        self.db = db
        self.user_id = user_id

    def search_email(self, query: str, max_results: int) -> list[EmailHit]:
        rows = list(
            self.db.scalars(
                select(SyntheticEmail).where(SyntheticEmail.user_id == self.user_id)
            ).all()
        )

        from_m = _FROM_RE.search(query)
        newer_m = _NEWER_RE.search(query)
        cleaned = _FROM_RE.sub("", _NEWER_RE.sub("", query)).lower()
        terms = [t for t in re.findall(r"[a-z0-9]+", cleaned) if t not in _STOPWORDS and len(t) > 2]

        cutoff = None
        if newer_m:
            cutoff = datetime.now(timezone.utc) - timedelta(days=int(newer_m.group(1)))

        scored: list[tuple[int, SyntheticEmail]] = []
        for e in rows:
            if from_m and from_m.group(1).lower() not in e.sender.lower():
                continue
            if cutoff and e.sent_at.replace(tzinfo=timezone.utc) < cutoff:
                continue
            hay = f"{e.sender} {e.recipient} {e.subject} {e.body}".lower()
            score = sum(hay.count(t) for t in terms)
            if terms and score == 0 and not from_m:
                continue
            scored.append((score, e))

        scored.sort(key=lambda pair: (pair[0], pair[1].sent_at), reverse=True)
        hits = []
        for _score, e in scored[: max(1, min(max_results, 15))]:
            who = f"{e.sender} -> {e.recipient}" if e.is_from_owner else e.sender
            hits.append(
                EmailHit(
                    sender=who,
                    date=_fmt(e.sent_at),
                    subject=e.subject,
                    snippet=e.body.strip()[:200],
                )
            )
        return hits

    def upcoming_events(self, days_ahead: int) -> list[CalEvent]:
        now = datetime.now(timezone.utc)
        end = now + timedelta(days=max(1, min(days_ahead, 60)))
        rows = list(
            self.db.scalars(
                select(SyntheticEvent)
                .where(
                    SyntheticEvent.user_id == self.user_id,
                    SyntheticEvent.end_at >= now,
                    SyntheticEvent.start_at <= end,
                )
                .order_by(SyntheticEvent.start_at)
            ).all()
        )
        return [
            CalEvent(
                start=_fmt(ev.start_at),
                end=_fmt(ev.end_at),
                title=ev.title,
                location=ev.location,
            )
            for ev in rows
        ]

    def create_draft(self, to: str, subject: str, body: str) -> str:
        self.db.add(
            Draft(user_id=self.user_id, to_addr=to, subject=subject, body=body)
        )
        self.db.commit()
        return f"Drafted an email to {to} ('{subject}'). It's saved as a draft, not sent."

    def add_event(
        self, title: str, start_iso: str, end_iso: str, location: str | None = None
    ) -> str:
        try:
            start = datetime.fromisoformat(start_iso)
            end = datetime.fromisoformat(end_iso)
        except ValueError:
            return "Could not add the event - the times weren't understood."
        self.db.add(
            SyntheticEvent(
                user_id=self.user_id,
                title=title,
                location=location,
                start_at=start,
                end_at=end,
            )
        )
        self.db.commit()
        return f"Added '{title}' to the user's calendar."
