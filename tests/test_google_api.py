from __future__ import annotations

from app.ingest.google_api import CalendarApiReader


class _FakeExec:
    def __init__(self, result):
        self._result = result

    def execute(self):
        return self._result


class _FakeEvents:
    def __init__(self):
        self.insert_calls: list[dict] = []
        self.patch_calls: list[dict] = []

    def insert(self, calendarId, body, sendUpdates="none"):
        self.insert_calls.append({"calendarId": calendarId, "body": body, "sendUpdates": sendUpdates})
        return _FakeExec({"id": "new-event"})

    def patch(self, calendarId, eventId, body, sendUpdates="none"):
        self.patch_calls.append(
            {"calendarId": calendarId, "eventId": eventId, "body": body, "sendUpdates": sendUpdates}
        )
        return _FakeExec({"id": eventId})


class _FakeService:
    def __init__(self):
        self._events = _FakeEvents()

    def events(self):
        return self._events


def _reader(svc: _FakeService) -> CalendarApiReader:
    reader = CalendarApiReader.__new__(CalendarApiReader)
    reader._svc = svc
    return reader


def test_create_event_sends_timezone_alongside_naive_datetime(monkeypatch):
    from app.ingest import google_api

    monkeypatch.setattr(google_api.settings, "user_timezone", "Asia/Kolkata")
    svc = _FakeService()
    reader = _reader(svc)

    reader.create_event("Test Sync", "2026-09-15T15:00:00", "2026-09-15T15:30:00")

    body = svc._events.insert_calls[0]["body"]
    assert body["start"] == {"dateTime": "2026-09-15T15:00:00", "timeZone": "Asia/Kolkata"}
    assert body["end"] == {"dateTime": "2026-09-15T15:30:00", "timeZone": "Asia/Kolkata"}


def test_update_event_sends_timezone_when_times_change(monkeypatch):
    from app.ingest import google_api

    monkeypatch.setattr(google_api.settings, "user_timezone", "Asia/Kolkata")
    svc = _FakeService()
    reader = _reader(svc)

    reader.update_event("evt-1", start_iso="2026-09-16T09:00:00", end_iso="2026-09-16T09:30:00")

    body = svc._events.patch_calls[0]["body"]
    assert body["start"] == {"dateTime": "2026-09-16T09:00:00", "timeZone": "Asia/Kolkata"}
    assert body["end"] == {"dateTime": "2026-09-16T09:30:00", "timeZone": "Asia/Kolkata"}


def test_create_event_invites_attendees_and_sends_updates(monkeypatch):
    from app.ingest import google_api

    monkeypatch.setattr(google_api.settings, "user_timezone", "Asia/Kolkata")
    svc = _FakeService()
    reader = _reader(svc)

    reader.create_event(
        "Sync", "2026-09-15T15:00:00", "2026-09-15T15:30:00",
        attendees=["mithra@example.com"],
    )

    call = svc._events.insert_calls[0]
    assert call["body"]["attendees"] == [{"email": "mithra@example.com"}]
    assert call["sendUpdates"] == "all"


def test_create_event_without_attendees_does_not_notify_anyone(monkeypatch):
    from app.ingest import google_api

    svc = _FakeService()
    reader = _reader(svc)

    reader.create_event("Sync", "2026-09-15T15:00:00", "2026-09-15T15:30:00")

    call = svc._events.insert_calls[0]
    assert "attendees" not in call["body"]
    assert call["sendUpdates"] == "none"


def test_norm_extracts_attendee_emails_and_the_html_link():
    from app.ingest.google_api import CalendarApiReader

    raw = {
        "id": "evt-1",
        "summary": "Sync",
        "start": {"dateTime": "2026-09-15T15:00:00"},
        "end": {"dateTime": "2026-09-15T15:30:00"},
        "htmlLink": "https://www.google.com/calendar/event?eid=abc",
        "attendees": [{"email": "mithra@example.com"}, {"displayName": "no email"}],
    }

    normed = CalendarApiReader._norm(raw)

    assert normed["attendees"] == ["mithra@example.com"]
    assert normed["link"] == "https://www.google.com/calendar/event?eid=abc"
