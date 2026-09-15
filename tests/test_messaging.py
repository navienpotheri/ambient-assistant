from __future__ import annotations

import asyncio

from starlette.background import BackgroundTasks

from app import messaging
from app.integrations import twilio_client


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
