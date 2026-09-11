from __future__ import annotations

from datetime import datetime, timedelta, timezone

from app.memory.store import list_open_loops, reconcile_open_loops, upsert_entities
from app.models import Entity, OpenLoop, TimelineItem
from app.proactivity import run_sweep
from app.proactivity.types import Candidate, TLEmail, Timeline

NOW = datetime(2026, 9, 21, 9, 0, tzinfo=timezone.utc)
OWNER = "you@example.com"


def _candidate(key, msg="owe them a thing", kind="promise_made", value=0.9):
    return Candidate(kind=kind, subject_key=key, message=msg, value=value)


# ---- reconcile_open_loops -------------------------------------------------

def test_reconcile_creates_open_loop(db, user):
    reconcile_open_loops(db, user.id, [_candidate("sam@nw.co|deck")], NOW)
    db.commit()
    rows = db.query(OpenLoop).all()
    assert len(rows) == 1
    assert rows[0].status == "open"
    assert rows[0].counterparty == "sam@nw.co"
    assert rows[0].topic == "deck"


def test_reconcile_resolves_when_no_longer_detected(db, user):
    reconcile_open_loops(db, user.id, [_candidate("sam@nw.co|deck")], NOW)
    db.commit()
    reconcile_open_loops(db, user.id, [], NOW + timedelta(days=1))
    db.commit()
    row = db.query(OpenLoop).one()
    assert row.status == "resolved"
    assert row.resolved_at is not None


def test_reconcile_updates_existing_open_loop_in_place(db, user):
    reconcile_open_loops(db, user.id, [_candidate("sam@nw.co|deck", msg="v1")], NOW)
    db.commit()
    reconcile_open_loops(
        db, user.id, [_candidate("sam@nw.co|deck", msg="v2")], NOW + timedelta(hours=6)
    )
    db.commit()
    rows = db.query(OpenLoop).all()
    assert len(rows) == 1  # not duplicated
    assert rows[0].message == "v2"


def test_reconcile_ignores_non_loop_kinds(db, user):
    reconcile_open_loops(db, user.id, [_candidate("meeting|standup|2026-09-21", kind="meeting_prep")], NOW)
    db.commit()
    assert db.query(OpenLoop).count() == 0


def test_list_open_loops_filters_by_status(db, user):
    reconcile_open_loops(db, user.id, [_candidate("a|x"), _candidate("b|y")], NOW)
    db.commit()
    reconcile_open_loops(db, user.id, [_candidate("a|x")], NOW + timedelta(days=1))
    db.commit()

    assert len(list_open_loops(db, user.id, "open")) == 1
    assert len(list_open_loops(db, user.id, "resolved")) == 1
    assert len(list_open_loops(db, user.id, "all")) == 2


# ---- upsert_entities --------------------------------------------------------

def test_upsert_entities_creates_and_updates(db, user):
    tl = Timeline(
        owner_email=OWNER,
        emails=[
            TLEmail(OWNER, "Sam <sam@nw.co>", "Deck", "hi", NOW - timedelta(days=2), True),
            TLEmail("Sam <sam@nw.co>", OWNER, "Re: Deck", "thanks", NOW - timedelta(days=1), False),
        ],
    )
    upsert_entities(db, user.id, tl, NOW)
    db.commit()

    ent = db.query(Entity).filter(Entity.email == "sam@nw.co").one()
    assert ent.name == "Sam"
    assert ent.interaction_count == 2
    assert ent.last_topic == "re: deck" or ent.last_topic == "deck"


def test_upsert_entities_skips_owner_self_mail(db, user):
    tl = Timeline(
        owner_email=OWNER,
        emails=[TLEmail(OWNER, OWNER, "Note to self", "hi", NOW, True)],
    )
    upsert_entities(db, user.id, tl, NOW)
    db.commit()
    assert db.query(Entity).count() == 0


# ---- wired into the sweep --------------------------------------------------

def test_sweep_reconciles_open_loops_and_entities(db, user):
    db.add_all(
        [
            TimelineItem(
                user_id=user.id, source="seed", external_id="d1", kind="email",
                title="Board deck", body="I'll get you the deck by Friday, promise.",
                from_addr=OWNER, to_addr="Sam <sam@nw.co>", is_from_owner=True,
                occurred_at=NOW - timedelta(days=6), data={},
            ),
            TimelineItem(
                user_id=user.id, source="seed", external_id="d2", kind="email",
                title="Re: Board deck", body="Any update? Board packet goes out Monday.",
                from_addr="Sam <sam@nw.co>", to_addr=OWNER, is_from_owner=False,
                occurred_at=NOW - timedelta(days=1), data={},
            ),
        ]
    )
    db.commit()

    run_sweep(db, user.id, now=NOW)

    loops = db.query(OpenLoop).filter(OpenLoop.status == "open").all()
    assert len(loops) == 1
    assert "sam@nw.co" in loops[0].subject_key

    ent = db.query(Entity).filter(Entity.email == "sam@nw.co").one()
    assert ent.interaction_count == 2
