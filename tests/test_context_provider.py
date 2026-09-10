from __future__ import annotations

import pytest

from app.context.scenarios import demo_scenario
from app.context.synthetic_provider import SyntheticContextProvider
from app.models import Draft, SyntheticEmail, SyntheticEvent


@pytest.fixture()
def seeded(db, user):
    data = demo_scenario()
    for email in data["emails"]:
        db.add(SyntheticEmail(user_id=user.id, **email))
    for event in data["events"]:
        db.add(SyntheticEvent(user_id=user.id, **event))
    db.commit()
    return SyntheticContextProvider(db, user.id)


def test_search_finds_the_sow_thread(seeded):
    hits = seeded.search_email("what did Priya say about the SOW", max_results=5)
    assert hits
    assert "Priya" in hits[0].sender
    assert "SOW" in hits[0].subject


def test_search_from_operator(seeded):
    hits = seeded.search_email("from:sam deck", max_results=5)
    assert hits and all("sam" in h.sender.lower() for h in hits)


def test_upcoming_events_are_in_window_and_ordered(seeded):
    events = seeded.upcoming_events(10)
    assert len(events) >= 3
    # scenario seeds Standup first (day +1); it should come back first
    assert events[0].title == "Standup"


def test_upcoming_events_respects_window(seeded):
    assert seeded.upcoming_events(2) != seeded.upcoming_events(10)


def test_create_draft_persists(db, seeded, user):
    msg = seeded.create_draft("sam@northwind.co", "Deck", "Attached.")
    assert "sam@northwind.co" in msg
    assert db.query(Draft).filter(Draft.user_id == user.id).count() == 1


def test_add_event_persists(db, seeded, user):
    before = db.query(SyntheticEvent).filter(SyntheticEvent.user_id == user.id).count()
    seeded.add_event(
        "Dinner", "2026-09-17T19:00:00+00:00", "2026-09-17T21:00:00+00:00", location="SoMa"
    )
    after = db.query(SyntheticEvent).filter(SyntheticEvent.user_id == user.id).count()
    assert after == before + 1
