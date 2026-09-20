from __future__ import annotations

import asyncio
from datetime import datetime, timezone

from starlette.background import BackgroundTasks

from app import messaging
from app.integrations import twilio_client

NOW = datetime(2026, 9, 21, 9, 0, tzinfo=timezone.utc)


class FakeRequest:
    def __init__(self, form: dict, headers: dict | None = None):
        self._form = form
        self.headers = headers or {}

    async def form(self):
        return self._form


def test_bare_strips_whatsapp_prefix():
    assert messaging._bare("whatsapp:+15550001111") == "+15550001111"
    assert messaging._bare(" +15550001111 ") == "+15550001111"


def test_webhook_acks_and_schedules_the_agent(monkeypatch):
    monkeypatch.setattr(messaging.settings, "validate_twilio_signature", False)
    bg = BackgroundTasks()
    req = FakeRequest({"From": "whatsapp:+15550001111", "Body": "  hi there  "})

    resp = asyncio.run(messaging.twilio_webhook(req, bg, "whatsapp"))

    assert resp.status_code == 200
    assert b"<Response></Response>" in resp.body
    assert len(bg.tasks) == 1
    assert bg.tasks[0].args == ("whatsapp:+15550001111", "hi there", "whatsapp")


def test_webhook_rejects_bad_signature(monkeypatch):
    monkeypatch.setattr(messaging.settings, "validate_twilio_signature", True)
    monkeypatch.setattr(messaging.settings, "twilio_auth_token", "")  # can't validate -> reject
    bg = BackgroundTasks()
    req = FakeRequest({"From": "+15550001111", "Body": "hi"}, {"x-twilio-signature": "nope"})

    resp = asyncio.run(messaging.twilio_webhook(req, bg, "sms"))
    assert resp.status_code == 403
    assert not bg.tasks


def test_send_message_whatsapp_prefixes_correctly(monkeypatch):
    captured: dict = {}

    class _Msgs:
        def create(self, **kw):
            captured.update(kw)

    class _Client:
        messages = _Msgs()

    monkeypatch.setattr(twilio_client, "_client", lambda: _Client())
    monkeypatch.setattr(twilio_client.settings, "twilio_account_sid", "AC123")
    monkeypatch.setattr(twilio_client.settings, "whatsapp_from", "whatsapp:+14155238886")

    twilio_client.send_message("+15550001234", "hello", channel="whatsapp")
    assert captured["to"] == "whatsapp:+15550001234"
    assert captured["from_"] == "whatsapp:+14155238886"


def test_send_message_sms_is_plain(monkeypatch):
    captured: dict = {}

    class _Msgs:
        def create(self, **kw):
            captured.update(kw)

    class _Client:
        messages = _Msgs()

    monkeypatch.setattr(twilio_client, "_client", lambda: _Client())
    monkeypatch.setattr(twilio_client.settings, "twilio_account_sid", "AC123")
    monkeypatch.setattr(twilio_client.settings, "twilio_from_number", "+15550000000")

    twilio_client.send_message("+15550001234", "hello", channel="sms")
    assert captured["to"] == "+15550001234"
    assert captured["from_"] == "+15550000000"


def test_send_on_channel_dispatches_to_meta(monkeypatch):
    from app import messaging as msg_mod
    from app.integrations import meta_whatsapp

    captured = {}
    monkeypatch.setattr(meta_whatsapp, "send_message", lambda to, body: captured.update(to=to, body=body))
    msg_mod.send_on_channel("+15550001111", "hey", "meta_whatsapp")
    assert captured == {"to": "+15550001111", "body": "hey"}


def test_send_on_channel_dispatches_to_twilio(monkeypatch):
    from app import messaging as msg_mod

    captured = {}
    monkeypatch.setattr(
        msg_mod, "twilio_send_message", lambda to, body, channel: captured.update(to=to, body=body, channel=channel)
    )
    msg_mod.send_on_channel("+15550001111", "hey", "sms")
    assert captured == {"to": "+15550001111", "body": "hey", "channel": "sms"}


def test_process_inbound_onboards_an_unknown_number(monkeypatch, db):
    from app.models import PhoneLinkToken

    monkeypatch.setattr(messaging, "SessionLocal", lambda: db)
    captured = {}
    monkeypatch.setattr(
        messaging, "send_on_channel", lambda to, body, channel: captured.update(to=to, body=body)
    )

    messaging.process_inbound("+19998887777", "hi", "sms")

    assert captured["to"] == "+19998887777"
    assert "isn't linked to an account yet" in captured["body"]
    assert "/link-phone?token=" in captured["body"]

    token_row = db.query(PhoneLinkToken).filter(PhoneLinkToken.phone == "+19998887777").one()
    assert token_row.channel == "sms"
    assert token_row.consumed_at is None


