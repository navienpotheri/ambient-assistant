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
