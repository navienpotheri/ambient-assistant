from __future__ import annotations

from datetime import datetime, timedelta, timezone

from app import phone_link
from app.models import User


def test_create_and_get_link_token_round_trips(db):
    token = phone_link.create_link_token(db, "+19998887777", "sms")

    found = phone_link.get_link_token(db, token)

    assert found is not None
    assert found.phone == "+19998887777"
    assert found.channel == "sms"


def test_get_link_token_returns_none_for_garbage(db):
    assert phone_link.get_link_token(db, "not-a-real-token") is None


def test_get_link_token_returns_none_once_expired(db):
    from app.models import PhoneLinkToken

    token = phone_link.create_link_token(db, "+19998887777", "sms")
    row = db.query(PhoneLinkToken).filter(PhoneLinkToken.phone == "+19998887777").one()
    row.expires_at = datetime.now(timezone.utc) - timedelta(minutes=1)
    db.commit()

    assert phone_link.get_link_token(db, token) is None


def test_link_phone_to_user_sets_phone_and_consumes_token(db, user):
    user.phone = None
    db.commit()
    token = phone_link.create_link_token(db, "+19998887777", "whatsapp")

    phone, error = phone_link.link_phone_to_user(db, user, token)

    assert phone == "+19998887777"
    assert error is None
    db.refresh(user)
    assert user.phone == "+19998887777"
    # a second use of the same raw token fails - it's already consumed
    phone2, error2 = phone_link.link_phone_to_user(db, user, token)
    assert phone2 is None
    assert error2 == "expired"


def test_link_phone_to_user_rejects_unknown_token(db, user):
    phone, error = phone_link.link_phone_to_user(db, user, "bogus")
    assert phone is None
    assert error == "expired"


def test_link_phone_to_user_refuses_to_steal_another_users_number(db, user):
    other = User(phone="+19998887777", email="other@example.com")
    db.add(other)
    db.commit()
    token = phone_link.create_link_token(db, "+19998887777", "sms")

    phone, error = phone_link.link_phone_to_user(db, user, token)

    assert phone is None
    assert error == "conflict"
    db.refresh(user)
    assert user.phone != "+19998887777"


def test_link_phone_to_user_is_idempotent_for_the_same_user(db, user):
    user.phone = "+19998887777"
    db.commit()
    token = phone_link.create_link_token(db, "+19998887777", "sms")

    phone, error = phone_link.link_phone_to_user(db, user, token)

    assert phone == "+19998887777"
    assert error is None