def test_process_inbound_runs_the_agent_for_a_known_number(monkeypatch, db, user):
    monkeypatch.setattr(messaging, "SessionLocal", lambda: db)
    monkeypatch.setattr(messaging, "handle_message", lambda db, user_id, text, channel: f"echo:{text}")
    captured = {}
    monkeypatch.setattr(
        messaging, "send_on_channel", lambda to, body, channel: captured.update(to=to, body=body)
    )

    messaging.process_inbound(user.phone, "hello", "sms")

    assert captured == {"to": user.phone, "body": "echo:hello"}


def test_process_inbound_rate_limits_a_single_sender(monkeypatch, db, user):
    monkeypatch.setattr(messaging, "SessionLocal", lambda: db)
    monkeypatch.setattr(messaging, "handle_message", lambda db, user_id, text, channel: "ok")
    monkeypatch.setattr(messaging, "MESSAGE_RATE_LIMIT", 2)
    sent = []
    monkeypatch.setattr(
        messaging, "send_on_channel", lambda to, body, channel: sent.append(body)
    )

    messaging.process_inbound(user.phone, "one", "sms")
    messaging.process_inbound(user.phone, "two", "sms")
    messaging.process_inbound(user.phone, "three", "sms")

    assert sent == ["ok", "ok", messaging.RATE_LIMIT_MESSAGE]


def test_process_inbound_slack_routes_by_team_and_replies_via_the_teams_bot_token(
    monkeypatch, db, user
):
    from app.integrations import slack as slack_integration
    from app.models import SlackInstall

    install = SlackInstall(user_id=user.id, team_id="T1", team_name="Acme", bot_token="xoxb-t1")
    db.add(install)
    db.commit()

    monkeypatch.setattr(messaging, "SessionLocal", lambda: db)
    monkeypatch.setattr(messaging, "handle_message", lambda db, user_id, text, channel: f"echo:{text}")
    captured = {}
    monkeypatch.setattr(
        slack_integration, "send_message",
        lambda channel, body, bot_token=None: captured.update(
            channel=channel, body=body, bot_token=bot_token
        ),
    )

    messaging.process_inbound_slack("T1", "D123", "hello")

    assert captured == {"channel": "D123", "body": "echo:hello", "bot_token": "xoxb-t1"}


def test_process_inbound_slack_ignores_an_unrecognized_team(monkeypatch, db):
    from app.integrations import slack as slack_integration

    monkeypatch.setattr(messaging, "SessionLocal", lambda: db)
    called = []
    monkeypatch.setattr(slack_integration, "send_message", lambda *a, **k: called.append(a))

    messaging.process_inbound_slack("T-unknown", "D123", "hello")

    assert called == []


def test_process_inbound_location_ignores_an_unknown_number(monkeypatch, db):
    monkeypatch.setattr(messaging, "SessionLocal", lambda: db)
    called = []
    monkeypatch.setattr(messaging, "send_on_channel", lambda *a, **k: called.append(a))

    messaging.process_inbound_location("+19998887777", 12.9, 77.6, "meta_whatsapp")

    assert called == []


def test_process_inbound_button_ignores_an_unrecognized_prefix(monkeypatch, db):
    monkeypatch.setattr(messaging, "SessionLocal", lambda: db)
    called = []
    monkeypatch.setattr(messaging, "send_on_channel", lambda *a, **k: called.append(a))

    messaging.process_inbound_button("+15550001111", "some_other_button:xyz", "meta_whatsapp")

    assert called == []


def test_process_inbound_button_confirms_and_pays_for_a_valid_session(monkeypatch, db, user):
    from app.integrations import web_action
    from app.integrations.web_action import WebTaskResult
    from app.web_action_sessions import create_pending_session

    user.phone = "+15550001111"
    db.commit()
    session, token = create_pending_session(db, user.id, task="order pad thai")

    monkeypatch.setattr(messaging, "SessionLocal", lambda: db)
    monkeypatch.setattr(
        web_action, "confirm_and_pay",
        lambda s: WebTaskResult("Order placed! Code FOOD-9X."),
    )
    sent = []
    monkeypatch.setattr(messaging, "send_on_channel", lambda *a, **k: sent.append(a))

    messaging.process_inbound_button(
        "+15550001111", f"{messaging.CONFIRM_PAY_PREFIX}{token}", "meta_whatsapp"
    )

    assert sent == [("+15550001111", "Order placed! Code FOOD-9X.", "meta_whatsapp")]
    # process_inbound_button closes its own db.close() on the shared test session, which
    # detaches `session` - re-fetch by id instead of db.refresh(session).
    from app.models import WebActionSession

    refreshed = db.get(WebActionSession, session.id)
    assert refreshed.status == "confirmed"
    assert refreshed.confirmed_at is not None


