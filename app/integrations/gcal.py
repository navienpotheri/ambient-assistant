from __future__ import annotations

from datetime import datetime, timedelta, timezone

from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build

from app.context.base import CalEvent


def upcoming(creds: Credentials, days_ahead: int = 7) -> list[CalEvent]:
    days_ahead = max(1, min(days_ahead, 60))
    svc = build("calendar", "v3", credentials=creds, cache_discovery=False)
    now = datetime.now(timezone.utc)
    end = now + timedelta(days=days_ahead)
    resp = (
        svc.events()
        .list(
            calendarId="primary",
            timeMin=now.isoformat(),
            timeMax=end.isoformat(),
            singleEvents=True,
            orderBy="startTime",
            maxResults=25,
        )
        .execute()
    )
    events: list[CalEvent] = []
    for i, e in enumerate(resp.get("items", [])):
        events.append(
            CalEvent(
                id=i,
                start=e["start"].get("dateTime", e["start"].get("date", "?")),
                end=e["end"].get("dateTime", e["end"].get("date", "?")),
                title=e.get("summary", "(no title)"),
                location=e.get("location"),
            )
        )
    return events
