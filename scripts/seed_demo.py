"""Seed the synthetic timeline for the owner user.

    python -m scripts.seed_demo

Set CONTEXT_SOURCE=synthetic in .env so drafts stay local.
"""

from __future__ import annotations

from sqlalchemy import delete

from app import models  # noqa: F401 - register mappers
from app.context.scenarios import demo_items
from app.db import Base, SessionLocal, engine
from app.models import TimelineItem
from app.users import get_or_create_owner


def main() -> None:
    Base.metadata.create_all(bind=engine)
    db = SessionLocal()
    try:
        user = get_or_create_owner(db)
        db.execute(
            delete(TimelineItem).where(
                TimelineItem.user_id == user.id, TimelineItem.source == "seed"
            )
        )
        items = demo_items()
        for it in items:
            db.add(TimelineItem(user_id=user.id, **it))
        db.commit()
        emails = sum(1 for i in items if i["kind"] == "email")
        events = sum(1 for i in items if i["kind"] == "event")
        print(f"Seeded {emails} emails and {events} events for {user.phone or '(OWNER_PHONE unset)'}.")
    finally:
        db.close()


if __name__ == "__main__":
    main()