def test_process_inbound_button_reports_failure_without_crashing(monkeypatch, db, user):
    from app.integrations import web_action
    from app.web_action_sessions import create_pending_session

    user.phone = "+15550001111"
    db.commit()
    session, token = create_pending_session(db, user.id, task="order pad thai")

    def boom(s):
        raise RuntimeError("browser disconnected")

    monkeypatch.setattr(messaging, "SessionLocal", lambda: db)
    monkeypatch.setattr(web_action, "confirm_and_pay", boom)
    sent = []
    monkeypatch.setattr(messaging, "send_on_channel", lambda *a, **k: sent.append(a))

    messaging.process_inbound_button(
        "+15550001111", f"{messaging.CONFIRM_PAY_PREFIX}{token}", "meta_whatsapp"
    )

    assert len(sent) == 1
    from app.models import WebActionSession

    refreshed = db.get(WebActionSession, session.id)
    assert refreshed.status == "failed"


def test_process_inbound_button_asks_for_an_otp_when_confirm_and_pay_pauses(monkeypatch, db, user):
    from app.integrations import web_action
    from app.integrations.web_action import WebTaskResult
    from app.models import WebActionSession
    from app.web_action_sessions import create_pending_session

    user.phone = "+15550001111"
    db.commit()
    session, token = create_pending_session(db, user.id, task="order pad thai")

    monkeypatch.setattr(messaging, "SessionLocal", lambda: db)
    monkeypatch.setattr(
        web_action, "confirm_and_pay",
        lambda s: WebTaskResult("Enter the OTP sent to your phone", paused=True),
    )
    sent = []
    monkeypatch.setattr(messaging, "send_on_channel", lambda *a, **k: sent.append(a))

    messaging.process_inbound_button(
        "+15550001111", f"{messaging.CONFIRM_PAY_PREFIX}{token}", "meta_whatsapp"
    )

    assert len(sent) == 1
    assert "Enter the OTP sent to your phone" in sent[0][1]
    refreshed = db.get(WebActionSession, session.id)
    assert refreshed.status == "awaiting_otp"


def test_process_inbound_treats_a_reply_as_the_otp_when_a_session_is_awaiting_one(monkeypatch, db, user):
    from app.integrations import web_action
    from app.integrations.web_action import WebTaskResult
    from app.models import WebActionSession
    from app.web_action_sessions import create_pending_session, mark_awaiting_otp

    user.phone = "+15550001111"
    db.commit()
    session, _token = create_pending_session(db, user.id, task="order pad thai")
    mark_awaiting_otp(db, session)

    monkeypatch.setattr(messaging.settings, "validate_twilio_signature", False)
    monkeypatch.setattr(messaging, "SessionLocal", lambda: db)
    captured_otp = []

    def fake_submit_otp(s, otp):
        captured_otp.append(otp)
        return WebTaskResult("Order placed! Code FOOD-9X.")

    monkeypatch.setattr(web_action, "submit_otp", fake_submit_otp)
    handle_message_called = []
    monkeypatch.setattr(
        messaging, "handle_message", lambda *a, **k: handle_message_called.append(1)
    )
    sent = []
    monkeypatch.setattr(messaging, "send_on_channel", lambda *a, **k: sent.append(a))

    messaging.process_inbound("+15550001111", "482913", "meta_whatsapp")

    assert captured_otp == ["482913"]
    assert handle_message_called == []  # never fell through to the general agent loop
    assert sent == [("+15550001111", "Order placed! Code FOOD-9X.", "meta_whatsapp")]
    refreshed = db.get(WebActionSession, session.id)
    assert refreshed.status == "confirmed"


def test_process_inbound_button_verifies_and_connects_swiggy_on_a_real_login(monkeypatch, db, user):
    from app.integrations import web_action
    from app.integrations.web_action import WebTaskResult
    from app.models import User, WebActionSession
    from app.web_action_sessions import create_pending_session

    user.phone = "+15550001111"
    db.commit()
    session, token = create_pending_session(
        db, user.id, task="connect Swiggy", context_id="ctx_new", kind="login"
    )

    monkeypatch.setattr(messaging, "SessionLocal", lambda: db)
    monkeypatch.setattr(
        web_action, "verify_login",
        lambda s: WebTaskResult("Landed on the account page."),
    )
    sent = []
    monkeypatch.setattr(messaging, "send_on_channel", lambda *a, **k: sent.append(a))

    messaging.process_inbound_button(
        "+15550001111", f"{messaging.CONFIRM_LOGIN_PREFIX}{token}", "meta_whatsapp"
    )

    assert sent == [("+15550001111", "Swiggy's connected - go ahead and ask me to order again.", "meta_whatsapp")]
    refreshed = db.get(WebActionSession, session.id)
    assert refreshed.status == "confirmed"
    refreshed_user = db.get(User, user.id)
    assert refreshed_user.swiggy_context_id == "ctx_new"


