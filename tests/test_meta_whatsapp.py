from __future__ import annotations

import asyncio

from app.integrations import meta_whatsapp
from app.routes import meta_whatsapp as route


class FakeRequest:
    def __init__(self, query: dict | None = None, json_body: dict | None = None):
        self.query_params = query or {}
        self._json = json_body or {}

    async def json(self):
        return self._json


def test_verify_webhook_matches_token(monkeypatch):
    monkeypatch.setattr(meta_whatsapp.settings, "meta_whatsapp_verify_token", "secret123")
    assert meta_whatsapp.verify_webhook("subscribe", "secret123", "abc") == "abc"
    assert meta_whatsapp.verify_webhook("subscribe", "wrong", "abc") is None
    assert meta_whatsapp.verify_webhook("unsubscribe", "secret123", "abc") is None


def test_parse_inbound_extracts_text_message():
    payload = {
        "entry": [{
            "changes": [{
                "value": {
                    "messages": [{
                        "from": "919000000000",
                        "type": "text",
                        "text": {"body": "what's on my calendar?"},
                    }]
                }
            }]
        }]
    }
    assert meta_whatsapp.parse_inbound(payload) == ("+919000000000", "what's on my calendar?")


def test_parse_inbound_ignores_status_callbacks():
    payload = {"entry": [{"changes": [{"value": {"statuses": [{"status": "delivered"}]}}]}]}
    assert meta_whatsapp.parse_inbound(payload) is None


def test_extract_statuses_returns_the_statuses_list():
    payload = {"entry": [{"changes": [{"value": {"statuses": [
        {"status": "failed", "errors": [{"code": 131047, "title": "Re-engagement message"}]},
    ]}}]}]}
    assert meta_whatsapp.extract_statuses(payload) == [
        {"status": "failed", "errors": [{"code": 131047, "title": "Re-engagement message"}]}
    ]


def test_extract_statuses_empty_for_a_message_payload():
    payload = {
        "entry": [{"changes": [{"value": {"messages": [{"from": "1", "type": "text"}]}}]}]
    }
    assert meta_whatsapp.extract_statuses(payload) == []


def test_extract_statuses_empty_for_malformed_payload():
    assert meta_whatsapp.extract_statuses({}) == []
    assert meta_whatsapp.extract_statuses({"entry": []}) == []


def test_parse_inbound_ignores_non_text():
    payload = {
        "entry": [{"changes": [{"value": {"messages": [{"from": "1", "type": "image"}]}}]}]
    }
    assert meta_whatsapp.parse_inbound(payload) is None


def test_parse_inbound_malformed_payload_is_none():
    assert meta_whatsapp.parse_inbound({}) is None
    assert meta_whatsapp.parse_inbound({"entry": []}) is None


def test_parse_inbound_location_extracts_lat_lon():
    payload = {
        "entry": [{"changes": [{"value": {"messages": [{
            "from": "919000000000",
            "type": "location",
            "location": {"latitude": 37.7749, "longitude": -122.4194},
        }]}}]}]
    }
    assert meta_whatsapp.parse_inbound_location(payload) == ("+919000000000", 37.7749, -122.4194)


def test_parse_inbound_location_ignores_text():
    payload = {
        "entry": [{"changes": [{"value": {"messages": [
            {"from": "1", "type": "text", "text": {"body": "hi"}}
        ]}}]}]
    }
    assert meta_whatsapp.parse_inbound_location(payload) is None


def test_parse_inbound_text_ignores_location():
    payload = {
        "entry": [{"changes": [{"value": {"messages": [{
            "from": "1", "type": "location", "location": {"latitude": 1.0, "longitude": 2.0},
        }]}}]}]
    }
    assert meta_whatsapp.parse_inbound(payload) is None


