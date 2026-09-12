from __future__ import annotations

import asyncio
import hashlib
import hmac
import time

from app.integrations import slack
from app.routes import slack as route


class FakeRequest:
    def __init__(self, headers: dict | None = None, json_body: dict | None = None, body: bytes = b""):
        self.headers = headers or {}
        self._json = json_body or {}
        self._body = body

    async def json(self):
        return self._json

    async def body(self):
        return self._body


def _sign(secret: str, timestamp: str, body: bytes) -> str:
    base = f"v0:{timestamp}:{body.decode()}".encode()
    return "v0=" + hmac.new(secret.encode(), base, hashlib.sha256).hexdigest()


def test_valid_signature_matches(monkeypatch):
    monkeypatch.setattr(slack.settings, "slack_signing_secret", "shhh")
    ts = str(int(time.time()))
    body = b'{"a":1}'
    sig = _sign("shhh", ts, body)
    assert slack.valid_signature(ts, body, sig) is True


def test_valid_signature_rejects_wrong_secret(monkeypatch):
    monkeypatch.setattr(slack.settings, "slack_signing_secret", "shhh")
    ts = str(int(time.time()))
    body = b'{"a":1}'
    sig = _sign("wrong", ts, body)
    assert slack.valid_signature(ts, body, sig) is False


def test_valid_signature_rejects_stale_timestamp(monkeypatch):
    monkeypatch.setattr(slack.settings, "slack_signing_secret", "shhh")
    ts = str(int(time.time()) - 600)
    body = b'{"a":1}'
    sig = _sign("shhh", ts, body)
    assert slack.valid_signature(ts, body, sig) is False


def test_parse_inbound_extracts_dm():
    payload = {
        "type": "event_callback",
        "event": {"type": "message", "channel_type": "im", "channel": "D123", "text": "hi"},
    }
    assert slack.parse_inbound(payload) == ("D123", "hi")


def test_parse_inbound_ignores_bot_messages():
    payload = {
        "type": "event_callback",
        "event": {
            "type": "message", "channel_type": "im", "channel": "D123", "text": "hi",
            "bot_id": "B1",
        },
    }
    assert slack.parse_inbound(payload) is None


def test_parse_inbound_ignores_non_im_channels():
    payload = {
        "type": "event_callback",
        "event": {"type": "message", "channel_type": "channel", "channel": "C1", "text": "hi"},
    }
    assert slack.parse_inbound(payload) is None


def test_parse_inbound_ignores_subtypes():
    payload = {
        "type": "event_callback",
        "event": {
            "type": "message", "channel_type": "im", "channel": "D123", "text": "hi",
            "subtype": "message_changed",
        },
    }
    assert slack.parse_inbound(payload) is None


def test_send_message_posts_to_slack_api(monkeypatch):
    captured = {}

    class FakeResp:
        def json(self):
            return {"ok": True}

    def fake_post(url, json, headers, timeout):
        captured.update(url=url, json=json, headers=headers)
        return FakeResp()

    monkeypatch.setattr(slack.httpx, "post", fake_post)
    monkeypatch.setattr(slack.settings, "slack_bot_token", "xoxb-test")

    slack.send_message("D123", "hello")

    assert captured["url"] == "https://slack.com/api/chat.postMessage"
    assert captured["json"] == {"channel": "D123", "text": "hello"}
    assert captured["headers"]["Authorization"] == "Bearer xoxb-test"


def test_inbound_route_handles_url_verification(monkeypatch):
    from starlette.background import BackgroundTasks

    monkeypatch.setattr(route.slack, "valid_signature", lambda *a, **k: True)
    req = FakeRequest(json_body={"type": "url_verification", "challenge": "xyz"})
    resp = asyncio.run(route.inbound(req, BackgroundTasks()))
    assert resp.body == b"xyz"


def test_inbound_route_rejects_bad_signature(monkeypatch):
    from starlette.background import BackgroundTasks

    monkeypatch.setattr(route.slack, "valid_signature", lambda *a, **k: False)
    req = FakeRequest(json_body={"type": "url_verification", "challenge": "xyz"})
    resp = asyncio.run(route.inbound(req, BackgroundTasks()))
    assert resp.status_code == 403


def test_inbound_route_schedules_agent(monkeypatch):
    from starlette.background import BackgroundTasks

    monkeypatch.setattr(route.slack, "valid_signature", lambda *a, **k: True)
    payload = {
        "type": "event_callback",
        "event": {"type": "message", "channel_type": "im", "channel": "D123", "text": "hi"},
    }
    req = FakeRequest(json_body=payload)
    bg = BackgroundTasks()
    resp = asyncio.run(route.inbound(req, bg))
    assert resp.status_code == 200
    assert len(bg.tasks) == 1
    assert bg.tasks[0].args == ("D123", "hi", "slack")
