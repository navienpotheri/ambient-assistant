from __future__ import annotations

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from app import models  # noqa: F401  - register mappers
from app.config import settings
from app.db import Base
from app.models import User


@pytest.fixture(autouse=True)
def _no_real_sends(monkeypatch):
    """Never let a test hit a real Twilio/Meta API, even if the dev's own .env has live creds."""
    for attr in (
        "twilio_account_sid",
        "twilio_auth_token",
        "twilio_from_number",
        "whatsapp_from",
        "meta_whatsapp_token",
        "meta_whatsapp_phone_number_id",
    ):
        monkeypatch.setattr(settings, attr, "", raising=False)


@pytest.fixture()
def db() -> Session:
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)
    TestSession = sessionmaker(bind=engine, expire_on_commit=False)
    session = TestSession()
    try:
        yield session
    finally:
        session.close()


@pytest.fixture()
def user(db: Session) -> User:
    u = User(phone="+15550001111", email="you@example.com")
    db.add(u)
    db.commit()
    return u
