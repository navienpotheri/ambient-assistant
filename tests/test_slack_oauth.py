from __future__ import annotations

import pytest
from fastapi import HTTPException

from app.models import SlackInstall
from app.routes import slack_oauth


def test_start_redirects_to_slacks_authorize_url(monkeypatch, user):
    monkeypatch.setattr(slack_oauth.settings, "slack_client_id", "cid")
    monkeypatch.setattr(slack_oauth.settings, "slack_redirect_uri", "https://x/oauth/slack/callback")

    resp = slack_oauth.start(user)

    assert resp.status_code == 307
    assert resp.headers["location"].startswith(slack_oauth.slack.OAUTH_AUTHORIZE_URL)
    assert "client_id=cid" in resp.headers["location"]


def test_start_requires_slack_client_id_configured(user):
    with pytest.raises(HTTPException) as exc:
        slack_oauth.start(user)
    assert exc.value.status_code == 500


def test_callback_creates_a_new_install(db, user, monkeypatch):
    monkeypatch.setattr(
        slack_oauth.slack, "exchange_code",
        lambda code: {
            "ok": True,
            "access_token": "xoxb-new",
            "team": {"id": "T1", "name": "Acme"},
            "bot_user_id": "B1",
            "authed_user": {"id": "U1"},
            "scope": "im:history,im:read,chat:write",
        },
    )

    resp = slack_oauth.callback(code="abc", error=None, user=user, db=db)

    assert resp.status_code == 303
    install = db.query(SlackInstall).one()
    assert install.user_id == user.id
    assert install.team_id == "T1"
    assert install.team_name == "Acme"
    assert install.bot_token == "xoxb-new"


def test_callback_is_idempotent_for_the_same_user_reconnecting(db, user, monkeypatch):
    db.add(SlackInstall(user_id=user.id, team_id="T1", team_name="Old Name", bot_token="xoxb-old"))
    db.commit()

    monkeypatch.setattr(
        slack_oauth.slack, "exchange_code",
        lambda code: {
            "ok": True, "access_token": "xoxb-refreshed",
            "team": {"id": "T1", "name": "Acme"}, "bot_user_id": "B1",
            "authed_user": {"id": "U1"}, "scope": "im:history",
        },
    )

    slack_oauth.callback(code="abc", error=None, user=user, db=db)

    installs = db.query(SlackInstall).all()
    assert len(installs) == 1
    assert installs[0].bot_token == "xoxb-refreshed"


def test_callback_refuses_to_reassign_a_workspace_owned_by_another_user(db, user, monkeypatch):
    db.add(SlackInstall(user_id=999, team_id="T1", bot_token="xoxb-old"))  # some other user
    db.commit()

    monkeypatch.setattr(
        slack_oauth.slack, "exchange_code",
        lambda code: {
            "ok": True, "access_token": "xoxb-new",
            "team": {"id": "T1", "name": "Acme"}, "bot_user_id": "B1",
            "authed_user": {"id": "U1"}, "scope": "im:history",
        },
    )

    with pytest.raises(HTTPException) as exc:
        slack_oauth.callback(code="abc", error=None, user=user, db=db)
    assert exc.value.status_code == 409
    assert db.query(SlackInstall).one().bot_token == "xoxb-old"  # untouched


def test_callback_surfaces_a_slack_error(db, user, monkeypatch):
    monkeypatch.setattr(
        slack_oauth.slack, "exchange_code",
        lambda code: {"ok": False, "error": "invalid_code"},
    )

    with pytest.raises(HTTPException) as exc:
        slack_oauth.callback(code="bad", error=None, user=user, db=db)
    assert exc.value.status_code == 400
