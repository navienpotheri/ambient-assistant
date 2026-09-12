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
