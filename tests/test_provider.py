from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from app.context.provider import TimelineProvider
from app.context.scenarios import demo_items
from app.models import Draft, LocationPing, TimelineItem

NOW = datetime.now(timezone.utc)


@pytest.fixture()
def provider(db, user):
    for it in demo_items():
        db.add(TimelineItem(user_id=user.id, **it))
    db.commit()
    return TimelineProvider(db, user.id)


def test_search_ranks_the_sow_thread_first(provider):
    hits = provider.search_email("what did Priya say about the SOW", 5)
    assert hits and "Priya" in hits[0].sender and "SOW" in hits[0].subject


def test_search_from_operator(provider):
    hits = provider.search_email("from:sam deck", 5)
    assert hits and all("sam" in h.sender.lower() for h in hits)


def test_upcoming_events_windowed(provider):
    assert provider.upcoming_events(2) != provider.upcoming_events(10)
    assert provider.upcoming_events(10)[0].title == "Standup"


def test_create_draft_records_local(db, provider, user):
    msg = provider.create_draft("sam@northwind.co", "Deck", "Attached.")
    assert "local draft" in msg
    assert db.query(Draft).filter(Draft.user_id == user.id).count() == 1


def test_add_event_lands_on_timeline(db, provider, user):
    before = db.query(TimelineItem).filter(TimelineItem.kind == "event").count()
    provider.add_event(
        "Dinner", NOW.isoformat(), (NOW + timedelta(hours=2)).isoformat(), location="SoMa"
    )
    after = db.query(TimelineItem).filter(TimelineItem.kind == "event").count()
    assert after == before + 1


def test_upcoming_events_expose_timeline_id(db, provider, user):
    ev = provider.upcoming_events(10)[0]
    item = db.query(TimelineItem).filter(TimelineItem.title == ev.title, TimelineItem.kind == "event").one()
    assert ev.id == item.id


def test_update_calendar_event_changes_title_and_time(db, provider, user):
    provider.add_event("Dinner", NOW.isoformat(), (NOW + timedelta(hours=2)).isoformat())
    item = db.query(TimelineItem).filter(TimelineItem.title == "Dinner").one()

    new_start = NOW + timedelta(days=1)
    msg = provider.update_calendar_event(item.id, title="Dinner (moved)", start_iso=new_start.isoformat())

    assert "Dinner (moved)" in msg
    db.refresh(item)
    assert item.title == "Dinner (moved)"
    assert item.occurred_at.replace(tzinfo=timezone.utc) == new_start.replace(microsecond=item.occurred_at.microsecond)


def test_update_calendar_event_missing_id_reports_not_found(provider):
    msg = provider.update_calendar_event(999999, title="x")
    assert "could not find" in msg.lower()


class _FakeConnectedReader:
    """Stands in for CalendarApiReader once a Google account is connected."""

    def __init__(self, _creds):
        pass

    def create_event(self, title, start_iso, end_iso, location=None, attendees=None):
        self.created_attendees = attendees
        return {"id": "evt-real-1", "htmlLink": "https://calendar.google.com/event?eid=abc"}

    def update_event(self, event_id, **kwargs):
        self.updated_attendees = kwargs.get("attendees")
        return {"id": event_id}


def test_add_event_invites_attendees_and_returns_the_calendar_link(monkeypatch, provider):
    monkeypatch.setattr("app.context.provider.primary_credentials", lambda db, uid: object())
    monkeypatch.setattr("app.ingest.google_api.CalendarApiReader", _FakeConnectedReader)

    msg = provider.add_event(
        "Sync with Mithra", NOW.isoformat(), (NOW + timedelta(hours=1)).isoformat(),
        attendees=["mithra@example.com"],
    )

    assert "Invited: mithra@example.com" in msg
    assert "https://calendar.google.com/event?eid=abc" in msg


def test_update_calendar_event_invites_attendees_on_a_connected_gcal_event(monkeypatch, db, provider):
    monkeypatch.setattr("app.context.provider.primary_credentials", lambda db, uid: object())
    monkeypatch.setattr("app.ingest.google_api.CalendarApiReader", _FakeConnectedReader)

    provider.add_event(
        "Sync", NOW.isoformat(), (NOW + timedelta(hours=1)).isoformat(),
    )
    item = db.query(TimelineItem).filter(TimelineItem.title == "Sync").one()

    msg = provider.update_calendar_event(item.id, attendees=["mithra@example.com"])

    assert "Invited: mithra@example.com" in msg


def test_cancel_calendar_event_removes_it(db, provider, user):
    provider.add_event("Dinner", NOW.isoformat(), (NOW + timedelta(hours=2)).isoformat())
    item = db.query(TimelineItem).filter(TimelineItem.title == "Dinner").one()

    msg = provider.cancel_calendar_event(item.id)

    assert "Cancelled 'Dinner'" in msg
    assert db.get(TimelineItem, item.id) is None


def test_cancel_calendar_event_missing_id_reports_not_found(provider):
    msg = provider.cancel_calendar_event(999999)
    assert "could not find" in msg.lower()


def test_list_tasks_without_google_connected(provider):
    msg = provider.list_tasks(20)
    assert "not available" in msg.lower() or "connected" in msg.lower()


def test_create_task_without_google_connected(provider):
    msg = provider.create_task("Buy milk")
    assert "could not create" in msg.lower() or "connected" in msg.lower()


def test_create_spreadsheet_without_google_connected(provider):
    msg = provider.create_spreadsheet("Budget", [["Item", "Cost"]])
    assert "could not create" in msg.lower() or "connected" in msg.lower()


def test_create_doc_without_google_connected(provider):
    msg = provider.create_doc("Notes", "Some content")
    assert "could not create" in msg.lower() or "connected" in msg.lower()


def test_create_presentation_without_google_connected(provider):
    msg = provider.create_presentation("Trip plan", ["Day 1\nArrive"])
    assert "could not create" in msg.lower() or "connected" in msg.lower()


def test_recent_orders(db, provider, user):
    assert provider.recent_orders(5) == []
    db.add(
        TimelineItem(
            user_id=user.id, source="gmail", external_id="r1", kind="receipt",
            title="Your order is confirmed", body="Arriving in 30 min",
            from_addr="Zomato <noreply@zomato.com>", is_from_owner=False,
            occurred_at=NOW, data={"vendor": "zomato"},
        )
    )
    db.commit()
    orders = provider.recent_orders(5)
    assert len(orders) == 1
    assert orders[0].vendor == "zomato"
    assert "confirmed" in orders[0].subject.lower()


def test_latest_location(db, provider, user):
    assert provider.latest_location() is None
    db.add(
        LocationPing(
            user_id=user.id, lat=37.78, lon=-122.40, source="test",
            place="Ferry Building", area="Embarcadero", occurred_at=NOW,
        )
    )
    db.commit()
    loc = provider.latest_location()
    assert loc and loc.place == "Ferry Building" and loc.area == "Embarcadero"
