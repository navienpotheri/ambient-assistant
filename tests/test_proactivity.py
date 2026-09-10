from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from app.models import Message, Nudge, SyntheticEmail
from app.proactivity import build_digest, run_sweep
from app.proactivity.detectors import awaiting_reply, deadline_from_email, promise_made
from app.proactivity.policy import PolicyConfig, decide
from app.proactivity.types import Candidate, TLEmail, Timeline

NOW = datetime(2026, 9, 21, 9, 0, tzinfo=timezone.utc)  # fixed reference instant


def _email(sender, recipient, subject, body, days_ago, from_owner=False):
    return TLEmail(
        sender=sender,
        recipient=recipient,
        subject=subject,
        body=body,
        sent_at=NOW - timedelta(days=days_ago),
        is_from_owner=from_owner,
    )


OWNER = "you@example.com"


# ---- detectors -----------------------------------------------------------

def test_promise_made_fires_and_flags_chase():
    tl = Timeline(
        owner_email=OWNER,
        emails=[
            _email(OWNER, "Sam <sam@nw.co>", "Deck for the board",
                   "I'll get you the revised deck by Friday.", days_ago=6, from_owner=True),
            _email("Sam <sam@nw.co>", OWNER, "Re: Deck for the board",
                   "Any update on the deck?", days_ago=1),
        ],
    )
    cands = promise_made(tl, NOW)
    assert len(cands) == 1
    c = cands[0]
    assert c.subject_key == "sam@nw.co|deck for the board"
    assert c.value >= 0.9  # overdue + chased
    assert "update" in c.message.lower()


def test_promise_made_skipped_when_owner_followed_up():
    tl = Timeline(
        owner_email=OWNER,
        emails=[
            _email(OWNER, "Sam <sam@nw.co>", "Deck", "I'll send it by Friday.", 6, True),
            _email(OWNER, "Sam <sam@nw.co>", "Re: Deck", "Here it is.", 1, True),
        ],
    )
    assert promise_made(tl, NOW) == []


def test_deadline_from_email_fires_for_a_request():
    tl = Timeline(
        owner_email=OWNER,
        emails=[
            _email("Landlord <office@bryant.example>", OWNER, "Signed lease",
                   "Please send the signed lease by Wednesday.", days_ago=2),
        ],
    )
    cands = deadline_from_email(tl, NOW)
    assert len(cands) == 1
    assert cands[0].deadline is not None


def test_awaiting_reply_is_digest_grade():
    tl = Timeline(
        owner_email=OWNER,
        emails=[
            _email("Priya <priya@h.studio>", OWNER, "SOW",
                   "I need the revised SOW when you get a chance.", days_ago=4),
        ],
    )
    cands = awaiting_reply(tl, NOW)
    assert len(cands) == 1
    assert cands[0].value <= 0.65


# ---- policy --------------------------------------------------------------

def test_policy_rate_limits_then_digests():
    cfg = PolicyConfig(nudge_threshold=0.6, digest_floor=0.3, max_per_day=2)
    cands = [Candidate(kind="x", subject_key=f"k{i}", message="m", value=0.9) for i in range(5)]
    decisions = decide(cands, now=NOW, sent_last_24h=0, cfg=cfg)
    assert [d.disposition for d in decisions].count("nudge") == 2
    assert [d.disposition for d in decisions].count("digest") == 3


def test_policy_suppresses_low_value():
    cfg = PolicyConfig(digest_floor=0.4)
    d = decide([Candidate("x", "k", "m", value=0.2)], now=NOW, sent_last_24h=0, cfg=cfg)
    assert d[0].disposition == "suppress"


# ---- engine (sqlite) ----------------------------------------------------

@pytest.fixture()
def synthetic(monkeypatch, db, user):
    monkeypatch.setattr("app.proactivity.engine.settings.context_source", "synthetic", raising=False)
    monkeypatch.setattr("app.integrations.twilio_client.settings.twilio_account_sid", "", raising=False)
    rows = [
        SyntheticEmail(user_id=user.id, sender=OWNER, recipient="Sam <sam@nw.co>",
                       subject="Board deck", body="I'll get you the deck by Friday, promise.",
                       sent_at=NOW - timedelta(days=6), is_from_owner=True),
        SyntheticEmail(user_id=user.id, sender="Sam <sam@nw.co>", recipient=OWNER,
                       subject="Re: Board deck", body="Any update? Board packet goes out Monday.",
                       sent_at=NOW - timedelta(days=1), is_from_owner=False),
        SyntheticEmail(user_id=user.id, sender="Priya <priya@h.studio>", recipient=OWNER,
                       subject="Scoping", body="Let me know your thoughts on the brief.",
                       sent_at=NOW - timedelta(days=3), is_from_owner=False),
    ]
    db.add_all(rows)
    db.commit()
    return user


def test_sweep_creates_nudge_message_and_is_idempotent(db, synthetic):
    r1 = run_sweep(db, synthetic.id, now=NOW)
    assert r1.nudges, "expected at least one nudge from the overdue deck promise"
    assert db.query(Nudge).filter(Nudge.status == "sent").count() == len(r1.nudges)
    assert db.query(Message).filter(Message.role == "assistant").count() == len(r1.nudges)

    r2 = run_sweep(db, synthetic.id, now=NOW + timedelta(hours=1))
    assert r2.nudges == [] and r2.digest_items == []  # deduped by subject_key


def test_digest_bundles_held_items(db, synthetic):
    run_sweep(db, synthetic.id, now=NOW)
    text = build_digest(db, synthetic.id, now=NOW)
    if db.query(Nudge).filter(Nudge.disposition == "digest").count():
        assert text and text.startswith("A few things")
    else:
        assert text is None
