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
from app.models import Draft, LocationPing, TimelineItem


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
                data = it.data or {}
                out.append(
                    CalEvent(
                        id=it.id,
                        start=_fmt(ev.start_at),
                        end=_fmt(ev.end_at),
                        title=ev.title,
                        location=ev.location,
                        link=data.get("link"),
                        attendees=data.get("attendees") or [],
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
        self,
        title: str,
        start_iso: str,
        end_iso: str,
        location: str | None = None,
        attendees: list[str] | None = None,
    ) -> str:
        try:
            start = datetime.fromisoformat(start_iso)
        except ValueError:
            return "Could not add the event - the start time wasn't understood."

        external_id, source, link = None, "local", None
        if settings.context_source == "google":
            try:
                from app.ingest.google_api import CalendarApiReader

                reader = CalendarApiReader(primary_credentials(self.db, self.user_id))
                result = reader.create_event(
                    title, start_iso, end_iso, location=location, attendees=attendees
                )
                external_id, source = result["id"], "gcal"
                link = result.get("htmlLink")
            except GoogleNotConnected:
                pass

        tl.upsert_item(
            self.db,
            self.user_id,
            source=source,
            external_id=external_id or f"evt-{int(start.timestamp())}-{abs(hash(title)) % 10000}",
            kind="event",
            title=title,
            body="",
            location=location,
            occurred_at=start,
            is_from_owner=True,
            data={"end": end_iso, "attendees": attendees or [], "link": link},
        )
        self.db.commit()
        where = "your Google Calendar" if source == "gcal" else "the assistant's local calendar"
        reply = f"Added '{title}' to {where}."
        if attendees:
            reply += f" Invited: {', '.join(attendees)}." if link else (
                f" (couldn't invite {', '.join(attendees)} - not synced to Google Calendar)"
            )
        if link:
            reply += f"\n{link}"
        return reply

    def _owned_event(self, event_id: int) -> TimelineItem | None:
        item = self.db.get(TimelineItem, event_id)
        if item is None or item.user_id != self.user_id or item.kind != "event":
            return None
        return item

    def update_calendar_event(
        self,
        event_id: int,
        *,
        title: str | None = None,
        start_iso: str | None = None,
        end_iso: str | None = None,
        location: str | None = None,
        attendees: list[str] | None = None,
    ) -> str:
        item = self._owned_event(event_id)
        if item is None:
            return "Could not find that event - use get_calendar to look up its id."

        invited = False
        if item.source == "gcal" and settings.context_source == "google":
            try:
                from app.ingest.google_api import CalendarApiReader

                reader = CalendarApiReader(primary_credentials(self.db, self.user_id))
                reader.update_event(
                    item.external_id,
                    title=title,
                    start_iso=start_iso,
                    end_iso=end_iso,
                    location=location,
                    attendees=attendees,
                )
                invited = bool(attendees)
            except GoogleNotConnected:
                pass

        if title:
            item.title = title
        if start_iso:
            item.occurred_at = datetime.fromisoformat(start_iso)
        if end_iso:
            item.data = {**(item.data or {}), "end": end_iso}
        if attendees:
            item.data = {**(item.data or {}), "attendees": attendees}
        if location:
            item.location = location
        self.db.commit()
        reply = f"Updated '{item.title}'."
        if attendees:
            reply += f" Invited: {', '.join(attendees)}." if invited else (
                f" (couldn't invite {', '.join(attendees)} - not synced to Google Calendar)"
            )
        return reply

    def list_tasks(self, max_results: int = 20) -> str:
        if settings.context_source != "google":
            return "Tasks need a connected Google account."
        try:
            from app.integrations import gtasks

            tasks = gtasks.list_tasks(primary_credentials(self.db, self.user_id), max_results)
        except GoogleNotConnected as exc:
            return f"Tasks aren't available: {exc}"
        if not tasks:
            return "No open tasks."
        return "\n".join(
            f"- [{t['id']}] {t['title']}" + (f" (due {t['due']})" if t.get("due") else "")
            for t in tasks
        )

    def create_task(self, title: str, notes: str | None = None, due: str | None = None) -> str:
        if settings.context_source != "google":
            return "Tasks need a connected Google account."
        try:
            from app.integrations import gtasks

            gtasks.create_task(primary_credentials(self.db, self.user_id), title, notes, due)
        except GoogleNotConnected as exc:
            return f"Could not create the task: {exc}"
        return f"Created task '{title}'."

    def create_spreadsheet(self, title: str, rows: list[list[str]]) -> str:
        if settings.context_source != "google":
            return "Sheets need a connected Google account."
        try:
            from app.integrations import gsheets

            url = gsheets.create_spreadsheet(primary_credentials(self.db, self.user_id), title, rows)
        except GoogleNotConnected as exc:
            return f"Could not create the spreadsheet: {exc}"
        return f"Created spreadsheet '{title}': {url}"

    def create_doc(self, title: str, content: str) -> str:
        if settings.context_source != "google":
            return "Docs need a connected Google account."
        try:
            from app.integrations import gdocs

            url = gdocs.create_doc(primary_credentials(self.db, self.user_id), title, content)
        except GoogleNotConnected as exc:
            return f"Could not create the doc: {exc}"
        return f"Created doc '{title}': {url}"

    def create_presentation(self, title: str, slides: list[str]) -> str:
        if settings.context_source != "google":
            return "Slides need a connected Google account."
        try:
            from app.integrations import gslides

            url = gslides.create_presentation(
                primary_credentials(self.db, self.user_id), title, slides
            )
        except GoogleNotConnected as exc:
            return f"Could not create the presentation: {exc}"
        return f"Created presentation '{title}': {url}"

    def cancel_calendar_event(self, event_id: int) -> str:
        item = self._owned_event(event_id)
        if item is None:
            return "Could not find that event - use get_calendar to look up its id."

        title = item.title
        if item.source == "gcal" and settings.context_source == "google":
            try:
                from app.ingest.google_api import CalendarApiReader

                reader = CalendarApiReader(primary_credentials(self.db, self.user_id))
                reader.delete_event(item.external_id)
            except GoogleNotConnected:
                pass

        self.db.delete(item)
        self.db.commit()
        return f"Cancelled '{title}'."
