from __future__ import annotations

from datetime import datetime, timedelta, timezone

from app import web_action_sessions
from app.models import WebActionSession


def test_create_and_get_pending_session_round_trips(db, user):
    session, token = web_action_sessions.create_pending_session(
        db, user.id, task="order pad thai", live_view_url="https://example.com/live/1"
    )

    found = web_action_sessions.get_pending_session(db, token)

    assert found is not None
    assert found.id == session.id
    assert found.user_id == user.id
    assert found.task == "order pad thai"
    assert found.status == "awaiting_confirmation"


def test_get_pending_session_returns_none_for_garbage(db):
    assert web_action_sessions.get_pending_session(db, "not-a-real-token") is None


def test_get_pending_session_returns_none_once_expired(db, user):
    _, token = web_action_sessions.create_pending_session(db, user.id, task="order food")
    row = db.query(WebActionSession).filter(WebActionSession.user_id == user.id).one()
    row.expires_at = datetime.now(timezone.utc) - timedelta(minutes=1)
    db.commit()

    assert web_action_sessions.get_pending_session(db, token) is None


def test_get_pending_session_returns_none_once_already_confirmed(db, user):
    _, token = web_action_sessions.create_pending_session(db, user.id, task="order food")
    row = db.query(WebActionSession).filter(WebActionSession.user_id == user.id).one()
    row.status = "confirmed"
    db.commit()

    assert web_action_sessions.get_pending_session(db, token) is None


def test_mark_awaiting_otp_transitions_status_and_extends_expiry(db, user):
    session, _token = web_action_sessions.create_pending_session(db, user.id, task="order food")
    session.expires_at = datetime.now(timezone.utc) + timedelta(seconds=5)
    db.commit()
    original_expiry = session.expires_at

    web_action_sessions.mark_awaiting_otp(db, session)

    assert session.status == "awaiting_otp"
    assert session.expires_at > original_expiry


def test_get_awaiting_otp_session_finds_the_marked_session(db, user):
    session, _token = web_action_sessions.create_pending_session(db, user.id, task="order food")
    web_action_sessions.mark_awaiting_otp(db, session)

    found = web_action_sessions.get_awaiting_otp_session(db, user.id)

    assert found is not None
    assert found.id == session.id


def test_get_awaiting_otp_session_returns_none_without_one(db, user):
    assert web_action_sessions.get_awaiting_otp_session(db, user.id) is None
    # a plain awaiting_confirmation session (never marked awaiting_otp) doesn't count
    web_action_sessions.create_pending_session(db, user.id, task="order food")
    assert web_action_sessions.get_awaiting_otp_session(db, user.id) is None


def test_get_awaiting_otp_session_returns_none_once_expired(db, user):
    session, _token = web_action_sessions.create_pending_session(db, user.id, task="order food")
    web_action_sessions.mark_awaiting_otp(db, session)
    session.expires_at = datetime.now(timezone.utc) - timedelta(minutes=1)
    db.commit()

    assert web_action_sessions.get_awaiting_otp_session(db, user.id) is None
