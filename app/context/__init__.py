from __future__ import annotations

from sqlalchemy.orm import Session

from app.config import settings
from app.context.base import CalEvent, ContextNotConnected, ContextProvider, EmailHit
from app.context.google_provider import GoogleContextProvider
from app.context.synthetic_provider import SyntheticContextProvider

__all__ = [
    "CalEvent",
    "ContextNotConnected",
    "ContextProvider",
    "EmailHit",
    "get_context_provider",
]


def get_context_provider(db: Session, user_id: int) -> ContextProvider:
    if settings.context_source == "synthetic":
        return SyntheticContextProvider(db, user_id)
    return GoogleContextProvider(db, user_id)
