from __future__ import annotations

import pytest
from fastapi import HTTPException

from app.routes import share


def test_rejects_missing_token(monkeypatch):
    monkeypatch.setattr(share.settings, "ingest_token", "secret123")
    with pytest.raises(HTTPException) as exc:
        share.share_location_page(token="")
    assert exc.value.status_code == 403


def test_rejects_wrong_token(monkeypatch):
    monkeypatch.setattr(share.settings, "ingest_token", "secret123")
    with pytest.raises(HTTPException) as exc:
        share.share_location_page(token="nope")
    assert exc.value.status_code == 403


def test_rejects_when_ingest_token_unset(monkeypatch):
    monkeypatch.setattr(share.settings, "ingest_token", "")
    with pytest.raises(HTTPException):
        share.share_location_page(token="")


def test_serves_page_with_correct_token(monkeypatch):
    monkeypatch.setattr(share.settings, "ingest_token", "secret123")
    resp = share.share_location_page(token="secret123")
    assert resp.status_code == 200
    assert b"Share my location" in resp.body
    assert b"/ingest/location" in resp.body
