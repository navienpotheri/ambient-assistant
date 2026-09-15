from __future__ import annotations

from app.routes import web


def test_landing_page_shows_when_signed_out():
    resp = web.landing(user=None)
    body = resp.body.decode()
    assert "Sign in with Google" in body


def test_landing_page_gates_sign_in_behind_a_required_consent_checkbox():
    resp = web.landing(user=None)
    body = resp.body.decode()
    assert 'action="/oauth/google/start"' in body
    assert 'type="checkbox"' in body and "required" in body
    assert "/privacy" in body and "/terms" in body


def test_landing_page_redirects_signed_in_users_to_the_app(db, user):
    resp = web.landing(user=user)
    assert resp.status_code == 303
    assert resp.headers["location"] == "/app"