def test_process_inbound_button_does_not_connect_swiggy_on_a_premature_login_tap(monkeypatch, db, user):
    """The bug this guards: a user tapping "I'm logged in" before actually logging in must
    not get treated as connected - verify_login has to actually check the page."""
    from app.integrations import web_action
    from app.integrations.web_action import WebTaskResult
    from app.models import User, WebActionSession
    from app.web_action_sessions import create_pending_session

    user.phone = "+15550001111"
    db.commit()
    session, token = create_pending_session(
        db, user.id, task="connect Swiggy", context_id="ctx_new", kind="login"
    )

    monkeypatch.setattr(messaging, "SessionLocal", lambda: db)
    monkeypatch.setattr(
        web_action, "verify_login",
        lambda s: WebTaskResult("Could not finish: still on the login page.", failed=True),
    )
    sent = []
    monkeypatch.setattr(messaging, "send_on_channel", lambda *a, **k: sent.append(a))

    messaging.process_inbound_button(
        "+15550001111", f"{messaging.CONFIRM_LOGIN_PREFIX}{token}", "meta_whatsapp"
    )

    assert len(sent) == 1
    assert "Couldn't confirm" in sent[0][1]
    refreshed = db.get(WebActionSession, session.id)
    assert refreshed.status == "failed"
    refreshed_user = db.get(User, user.id)
    assert refreshed_user.swiggy_context_id is None


def test_process_inbound_without_an_awaiting_otp_session_uses_the_normal_agent_loop(monkeypatch, db, user):
    user.phone = "+15550001111"
    db.commit()

    monkeypatch.setattr(messaging, "SessionLocal", lambda: db)
    monkeypatch.setattr(messaging, "handle_message", lambda *a, **k: "a normal reply")
    sent = []
    monkeypatch.setattr(messaging, "send_on_channel", lambda *a, **k: sent.append(a))

    messaging.process_inbound("+15550001111", "what's on my calendar?", "meta_whatsapp")

    assert sent == [("+15550001111", "a normal reply", "meta_whatsapp")]


def test_process_inbound_button_rejects_an_expired_or_unknown_token(monkeypatch, db, user):
    user.phone = "+15550001111"
    db.commit()

    monkeypatch.setattr(messaging, "SessionLocal", lambda: db)
    sent = []
    monkeypatch.setattr(messaging, "send_on_channel", lambda *a, **k: sent.append(a))

    messaging.process_inbound_button(
        "+15550001111", f"{messaging.CONFIRM_PAY_PREFIX}bogus", "meta_whatsapp"
    )

    assert len(sent) == 1
    assert "no longer waiting" in sent[0][1]


def test_process_inbound_button_rejects_a_session_belonging_to_a_different_user(monkeypatch, db, user):
    from app.models import User
    from app.web_action_sessions import create_pending_session

    other = User(phone="+19998887777", email="other@example.com")
    db.add(other)
    db.commit()
    user.phone = "+15550001111"
    db.commit()
    _, token = create_pending_session(db, other.id, task="order pad thai")

    monkeypatch.setattr(messaging, "SessionLocal", lambda: db)
    sent = []
    monkeypatch.setattr(messaging, "send_on_channel", lambda *a, **k: sent.append(a))

    messaging.process_inbound_button(
        "+15550001111", f"{messaging.CONFIRM_PAY_PREFIX}{token}", "meta_whatsapp"
    )

    assert len(sent) == 1
    assert "no longer waiting" in sent[0][1]


def test_process_status_update_records_delivery_status_on_the_matching_reminder(monkeypatch, db, user):
    from app.models import Reminder

    reminder = Reminder(user_id=user.id, message="Call mom", due_at=NOW, wamid="wamid.ABC123")
    db.add(reminder)
    db.commit()

    monkeypatch.setattr(messaging, "SessionLocal", lambda: db)
    messaging.process_status_update("wamid.ABC123", "delivered")

    updated = db.get(Reminder, reminder.id)
    assert updated.delivery_status == "delivered"
    assert updated.delivery_status_at is not None


def test_process_status_update_is_a_noop_for_an_untracked_wamid(monkeypatch, db):
    monkeypatch.setattr(messaging, "SessionLocal", lambda: db)
    messaging.process_status_update("wamid.unknown", "read")  # must not raise
