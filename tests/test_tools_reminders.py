from __future__ import annotations

from datetime import datetime, timedelta, timezone

from app.agent.tools import ToolContext, run_tool
from app.models import Reminder

NOW = datetime(2026, 9, 21, 9, 0, tzinfo=timezone.utc)


def test_list_reminders_reports_pending_status(db, user):
    db.add(Reminder(user_id=user.id, message="Do your chores", due_at=NOW + timedelta(hours=1)))
    db.commit()

    ctx = ToolContext(db=db, user_id=user.id)
    result = run_tool("list_reminders", {}, ctx)

    assert "Do your chores" in result
    assert "pending" in result


def test_list_reminders_reports_sent_with_no_delivery_confirmation_yet(db, user):
    db.add(
        Reminder(
            user_id=user.id,
            message="Do your chores",
            due_at=NOW - timedelta(hours=1),
            status="sent",
            sent_at=NOW,
            wamid="wamid.ABC123",
        )
    )
    db.commit()

    ctx = ToolContext(db=db, user_id=user.id)
    result = run_tool("list_reminders", {}, ctx)

    assert "delivery not yet confirmed" in result


def test_list_reminders_reports_the_real_delivery_status_once_known(db, user):
    db.add(
        Reminder(
            user_id=user.id,
            message="Do your chores",
            due_at=NOW - timedelta(hours=1),
            status="sent",
            sent_at=NOW,
            wamid="wamid.ABC123",
            delivery_status="read",
            delivery_status_at=NOW,
        )
    )
    db.commit()

    ctx = ToolContext(db=db, user_id=user.id)
    result = run_tool("list_reminders", {}, ctx)

    assert "sent, read" in result


def test_list_reminders_filters_by_status(db, user):
    db.add(Reminder(user_id=user.id, message="Pending one", due_at=NOW + timedelta(hours=1)))
    db.add(
        Reminder(
            user_id=user.id, message="Sent one", due_at=NOW - timedelta(hours=1),
            status="sent", sent_at=NOW,
        )
    )
    db.commit()

    ctx = ToolContext(db=db, user_id=user.id)
    result = run_tool("list_reminders", {"status": "pending"}, ctx)

    assert "Pending one" in result
    assert "Sent one" not in result


def test_list_reminders_reports_none(db, user):
    ctx = ToolContext(db=db, user_id=user.id)
    result = run_tool("list_reminders", {}, ctx)

    assert result == "No reminders."
