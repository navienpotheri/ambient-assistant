from __future__ import annotations

from sqlalchemy.orm import Session

from app.context.base import (
    CalEvent,
    ContextNotConnected,
    ContextProvider,
    EmailHit,
    LocationView,
    OrderHit,
)
from app.context.provider import TimelineProvider

__all__ = [
    "CalEvent",
    "ContextNotConnected",
    "ContextProvider",
    "EmailHit",
    "LocationView",
    "OrderHit",
    "TimelineProvider",
    "get_context_provider",
]


def get_context_provider(db: Session, user_id: int) -> ContextProvider:
    return TimelineProvider(db, user_id)
