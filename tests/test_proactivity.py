from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from app.models import Draft, Message, Nudge, Reminder, TimelineItem
from app.proactivity import build_digest, run_sweep
from app.proactivity.engine import check_due_reminders
from app.proactivity.detectors import (
    awaiting_reply,
    deadline_from_email,
    is_goal_due_for_checkin,
    life_journey,
    promise_made,
)
from app.proactivity.policy import PolicyConfig, decide
from app.proactivity.types import Candidate, TLEmail, TLGoal, Timeline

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


def _goal(id_, title, created_days_ago, last_checked_days_ago=None, description=""):
    return TLGoal(
        id=id_,
        title=title,
        description=description,
        created_at=NOW - timedelta(days=created_days_ago),
        last_checked_at=(
            NOW - timedelta(days=last_checked_days_ago)
            if last_checked_days_ago is not None
            else None
        ),
    )


def test_life_journey_fires_for_a_goal_never_checked_and_old_enough():
    tl = Timeline(owner_email=OWNER, goals=[_goal(1, "Learn Spanish", created_days_ago=8)])
    cands = life_journey(tl, NOW)
    assert len(cands) == 1
    assert cands[0].subject_key == "goal|1"
    assert "Learn Spanish" in cands[0].message
    assert cands[0].value < 0.75  # must stay digest-grade, never a real-time nudge


def test_life_journey_skips_a_goal_created_too_recently():
    tl = Timeline(owner_email=OWNER, goals=[_goal(1, "Learn Spanish", created_days_ago=2)])
    assert life_journey(tl, NOW) == []


def test_life_journey_skips_a_goal_checked_recently():
    tl = Timeline(
        owner_email=OWNER,
        goals=[_goal(1, "Learn Spanish", created_days_ago=30, last_checked_days_ago=2)],
    )
    assert life_journey(tl, NOW) == []


def test_life_journey_fires_again_once_the_cadence_window_passes():
    tl = Timeline(
        owner_email=OWNER,
        goals=[_goal(1, "Learn Spanish", created_days_ago=30, last_checked_days_ago=8)],
    )
    assert len(life_journey(tl, NOW)) == 1


def test_is_goal_due_for_checkin_uses_last_checked_over_created():
    goal = _goal(1, "X", created_days_ago=100, last_checked_days_ago=1)
    assert is_goal_due_for_checkin(goal, NOW) is False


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


def test_policy_takes_action_above_the_action_threshold():
    cfg = PolicyConfig(nudge_threshold=0.75, queued_action_threshold=0.85, max_per_day=5)
    c = Candidate(kind="promise_made", subject_key="k", message="m", value=0.9, actionable=True)
    d = decide([c], now=NOW, sent_last_24h=0, cfg=cfg)
    assert d[0].disposition == "queued_action"


def test_policy_nudges_instead_of_acting_below_the_action_threshold():
    """High enough to nudge, not high enough - or not actionable - to act on its own."""
    cfg = PolicyConfig(nudge_threshold=0.75, queued_action_threshold=0.85, max_per_day=5)
    actionable_but_not_confident = Candidate(
        kind="promise_made", subject_key="k1", message="m", value=0.8, actionable=True
    )
    high_value_but_not_actionable = Candidate(
        kind="awaiting_reply", subject_key="k2", message="m", value=0.9, actionable=False
    )
    decisions = decide(
        [actionable_but_not_confident, high_value_but_not_actionable],
        now=NOW, sent_last_24h=0, cfg=cfg,
    )
    assert [d.disposition for d in decisions] == ["nudge", "nudge"]


def test_policy_queued_action_still_counts_against_the_daily_budget():
    cfg = PolicyConfig(nudge_threshold=0.75, queued_action_threshold=0.85, max_per_day=1)
    cands = [
        Candidate(kind="promise_made", subject_key="k1", message="m", value=0.95, actionable=True),
        Candidate(kind="promise_made", subject_key="k2", message="m", value=0.9, actionable=True),
    ]
    decisions = decide(cands, now=NOW, sent_last_24h=0, cfg=cfg)
    assert decisions[0].disposition == "queued_action"
    assert decisions[1].disposition == "digest"  # budget already spent by the first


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


