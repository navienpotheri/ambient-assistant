"""Compile held items into one digest SMS. Wire to cron for a morning send.

    python -m scripts.send_digest [--dry-run]
"""

from __future__ import annotations

import argparse

from app import models  # noqa: F401
from app.db import Base, SessionLocal, engine
from app.proactivity import build_digest
from app.users import get_or_create_owner


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    Base.metadata.create_all(bind=engine)
    db = SessionLocal()
    try:
        user = get_or_create_owner(db)
        text = build_digest(db, user.id, send=not args.dry_run)
        print(text or "Nothing held for the digest.")
    finally:
        db.close()


if __name__ == "__main__":
    main()
