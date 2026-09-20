"""Compile held items into one digest message for every registered user.

    python -m scripts.send_digest [--dry-run]

Wire to cron for a morning send.
"""

from __future__ import annotations

import argparse

import sentry_sdk

from app import models  # noqa: F401
from app.db import Base, SessionLocal, engine
from app.proactivity import build_digest
from app.sentry import init_sentry
from app.users import all_users


def main() -> None:
    init_sentry()
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    Base.metadata.create_all(bind=engine)
    db = SessionLocal()
    try:
        for user in all_users(db):
            print(f"=== user {user.id} ({user.phone or user.email or 'no contact'}) ===")
            try:
                text = build_digest(db, user.id, send=not args.dry_run)
                print(text or "Nothing held for the digest.")
            except Exception:
                sentry_sdk.capture_exception()
                print("ERROR building digest for this user (see Sentry)")
    finally:
        db.close()


if __name__ == "__main__":
    main()
