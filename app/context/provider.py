"""One context provider over the canonical timeline.

Reads emails/events from TimelineItem regardless of whether they were seeded or
ingested from Google. Writes (drafts) go to Gmail when a Google account is connected
and CONTEXT_SOURCE=google, otherwise they're recorded locally.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import settings
from app.context.base import CalEvent, EmailHit, LocationView, OrderHit
from app.context.ranking import rank_emails
from app.ingest import timeline as tl
from app.integrations.google_oauth import GoogleNotConnected, primary_credentials
from app.models import Draft, LocationPing


def _fmt(dt: datetime) -> str:
    return tl.aware(dt).strftime("%a %d %b %Y %H:%M UTC")


class TimelineProvider:
    def __init__(self, db: Session, user_id: int) -> None:
        self.db = db
        self.user_id = user_id

    # ---- reads ----------------------------------------------------------

    def search_email(self, query: str, max_results: int) -> list[EmailHit]:
        items = rank_emails(tl.emails(self.db, self.user_id), query, max_results)
        hits = []
        for it in items:
            who = f"{it.from_addr} -> {it.to_addr}" if it.is_from_owner else (it.from_addr or "?")
            hits.append(
                EmailHit(
                    sender=who,
                    date=_fmt(it.occurred_at),
                    subject=it.title or "(no subject)",
                    snippet=(it.body or "").strip()[:200],
                )
            )
        return hits

    def upcoming_events(self, days_ahead: int) -> list[CalEvent]:
        now = datetime.now(timezone.utc)
        end = now + timedelta(days=max(1, min(days_ahead, 60)))
        out = []
        for it in tl.events(self.db, self.user_id):
            ev = tl.to_tl_event(it)
            if ev.end_at >= now and ev.start_at <= end:
                out.append(
                    CalEvent(
                        start=_fmt(ev.start_at),
                        end=_fmt(ev.end_at),
                        title=ev.title,
                        location=ev.location,
                    )
                )
        return out

    def recent_orders(self, max_results: int) -> list[OrderHit]:
        items = tl.receipts(self.db, self.user_id, limit=max(1, min(max_results, 20)))
        return [
            OrderHit(
                vendor=(it.data or {}).get("vendor", "unknown"),
                date=_fmt(it.occurred_at),
                subject=it.title or "(no subject)",
                snippet=(it.body or "").strip()[:200],
            )
            for it in items
        ]

    def latest_location(self) -> LocationView | None:
        ping = self.db.scalar(
            select(LocationPing)
            .where(LocationPing.user_id == self.user_id)
            .order_by(LocationPing.occurred_at.desc())
        )
        if ping is None:
            return None
        return LocationView(
            lat=ping.lat,
            lon=ping.lon,
            place=ping.place,
            area=ping.area,
            updated_at=tl.aware(ping.occurred_at),
            source=ping.source,
        )

    # ---- writes --------------------------------------------------------

    def create_draft(self, to: str, subject: str, body: str) -> str:
        external_id = None
        if settings.context_source == "google":
            try:
                from app.integrations import gmail

                external_id = gmail.create_draft(
                    primary_credentials(self.db, self.user_id), to, subject, body
                )
            except GoogleNotConnected:
                external_id = None
        self.db.add(
            Draft(
                user_id=self.user_id,
                to_addr=to,
                subject=subject,
                body=body,
                external_id=external_id,
            )
        )
        self.db.commit()
        where = "in the user's Gmail drafts" if external_id else "as a local draft"
        return f"Drafted an email to {to} ('{subject}'). It's saved {where}, not sent."

    def add_event(
        self, title: str, start_iso: str, end_iso: str, location: str | None = None
    ) -> str:
        try:
            start = datetime.fromisoformat(start_iso)
        except ValueError:
            return "Could not add the event - the start time wasn't understood."
        tl.upsert_item(
            self.db,
            self.user_id,
            source="local",
            external_id=f"evt-{int(start.timestamp())}-{abs(hash(title)) % 10000}",
            kind="event",
            title=title,
            body="",
            location=location,
            occurred_at=start,
            is_from_owner=True,
            data={"end": end_iso},
        )
        self.db.commit()
        return f"Added '{title}' to the user's calendar."