def test_send_message_posts_to_graph_api(monkeypatch):
    captured = {}

    class FakeResp:
        status_code = 200
        text = ""

    def fake_post(url, json, headers, timeout):
        captured.update(url=url, json=json, headers=headers)
        return FakeResp()

    monkeypatch.setattr(meta_whatsapp.httpx, "post", fake_post)
    monkeypatch.setattr(meta_whatsapp.settings, "meta_whatsapp_token", "tok")
    monkeypatch.setattr(meta_whatsapp.settings, "meta_whatsapp_phone_number_id", "12345")

    meta_whatsapp.send_message("+919000000000", "hello there")

    assert captured["url"].endswith("12345/messages")
    assert captured["json"]["to"] == "919000000000"
    assert captured["json"]["text"]["body"] == "hello there"
    assert captured["headers"]["Authorization"] == "Bearer tok"


def test_parse_inbound_button_extracts_the_tapped_button_id():
    payload = {
        "entry": [{"changes": [{"value": {"messages": [{
            "from": "919000000000",
            "type": "interactive",
            "interactive": {
                "type": "button_reply",
                "button_reply": {"id": "confirm_pay:abc123", "title": "Confirm & Pay"},
            },
        }]}}]}]
    }
    assert meta_whatsapp.parse_inbound_button(payload) == ("+919000000000", "confirm_pay:abc123")


def test_parse_inbound_button_ignores_text_messages():
    payload = {
        "entry": [{"changes": [{"value": {"messages": [
            {"from": "1", "type": "text", "text": {"body": "hi"}}
        ]}}]}]
    }
    assert meta_whatsapp.parse_inbound_button(payload) is None


def test_parse_inbound_button_ignores_non_button_interactive():
    payload = {
        "entry": [{"changes": [{"value": {"messages": [{
            "from": "1", "type": "interactive", "interactive": {"type": "list_reply"},
        }]}}]}]
    }
    assert meta_whatsapp.parse_inbound_button(payload) is None


def test_send_button_message_posts_reply_buttons(monkeypatch):
    captured = {}

    class FakeResp:
        status_code = 200
        text = ""

    def fake_post(url, json, headers, timeout):
        captured.update(url=url, json=json, headers=headers)
        return FakeResp()

    monkeypatch.setattr(meta_whatsapp.httpx, "post", fake_post)
    monkeypatch.setattr(meta_whatsapp.settings, "meta_whatsapp_token", "tok")
    monkeypatch.setattr(meta_whatsapp.settings, "meta_whatsapp_phone_number_id", "12345")

    meta_whatsapp.send_button_message(
        "+919000000000", "Cart ready", [("confirm_pay:abc123", "Confirm & Pay")]
    )

    assert captured["json"]["interactive"]["type"] == "button"
    assert captured["json"]["interactive"]["body"]["text"] == "Cart ready"
    buttons = captured["json"]["interactive"]["action"]["buttons"]
    assert buttons == [{"type": "reply", "reply": {"id": "confirm_pay:abc123", "title": "Confirm & Pay"}}]


def test_send_button_message_rejects_more_than_three_buttons(monkeypatch):
    monkeypatch.setattr(meta_whatsapp.settings, "meta_whatsapp_token", "tok")
    monkeypatch.setattr(meta_whatsapp.settings, "meta_whatsapp_phone_number_id", "12345")
    buttons = [(f"id{i}", f"title{i}") for i in range(4)]
    try:
        meta_whatsapp.send_button_message("+1", "body", buttons)
        raise AssertionError("expected ValueError for 4 buttons")
    except ValueError:
        pass


def test_send_image_message_uploads_then_sends(monkeypatch):
    calls = []

    class FakeUploadResp:
        status_code = 200
        text = ""

        def json(self):
            return {"id": "media-123"}

    class FakeSendResp:
        status_code = 200
        text = ""

    def fake_post(url, headers, timeout, **kwargs):
        calls.append((url, kwargs))
        return FakeUploadResp() if "media" in url else FakeSendResp()

    monkeypatch.setattr(meta_whatsapp.httpx, "post", fake_post)
    monkeypatch.setattr(meta_whatsapp.settings, "meta_whatsapp_token", "tok")
    monkeypatch.setattr(meta_whatsapp.settings, "meta_whatsapp_phone_number_id", "12345")

    meta_whatsapp.send_image_message("+919000000000", b"fake-jpeg-bytes", caption="Your cart")

    assert len(calls) == 2
    upload_url, upload_kwargs = calls[0]
    assert upload_url.endswith("12345/media")
    assert upload_kwargs["files"]["file"][1] == b"fake-jpeg-bytes"
    send_url, send_kwargs = calls[1]
    assert send_url.endswith("12345/messages")
    assert send_kwargs["json"]["image"] == {"id": "media-123", "caption": "Your cart"}


