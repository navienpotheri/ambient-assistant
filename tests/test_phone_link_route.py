from __future__ import annotations

from app.phone_link import create_link_token
from app.routes.phone_link import link_phone_page


class FakeRequest:
    def __init__(self, cookies: dict | None = None):
        self.cookies = cookies or {}


def test_link_phone_page_shows_expired_for_bad_token(monkeypatch, db):
    monkeypatch.setattr("app.routes.phone_link.SessionLocal", lambda: db)

    resp = link_phone_page(FakeRequest(), token="bogus")

    assert "expired" in resp.body.decode().lower()


def test_link_phone_page_prompts_sign_in_when_signed_out(monkeypatch, db):
    monkeypatch.setattr("app.routes.phone_link.SessionLocal", lambda: db)
    token = create_link_token(db, "+19998887777", "sms")

    resp = link_phone_page(FakeRequest(), token=token)

    body = resp.body.decode()
    assert "Sign in with Google" in body
    assert "+19998887777" in body


def test_link_phone_page_shows_confirm_when_signed_in(monkeypatch, db, user):
    from app import auth

    monkeypatch.setattr("app.routes.phone_link.SessionLocal", lambda: db)
    session_token = auth.create_session(db, user)
    token = create_link_token(db, "+19998887777", "sms")

    resp = link_phone_page(FakeRequest({auth.SESSION_COOKIE_NAME: session_token}), token=token)

    body = resp.body.decode()
    assert "Connect" in body
    assert "+19998887777" in body
    assert "Sign in with Google" not in body
