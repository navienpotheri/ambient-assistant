from __future__ import annotations

from starlette.background import BackgroundTasks

from app import auth
from app.models import OAuthAccount, UserSession
from app.routes import oauth


class _FakeUrl:
    def __init__(self, query: str = "code=abc&state=xyz"):
        self.query = query


class _FakeRequest:
    def __init__(self, cookies: dict | None = None, query_params: dict | None = None):
        self.cookies = cookies or {}
        self.query_params = query_params or {"state": "xyz"}
        self.url = _FakeUrl()


class _FakeCreds:
    def __init__(self, id_token_value="fake-id-token"):
        self.token = "access-token"
        self.refresh_token = "refresh-token"
        self.expiry = None
        self.scopes = ["openid", "email"]
        self.id_token = id_token_value


class _FakeFlow:
    def __init__(self, creds):
        self.credentials = creds

    def fetch_token(self, authorization_response):
        pass


def _patch_flow(monkeypatch, creds):
    monkeypatch.setattr(oauth, "build_flow", lambda: _FakeFlow(creds))
    monkeypatch.setattr(oauth, "_pop_verifier", lambda state: None)


def test_login_mode_creates_a_new_user_and_session_cookie(monkeypatch, db):
    _patch_flow(monkeypatch, _FakeCreds())
    monkeypatch.setattr(
        oauth.id_token, "verify_oauth2_token",
        lambda *a, **k: {"email": "new@example.com", "sub": "sub-1"},
    )

    req = _FakeRequest()
    resp = oauth.callback(req, BackgroundTasks(), db)

    assert resp.status_code == 303
    assert resp.headers["location"] == "/app"
    set_cookie_header = resp.headers.get("set-cookie", "")
    assert auth.SESSION_COOKIE_NAME in set_cookie_header

    account = db.query(OAuthAccount).filter(OAuthAccount.account_email == "new@example.com").one()
    assert account.user.google_sub == "sub-1"
    assert db.query(UserSession).count() == 1


def test_connect_mode_attaches_a_second_account_without_a_new_session(monkeypatch, db, user):
    token = auth.create_session(db, user)
    _patch_flow(monkeypatch, _FakeCreds())
    monkeypatch.setattr(
        oauth.id_token, "verify_oauth2_token",
        lambda *a, **k: {"email": "second@example.com", "sub": "irrelevant-in-connect-mode"},
    )

    req = _FakeRequest(cookies={auth.SESSION_COOKIE_NAME: token})
    resp = oauth.callback(req, BackgroundTasks(), db)

    assert resp.status_code == 303
    assert "set-cookie" not in {k.lower() for k in resp.headers.keys()}
    account = db.query(OAuthAccount).filter(OAuthAccount.account_email == "second@example.com").one()
    assert account.user_id == user.id
    assert db.query(UserSession).count() == 1  # no new session issued


def test_login_mode_with_a_pending_phone_links_it_and_redirects_to_welcome(monkeypatch, db):
    monkeypatch.setattr(oauth, "build_flow", lambda: _FakeFlow(_FakeCreds()))
    monkeypatch.setattr(oauth, "_pop_verifier", lambda state: None)
    monkeypatch.setattr(
        oauth.id_token, "verify_oauth2_token",
        lambda *a, **k: {"email": "fresh@example.com", "sub": "sub-fresh"},
    )

    req = _FakeRequest(cookies={oauth._PENDING_PHONE_COOKIE: "+919876543210"})
    resp = oauth.callback(req, BackgroundTasks(), db)

    assert resp.headers["location"] == "/welcome"
    account = db.query(OAuthAccount).filter(OAuthAccount.account_email == "fresh@example.com").one()
    assert account.user.phone == "+919876543210"
    # The pending-phone cookie is single-use - cleared once consumed either way.
    assert f"{oauth._PENDING_PHONE_COOKIE}=\"\"" in resp.headers.get("set-cookie", "")


def test_login_mode_does_not_reassign_a_phone_already_linked_to_someone_else(monkeypatch, db, user):
    user.phone = "+919876543210"
    db.commit()

    monkeypatch.setattr(oauth, "build_flow", lambda: _FakeFlow(_FakeCreds()))
    monkeypatch.setattr(oauth, "_pop_verifier", lambda state: None)
    monkeypatch.setattr(
        oauth.id_token, "verify_oauth2_token",
        lambda *a, **k: {"email": "someoneelse@example.com", "sub": "sub-other"},
    )

    req = _FakeRequest(cookies={oauth._PENDING_PHONE_COOKIE: "+919876543210"})
    resp = oauth.callback(req, BackgroundTasks(), db)

    assert resp.headers["location"] == "/app"
    account = db.query(OAuthAccount).filter(OAuthAccount.account_email == "someoneelse@example.com").one()
    assert account.user.phone is None


def test_login_mode_with_no_pending_phone_cookie_goes_straight_to_app(monkeypatch, db):
    _patch_flow(monkeypatch, _FakeCreds())
    monkeypatch.setattr(
        oauth.id_token, "verify_oauth2_token",
        lambda *a, **k: {"email": "nocookie@example.com", "sub": "sub-nocookie"},
    )

    req = _FakeRequest()
    resp = oauth.callback(req, BackgroundTasks(), db)

    assert resp.headers["location"] == "/app"
    account = db.query(OAuthAccount).filter(OAuthAccount.account_email == "nocookie@example.com").one()
    assert account.user.phone is None


class _FakeAuthFlow:
    code_verifier = "verifier-1"

    def authorization_url(self, **kwargs):
        return "https://accounts.google.com/x", "state-1"


def test_start_sets_a_pending_phone_cookie_when_a_phone_is_given(monkeypatch):
    monkeypatch.setattr(oauth.settings, "google_client_id", "fake-client-id")
    monkeypatch.setattr(oauth, "build_flow", lambda: _FakeAuthFlow())

    resp = oauth.start(phone="+91 98765 43210")

    assert resp.status_code in (302, 307)
    assert f"{oauth._PENDING_PHONE_COOKIE}=+919876543210" in resp.headers.get("set-cookie", "")


def test_start_sets_no_cookie_when_no_phone_given(monkeypatch):
    monkeypatch.setattr(oauth.settings, "google_client_id", "fake-client-id")
    monkeypatch.setattr(oauth, "build_flow", lambda: _FakeAuthFlow())

    resp = oauth.start(phone="")

    assert oauth._PENDING_PHONE_COOKIE not in resp.headers.get("set-cookie", "")


def test_normalize_phone_strips_formatting_and_rejects_too_short():
    assert oauth._normalize_phone("+91 98765 43210") == "+919876543210"
    assert oauth._normalize_phone("919876543210") == "+919876543210"
    assert oauth._normalize_phone("12345") is None


def test_login_mode_rejects_when_identity_cannot_be_verified(monkeypatch, db):
    _patch_flow(monkeypatch, _FakeCreds())

    def _raise(*a, **k):
        raise ValueError("bad id_token")

    monkeypatch.setattr(oauth.id_token, "verify_oauth2_token", _raise)

    req = _FakeRequest()
    try:
        oauth.callback(req, BackgroundTasks(), db)
        assert False, "expected an HTTPException"
    except Exception as exc:
        assert getattr(exc, "status_code", None) == 400

    assert db.query(UserSession).count() == 0
