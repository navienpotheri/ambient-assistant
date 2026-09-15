from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from app.models import Message, Nudge, Reminder, TimelineItem
from app.proactivity import build_digest, run_sweep
from app.proactivity.engine import check_due_reminders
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
def synthetic(db, user):
    def item(eid, frm, to, subject, body, days_ago, from_owner=False):
        return TimelineItem(
            user_id=user.id, source="seed", external_id=eid, kind="email",
            title=subject, body=body, from_addr=frm, to_addr=to,
            is_from_owner=from_owner, occurred_at=NOW - timedelta(days=days_ago), data={},
        )

    db.add_all([
        item("d1", OWNER, "Sam <sam@nw.co>", "Board deck",
             "I'll get you the deck by Friday, promise.", 6, from_owner=True),
        item("d2", "Sam <sam@nw.co>", OWNER, "Re: Board deck",
             "Any update? Board packet goes out Monday.", 1),
        item("d3", "Priya <priya@h.studio>", OWNER, "Scoping",
             "Let me know your thoughts on the brief.", 3),
    ])
    db.commit()
    return user


def test_sweep_creates_nudge_message_and_is_idempotent(db, synthetic):
    r1 = run_sweep(db, synthetic.id, now=NOW)
    assert r1.nudges, "expected at least one nudge from the overdue deck promise"
    assert db.query(Nudge).filter(Nudge.status == "sent").count() == len(r1.nudges)
    assert db.query(Message).filter(Message.role == "assistant").count() == len(r1.nudges)

    r2 = run_sweep(db, synthetic.id, now=NOW + timedelta(hours=1))
    assert r2.nudges == [] and r2.digest_items == []  # deduped by subject_key


def test_sweep_survives_a_delivery_failure_without_marking_the_nudge_sent(db, synthetic, monkeypatch):
    def _boom(*a, **k):
        raise RuntimeError("401 unauthorized")

    monkeypatch.setattr("app.messaging.send_on_channel", _boom)

    result = run_sweep(db, synthetic.id, now=NOW)

    assert result.nudges, "the sweep still reports what it tried to send"
    nudge_rows = db.query(Nudge).filter(Nudge.disposition == "nudge").all()
    assert nudge_rows, "expected at least one nudge-disposition row"
    assert all(n.status == "pending" for n in nudge_rows)  # not "sent" - it never delivered
    assert db.query(Message).count() == 0


def test_dry_run_does_not_persist_nudges_or_affect_rate_limit(db, synthetic):
    r1 = run_sweep(db, synthetic.id, now=NOW, send=False)
    assert r1.nudges, "dry run should still report what it would have sent"
    assert db.query(Nudge).count() == 0  # nothing persisted
    assert db.query(Message).count() == 0  # nothing actually delivered

    # a real sweep right after should behave as if the dry run never happened
    r2 = run_sweep(db, synthetic.id, now=NOW)
    assert r2.nudges == r1.nudges


def test_digest_bundles_held_items(db, synthetic):
    run_sweep(db, synthetic.id, now=NOW)
    text = build_digest(db, synthetic.id, now=NOW)
    if db.query(Nudge).filter(Nudge.disposition == "digest").count():
        assert text and text.startswith("A few things")
    else:
        assert text is None


# ---- reminders -------------------------------------------------------------

def test_check_due_reminders_delivers_and_marks_sent(db, user):
    db.add(Reminder(user_id=user.id, message="Call mom", due_at=NOW - timedelta(minutes=1)))
    db.commit()

    sent = check_due_reminders(db, user.id, now=NOW)

    assert sent == ["Call mom"]
    row = db.query(Reminder).one()
    assert row.status == "sent"
    assert row.sent_at is not None
    assert db.query(Message).filter(Message.role == "assistant").count() == 1


def test_delivery_uses_a_template_outside_the_24h_whatsapp_window(db, user, monkeypatch):
    from app.config import settings

    monkeypatch.setattr(settings, "primary_channel", "meta_whatsapp")
    monkeypatch.setattr(settings, "whatsapp_proactive_template_name", "assistant_update")
    monkeypatch.setattr(settings, "whatsapp_proactive_template_lang", "en")
    user.last_inbound_at = NOW - timedelta(hours=30)  # outside the 24h window
    db.commit()

    captured = {}
    monkeypatch.setattr(
        "app.integrations.meta_whatsapp.send_template_message",
        lambda to, name, lang, body: captured.update(to=to, name=name, lang=lang, body=body),
    )

    db.add(Reminder(user_id=user.id, message="Call mom", due_at=NOW - timedelta(minutes=1)))
    db.commit()

    check_due_reminders(db, user.id, now=NOW)

    assert captured == {
        "to": user.phone, "name": "assistant_update", "lang": "en", "body": "Call mom",
    }
    assert db.query(Reminder).one().status == "sent"


def test_delivery_stays_free_form_within_the_24h_window_even_with_a_template_configured(
    db, user, monkeypatch
):
    from app.config import settings

    monkeypatch.setattr(settings, "primary_channel", "meta_whatsapp")
    monkeypatch.setattr(settings, "whatsapp_proactive_template_name", "assistant_update")
    user.last_inbound_at = NOW - timedelta(hours=1)  # inside the 24h window
    db.commit()

    template_called = []
    monkeypatch.setattr(
        "app.integrations.meta_whatsapp.send_template_message",
        lambda *a, **k: template_called.append(1),
    )
    sent_free_form = []
    monkeypatch.setattr(
        "app.messaging.send_on_channel", lambda to, body, channel: sent_free_form.append(body)
    )

    db.add(Reminder(user_id=user.id, message="Call mom", due_at=NOW - timedelta(minutes=1)))
    db.commit()

    check_due_reminders(db, user.id, now=NOW)

    assert sent_free_form == ["Call mom"]
    assert template_called == []


def test_check_due_reminders_survives_a_delivery_failure_and_leaves_it_pending(db, user, monkeypatch):
    """A dead channel token (e.g. an expired Meta WhatsApp token) must not crash the whole
    sweep, and the reminder must stay pending so it retries next time - not get silently
    marked sent and lost."""
    def _boom(*a, **k):
        raise RuntimeError("401 unauthorized")

    monkeypatch.setattr("app.messaging.send_on_channel", _boom)

    db.add(Reminder(user_id=user.id, message="Call mom", due_at=NOW - timedelta(minutes=1)))
    db.commit()

    sent = check_due_reminders(db, user.id, now=NOW)

    assert sent == ["Call mom"]  # reported as "attempted this sweep", not "delivered"
    row = db.query(Reminder).one()
    assert row.status == "pending"  # not lost - will retry next sweep
    assert row.sent_at is None
    assert db.query(Message).filter(Message.role == "assistant").count() == 0


def test_check_due_reminders_ignores_future_ones(db, user):
    db.add(Reminder(user_id=user.id, message="Later", due_at=NOW + timedelta(hours=1)))
    db.commit()

    sent = check_due_reminders(db, user.id, now=NOW)

    assert sent == []
    assert db.query(Reminder).one().status == "pending"


def test_check_due_reminders_dry_run_does_not_mark_sent(db, user):
    db.add(Reminder(user_id=user.id, message="Call mom", due_at=NOW - timedelta(minutes=1)))
    db.commit()

    sent = check_due_reminders(db, user.id, now=NOW, send=False)

    assert sent == ["Call mom"], "dry run should still report what would fire"
    assert db.query(Message).count() == 0  # nothing actually delivered
    assert db.query(Reminder).one().status == "pending"  # not lost - still fires for real later
