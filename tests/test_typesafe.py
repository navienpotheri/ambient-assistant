from __future__ import annotations

from app.integrations import typesafe


class _FakeResp:
    def __init__(self, status_code, json_body):
        self.status_code = status_code
        self._json = json_body
        self.text = str(json_body)

    def json(self):
        return self._json


def test_evaluate_requires_an_api_key(monkeypatch):
    monkeypatch.setattr(typesafe.settings, "typesafe_api_key", "")

    try:
        typesafe.evaluate("state", {})
        assert False, "expected TypeSafeNotConfigured"
    except typesafe.TypeSafeNotConfigured:
        pass


def test_evaluate_posts_state_model_and_questions(monkeypatch):
    monkeypatch.setattr(typesafe.settings, "typesafe_api_key", "key123")
    captured = {}

    def fake_post(url, headers, json, timeout):
        captured.update(url=url, headers=headers, json=json)
        return _FakeResp(200, {"answers": {}})

    monkeypatch.setattr(typesafe.httpx, "post", fake_post)

    typesafe.evaluate("a food request", {"is_urgent": {"type": "noul", "instructions": "..."}})

    assert captured["url"] == "https://api.typesafe.ai/v1/systemone"
    assert captured["headers"]["Authorization"] == "Bearer key123"
    assert captured["json"]["state"] == "a food request"
    assert captured["json"]["model"] == "jev-latest"
    assert "is_urgent" in captured["json"]["questions"]


def test_evaluate_raises_on_a_failed_call(monkeypatch):
    monkeypatch.setattr(typesafe.settings, "typesafe_api_key", "key123")
    monkeypatch.setattr(typesafe.httpx, "post", lambda *a, **k: _FakeResp(500, {}))

    try:
        typesafe.evaluate("state", {})
        assert False, "expected TypeSafeCallFailed"
    except typesafe.TypeSafeCallFailed:
        pass


def test_is_actionable_food_order_true_for_a_specific_request(monkeypatch):
    monkeypatch.setattr(typesafe.settings, "typesafe_api_key", "key123")
    monkeypatch.setattr(
        typesafe.httpx, "post",
        lambda *a, **k: _FakeResp(200, {"answers": {"actionable": {"noul": 0.9}}}),
    )

    assert typesafe.is_actionable_food_order("order a masala dosa from Swiggy") is True


def test_is_actionable_food_order_false_for_a_vague_request(monkeypatch):
    monkeypatch.setattr(typesafe.settings, "typesafe_api_key", "key123")
    monkeypatch.setattr(
        typesafe.httpx, "post",
        lambda *a, **k: _FakeResp(200, {"answers": {"actionable": {"noul": 0.1}}}),
    )

    assert typesafe.is_actionable_food_order("order me some food") is False


def test_is_actionable_food_order_fails_open_when_not_configured(monkeypatch):
    monkeypatch.setattr(typesafe.settings, "typesafe_api_key", "")

    assert typesafe.is_actionable_food_order("order me some food") is None


def test_is_actionable_food_order_fails_open_on_a_call_failure(monkeypatch):
    monkeypatch.setattr(typesafe.settings, "typesafe_api_key", "key123")
    monkeypatch.setattr(typesafe.httpx, "post", lambda *a, **k: _FakeResp(500, {}))

    assert typesafe.is_actionable_food_order("order me some food") is None


def test_is_actionable_food_order_fails_open_on_a_malformed_response(monkeypatch):
    monkeypatch.setattr(typesafe.settings, "typesafe_api_key", "key123")
    monkeypatch.setattr(typesafe.httpx, "post", lambda *a, **k: _FakeResp(200, {"answers": {}}))

    assert typesafe.is_actionable_food_order("order me some food") is None
