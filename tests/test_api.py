from __future__ import annotations

from datetime import datetime, timedelta, timezone

from app.models import Nudge, OAuthAccount, Reminder
from app.routes import api


NOW = datetime(2026, 9, 16, 12, 0, tzinfo=timezone.utc)


def _nudge(user_id, status="pending", **kw):
    return Nudge(
        user_id=user_id, kind="promise_made", disposition="nudge",
        subject_key=kw.pop("subject_key", "k1"), message=kw.pop("message", "Follow up with Sam"),
        evidence="", value=0.8, status=status, created_at=NOW,
    )


# ---- nudges ------------------------------------------------------------

def test_get_nudges_excludes_sent_and_dismissed(db, user):
    db.add(_nudge(user.id, status="pending", subject_key="a"))
    db.add(_nudge(user.id, status="sent", subject_key="b"))
    db.add(_nudge(user.id, status="dismissed", subject_key="c"))
    db.commit()

    result = api.get_nudges(user, db)

    assert [n["message"] for n in result["nudges"]] == ["Follow up with Sam"]


def test_dismiss_nudge_is_user_scoped(db, user):
    other_user_nudge = _nudge(999, status="pending")
    db.add(other_user_nudge)
    db.commit()

    from fastapi import HTTPException
    import pytest

    with pytest.raises(HTTPException) as exc:
        api.dismiss_nudge_route(other_user_nudge.id, user, db)
    assert exc.value.status_code == 404

    db.refresh(other_user_nudge)
    assert other_user_nudge.status == "pending"  # untouched


def test_dismiss_nudge_is_idempotent(db, user):
    n = _nudge(user.id, status="pending")
    db.add(n)
    db.commit()

    first = api.dismiss_nudge_route(n.id, user, db)
    second = api.dismiss_nudge_route(n.id, user, db)

    assert first["status"] == "dismissed"
    assert second["status"] == "dismissed"  # no error on a second call


# ---- reminders ------------------------------------------------------------

def test_create_and_list_reminders_round_trip(db, user):
    body = api.CreateReminderRequest(message="Call the bank", due_at=NOW + timedelta(hours=1))

    created = api.create_reminder(body, user, db)
    listed = api.get_reminders(user, db)

    assert created["message"] == "Call the bank"
    assert [r["message"] for r in listed["reminders"]] == ["Call the bank"]


def test_get_reminders_excludes_sent(db, user):
    db.add(Reminder(user_id=user.id, message="Old", due_at=NOW, status="sent"))
    db.commit()

    result = api.get_reminders(user, db)

    assert result["reminders"] == []


# ---- connections ------------------------------------------------------------

def test_get_connections_lists_google_and_slack_accounts(db, user):
    from app.models import SlackInstall

    db.add(OAuthAccount(
        user_id=user.id, provider="google", account_email="me@example.com",
        access_token="a", refresh_token="r", scopes="gmail.readonly calendar.events",
    ))
    db.add(SlackInstall(
        user_id=user.id, team_id="T1", team_name="Acme Corp", bot_token="xoxb-test",
    ))
    db.commit()

    result = api.get_connections(user, db)

    providers = {c["provider"] for c in result["connections"]}
    assert providers == {"google", "slack"}
    google = next(c for c in result["connections"] if c["provider"] == "google")
    assert google["account_email"] == "me@example.com"
    assert google["scopes"] == ["gmail.readonly", "calendar.events"]
    slack = next(c for c in result["connections"] if c["provider"] == "slack")
    assert slack["team_name"] == "Acme Corp"
    assert slack["team_id"] == "T1"


def test_get_connections_empty_when_none_connected(db, user):
    result = api.get_connections(user, db)
    assert result["connections"] == []


# ---- chat -------------------------------------------------------------

def test_send_chat_message_rate_limits_a_single_user(db, user, monkeypatch):
    import pytest
    from fastapi import HTTPException

    monkeypatch.setattr(api, "handle_message", lambda db, *, user_id, text, channel: "ok")
    monkeypatch.setattr(api, "CHAT_RATE_LIMIT", 2)

    api.send_chat_message(api.ChatSendRequest(text="one"), user, db)
    api.send_chat_message(api.ChatSendRequest(text="two"), user, db)

    with pytest.raises(HTTPException) as exc:
        api.send_chat_message(api.ChatSendRequest(text="three"), user, db)
    assert exc.value.status_code == 429


def test_send_chat_message_calls_handle_message_with_web_channel(db, user, monkeypatch):
    captured = {}

    def fake_handle_message(db, *, user_id, text, channel):
        captured.update(user_id=user_id, text=text, channel=channel)
        return "the reply"

    monkeypatch.setattr(api, "handle_message", fake_handle_message)

    result = api.send_chat_message(api.ChatSendRequest(text="hi"), user, db)

    assert result.reply == "the reply"
    assert captured == {"user_id": user.id, "text": "hi", "channel": "web"}


def test_get_chat_history_returns_oldest_first(db, user, monkeypatch):
    from app.models import Message

    db.add(Message(user_id=user.id, role="user", text="first", channel="web"))
    db.add(Message(user_id=user.id, role="assistant", text="second", channel="web"))
    db.commit()

    result = api.get_chat_history(50, user, db)

    assert [m["text"] for m in result["messages"]] == ["first", "second"]


def test_get_me_returns_the_users_email(db, user):
    assert api.get_me(user) == {"email": user.email}


# ---- phone linking ---------------------------------------------------------

def test_link_phone_succeeds_with_a_valid_token(db, user):
    from app.phone_link import create_link_token

    user.phone = None
    db.commit()
    token = create_link_token(db, "+19998887777", "whatsapp")

    result = api.link_phone(api.LinkPhoneRequest(token=token), user, db)

    assert result == {"phone": "+19998887777"}
    db.refresh(user)
    assert user.phone == "+19998887777"


def test_link_phone_404s_on_an_invalid_token(db, user):
    import pytest
    from fastapi import HTTPException

    with pytest.raises(HTTPException) as exc:
        api.link_phone(api.LinkPhoneRequest(token="bogus"), user, db)
    assert exc.value.status_code == 404


def test_link_phone_409s_when_number_belongs_to_someone_else(db, user):
    import pytest
    from fastapi import HTTPException

    from app.models import User
    from app.phone_link import create_link_token

    other = User(phone="+19998887777", email="other@example.com")
    db.add(other)
    db.commit()
    token = create_link_token(db, "+19998887777", "sms")

    with pytest.raises(HTTPException) as exc:
        api.link_phone(api.LinkPhoneRequest(token=token), user, db)
    assert exc.value.status_code == 409
