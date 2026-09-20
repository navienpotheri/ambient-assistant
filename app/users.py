from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import settings
from app.models import User


def get_or_create_owner(db: Session) -> User:
    """The single Phase 0 user, keyed by OWNER_PHONE."""
    user = db.scalar(select(User).where(User.phone == settings.owner_phone))
    if user is None:
        user = User(phone=settings.owner_phone, email=settings.owner_email or None)
        db.add(user)
        db.commit()
    return user


def user_for_phone(db: Session, phone: str) -> User | None:
    return db.scalar(select(User).where(User.phone == phone))


def all_users(db: Session) -> list[User]:
    """Every registered user - the cron scripts run per-user work across all of them."""
    return list(db.scalars(select(User)).all())
