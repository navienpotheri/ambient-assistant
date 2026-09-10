"""Seed the synthetic inbox + calendar for the owner user.

    python -m scripts.seed_demo

Set CONTEXT_SOURCE=synthetic in .env so the agent reads this instead of Google.
"""

from __future__ import annotations

from app import models  # noqa: F401 - register mappers
from app.context.scenarios import demo_scenario
from app.db import Base, SessionLocal, engine
from app.models import SyntheticEmail, SyntheticEvent
from app.users import get_or_create_owner


def main() -> None:
    Base.metadata.create_all(bind=engine)
    db = SessionLocal()
    try:
        user = get_or_create_owner(db)
        db.query(SyntheticEmail).filter(SyntheticEmail.user_id == user.id).delete()
        db.query(SyntheticEvent).filter(SyntheticEvent.user_id == user.id).delete()

        data = demo_scenario()
        for email in data["emails"]:
            db.add(SyntheticEmail(user_id=user.id, **email))
        for event in data["events"]:
            db.add(SyntheticEvent(user_id=user.id, **event))
        db.commit()

        print(
            f"Seeded {len(data['emails'])} emails and {len(data['events'])} events "
            f"for {user.phone or '(OWNER_PHONE unset)'}."
        )
    finally:
        db.close()


if __name__ == "__main__":
    main()
