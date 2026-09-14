from __future__ import annotations

import asyncio

from app.routes import voice


class FakeRequest:
    def __init__(self, form: dict, headers: dict | None = None):
        self._form = form
        self.headers = headers or {}

    async def form(self):
        return self._form


def test_incoming_rejects_bad_signature(monkeypatch):
    monkeypatch.setattr(voice, "valid_signature", lambda *a, **k: False)
    req = FakeRequest({"From": "+15550001111"})

    resp = asyncio.run(voice.voice_incoming(req))

    assert resp.status_code == 403


def test_incoming_rejects_unknown_caller(monkeypatch, db):
    monkeypatch.setattr(voice, "valid_signature", lambda *a, **k: True)
    monkeypatch.setattr(voice, "SessionLocal", lambda: db)
    monkeypatch.setattr(voice.settings, "owner_phone", "+15550001111")
    req = FakeRequest({"From": "+19998887777"})

    resp = asyncio.run(voice.voice_incoming(req))

    assert b"isn't available to you" in resp.body


def test_incoming_greets_owner(monkeypatch, db):
    monkeypatch.setattr(voice, "valid_signature", lambda *a, **k: True)
    monkeypatch.setattr(voice, "SessionLocal", lambda: db)
    monkeypatch.setattr(voice.settings, "owner_phone", "+15550001111")
    monkeypatch.setattr(voice.settings, "assistant_name", "Nova")
    req = FakeRequest({"From": "+15550001111"})

    resp = asyncio.run(voice.voice_incoming(req))

    assert b"<Gather" in resp.body
    assert b"Nova" in resp.body


def test_gather_reprompts_on_empty_speech(monkeypatch):
    monkeypatch.setattr(voice, "valid_signature", lambda *a, **k: True)
    req = FakeRequest({"SpeechResult": "   "})

    resp = asyncio.run(voice.voice_gather(req))

    assert b"didn" in resp.body  # "didn't catch that"


def test_gather_runs_agent_and_speaks_reply(monkeypatch, db):
    monkeypatch.setattr(voice, "valid_signature", lambda *a, **k: True)
    monkeypatch.setattr(voice, "SessionLocal", lambda: db)
    monkeypatch.setattr(voice.settings, "owner_phone", "+15550001111")
    monkeypatch.setattr(voice, "handle_message", lambda db, user_id, text: f"you said {text}")
    req = FakeRequest({"SpeechResult": "whats on my calendar"})

    resp = asyncio.run(voice.voice_gather(req))

    assert b"you said whats on my calendar" in resp.body


def test_gather_handles_agent_failure_gracefully(monkeypatch, db):
    monkeypatch.setattr(voice, "valid_signature", lambda *a, **k: True)
    monkeypatch.setattr(voice, "SessionLocal", lambda: db)
    monkeypatch.setattr(voice.settings, "owner_phone", "+15550001111")

    def _boom(*a, **k):
        raise RuntimeError("agent exploded")

    monkeypatch.setattr(voice, "handle_message", _boom)
    req = FakeRequest({"SpeechResult": "hello"})

    resp = asyncio.run(voice.voice_gather(req))

    assert b"went wrong" in resp.body