def test_sweep_creates_queued_action_and_is_idempotent(db, synthetic):
    # The overdue, chased deck promise is high-value + actionable - it clears
    # queued_action_threshold, so the sweep drafts the reply instead of just asking.
    r1 = run_sweep(db, synthetic.id, now=NOW)
    assert r1.actions, "expected the overdue deck promise to become a queued action"
    assert db.query(Nudge).filter(Nudge.status == "sent").count() == len(r1.actions)
    assert db.query(Message).filter(Message.role == "assistant").count() == len(r1.actions)
    assert db.query(Draft).count() == 1
    assert "Drafted an email to sam@nw.co" in r1.actions[0]

    r2 = run_sweep(db, synthetic.id, now=NOW + timedelta(hours=1))
    assert r2.actions == [] and r2.nudges == [] and r2.digest_items == []  # deduped by subject_key


def test_sweep_survives_a_delivery_failure_without_marking_the_action_sent(db, synthetic, monkeypatch):
    def _boom(*a, **k):
        raise RuntimeError("401 unauthorized")

    monkeypatch.setattr("app.messaging.send_on_channel", _boom)

    result = run_sweep(db, synthetic.id, now=NOW)

    assert result.actions, "the sweep still reports what it tried to send"
    action_rows = db.query(Nudge).filter(Nudge.disposition == "queued_action").all()
    assert action_rows, "expected at least one queued_action-disposition row"
    assert all(n.status == "pending" for n in action_rows)  # not "sent" - it never delivered
    assert db.query(Message).count() == 0


def test_dry_run_does_not_persist_or_create_a_real_draft(db, synthetic):
    r1 = run_sweep(db, synthetic.id, now=NOW, send=False)
    assert r1.actions, "dry run should still report what it would have sent"
    assert db.query(Nudge).count() == 0  # nothing persisted
    assert db.query(Message).count() == 0  # nothing actually delivered
    assert db.query(Draft).count() == 0  # and no real draft left behind

    # a real sweep right after should behave as if the dry run never happened - same
    # candidate acted on, though the message differs: dry run previews the original
    # ask-style text (no side effect triggered), the real run reports what was done.
    r2 = run_sweep(db, synthetic.id, now=NOW)
    assert len(r2.actions) == len(r1.actions) == 1
    assert "Drafted an email to sam@nw.co" in r2.actions[0]


def test_take_action_falls_back_to_the_candidate_message_without_an_action_payload(db, user):
    from app.proactivity.engine import _take_action

    c = Candidate(kind="promise_made", subject_key="k", message="ask-style fallback", value=0.9)
    assert _take_action(db, user.id, c) == "ask-style fallback"
    assert db.query(Draft).count() == 0


def test_digest_bundles_held_items(db, synthetic):
    run_sweep(db, synthetic.id, now=NOW)
    text = build_digest(db, synthetic.id, now=NOW)
    if db.query(Nudge).filter(Nudge.disposition == "digest").count():
        assert text and text.startswith("A few things")
    else:
        assert text is None


def test_sweep_checks_in_on_a_due_goal_and_persists_last_checked_at(db, user):
    from app.models import Goal

    goal = Goal(user_id=user.id, title="Get back into shape", created_at=NOW - timedelta(days=10))
    db.add(goal)
    db.commit()

    result = run_sweep(db, user.id, now=NOW)

    assert any("Get back into shape" in item for item in result.digest_items)
    db.refresh(goal)
    assert goal.last_checked_at.replace(tzinfo=timezone.utc) == NOW

    # a second sweep right after must not check in again - the cadence window hasn't passed
    result2 = run_sweep(db, user.id, now=NOW + timedelta(hours=1))
    assert result2.digest_items == []


def test_sweep_leaves_a_freshly_created_goal_alone(db, user):
    from app.models import Goal

    goal = Goal(user_id=user.id, title="Learn Spanish", created_at=NOW)
    db.add(goal)
    db.commit()

    result = run_sweep(db, user.id, now=NOW)

    assert result.digest_items == []
    db.refresh(goal)
    assert goal.last_checked_at is None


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


def test_check_due_reminders_captures_the_wamid_for_later_status_tracking(db, user, monkeypatch):
    monkeypatch.setattr(
        "app.messaging.send_on_channel", lambda to, body, channel: "wamid.ABC123"
    )

    db.add(Reminder(user_id=user.id, message="Call mom", due_at=NOW - timedelta(minutes=1)))
    db.commit()

    check_due_reminders(db, user.id, now=NOW)

    row = db.query(Reminder).one()
    assert row.status == "sent"
    assert row.wamid == "wamid.ABC123"
    assert row.delivery_status is None  # no status callback has arrived yet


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
