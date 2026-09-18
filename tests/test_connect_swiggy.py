from __future__ import annotations

from app.routes import connect_swiggy
from app.web_action_sessions import create_pending_session


def test_serves_the_live_view_in_an_iframe_for_a_valid_login_session(monkeypatch, db, user):
    monkeypatch.setattr(connect_swiggy, "SessionLocal", lambda: db)
    _session, token = create_pending_session(
        db, user.id, task="connect Swiggy",
        live_view_url="https://www.browserbase.com/devtools-fullscreen-compiled/index.html?wss=x",
        kind="login",
    )

    resp = connect_swiggy.connect_swiggy_page(token=token)

    assert resp.status_code == 200
    assert b'src="https://www.browserbase.com/devtools-fullscreen-compiled/index.html?wss=x"' in resp.body


def test_rejects_an_unknown_or_expired_token(monkeypatch, db):
    monkeypatch.setattr(connect_swiggy, "SessionLocal", lambda: db)

    resp = connect_swiggy.connect_swiggy_page(token="bogus")

    assert resp.status_code == 404
    assert b"expired" in resp.body


def test_rejects_a_cart_review_token_not_meant_for_login(monkeypatch, db, user):
    monkeypatch.setattr(connect_swiggy, "SessionLocal", lambda: db)
    _session, token = create_pending_session(
        db, user.id, task="order pad thai", live_view_url="https://example.com/live", kind="cart_review"
    )

    resp = connect_swiggy.connect_swiggy_page(token=token)

    assert resp.status_code == 404