def test_verify_route_echoes_challenge(monkeypatch):
    monkeypatch.setattr(meta_whatsapp.settings, "meta_whatsapp_verify_token", "tok123")
    req = FakeRequest(query={"hub.mode": "subscribe", "hub.verify_token": "tok123", "hub.challenge": "xyz"})
    resp = asyncio.run(route.verify(req))
    assert resp.status_code == 200
    assert resp.body == b"xyz"


def test_inbound_route_schedules_agent(monkeypatch):
    from starlette.background import BackgroundTasks

    payload = {
        "entry": [{"changes": [{"value": {"messages": [
            {"from": "919000000000", "type": "text", "text": {"body": "hi"}}
        ]}}]}]
    }
    req = FakeRequest(json_body=payload)
    bg = BackgroundTasks()
    resp = asyncio.run(route.inbound(req, bg))
    assert resp.status_code == 200
    assert len(bg.tasks) == 1
    assert bg.tasks[0].args == ("+919000000000", "hi", "meta_whatsapp")


def test_inbound_route_schedules_location(monkeypatch):
    from starlette.background import BackgroundTasks

    payload = {
        "entry": [{"changes": [{"value": {"messages": [{
            "from": "919000000000", "type": "location",
            "location": {"latitude": 37.7749, "longitude": -122.4194},
        }]}}]}]
    }
    req = FakeRequest(json_body=payload)
    bg = BackgroundTasks()
    resp = asyncio.run(route.inbound(req, bg))
    assert resp.status_code == 200
    assert len(bg.tasks) == 1
    assert bg.tasks[0].args == ("+919000000000", 37.7749, -122.4194, "meta_whatsapp")


def test_inbound_route_schedules_button_tap(monkeypatch):
    from starlette.background import BackgroundTasks

    payload = {
        "entry": [{"changes": [{"value": {"messages": [{
            "from": "919000000000",
            "type": "interactive",
            "interactive": {
                "type": "button_reply",
                "button_reply": {"id": "confirm_pay:abc123", "title": "Confirm & Pay"},
            },
        }]}}]}]
    }
    req = FakeRequest(json_body=payload)
    bg = BackgroundTasks()
    resp = asyncio.run(route.inbound(req, bg))
    assert resp.status_code == 200
    assert len(bg.tasks) == 1
    assert bg.tasks[0].args == ("+919000000000", "confirm_pay:abc123", "meta_whatsapp")


def test_inbound_route_logs_a_failed_status_and_schedules_nothing(monkeypatch, caplog):
    from starlette.background import BackgroundTasks

    payload = {"entry": [{"changes": [{"value": {"statuses": [
        {"status": "failed", "errors": [{"code": 131047, "title": "Re-engagement message"}]},
    ]}}]}]}
    req = FakeRequest(json_body=payload)
    bg = BackgroundTasks()
    with caplog.at_level("ERROR"):
        resp = asyncio.run(route.inbound(req, bg))

    assert resp.status_code == 200
    assert not bg.tasks
    assert "Re-engagement message" in caplog.text


def test_inbound_route_schedules_a_status_update_when_the_callback_has_a_wamid():
    from starlette.background import BackgroundTasks

    payload = {"entry": [{"changes": [{"value": {"statuses": [
        {"id": "wamid.ABC123", "status": "delivered"},
    ]}}]}]}
    req = FakeRequest(json_body=payload)
    bg = BackgroundTasks()
    resp = asyncio.run(route.inbound(req, bg))

    assert resp.status_code == 200
    assert len(bg.tasks) == 1
    assert bg.tasks[0].args == ("wamid.ABC123", "delivered")
