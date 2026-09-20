"""Poll every connected Google account, across every registered user, into the timeline,
and (re)register push channels.

    python -m scripts.sync_google                 # sync + renew watches
    python -m scripts.sync_google --no-watches    # sync only

Wire to cron every ~10-15 min. Backfill happens automatically on an account's first run.
"""

from __future__ import annotations

import argparse

import sentry_sdk

from app import models  # noqa: F401
from app.db import Base, SessionLocal, engine
from app.ingest.run import sync_user
from app.sentry import init_sentry
from app.users import all_users


def main() -> None:
    init_sentry()
    ap = argparse.ArgumentParser()
    ap.add_argument("--no-watches", action="store_true", help="don't register/renew push channels")
    args = ap.parse_args()

    Base.metadata.create_all(bind=engine)
    db = SessionLocal()
    try:
        any_accounts = False
        for user in all_users(db):
            try:
                results = sync_user(db, user.id, register_watches=not args.no_watches)
            except Exception:
                sentry_sdk.capture_exception()
                print(f"user {user.id}: ERROR (see Sentry)")
                continue
            if not results:
                continue
            any_accounts = True
            for account, r in results.items():
                if r.get("error"):
                    print(f"user {user.id} {account}: ERROR (see logs)")
                else:
                    print(f"user {user.id} {account}: {r['gmail']} message(s), {r['calendar']} event(s)")
        if not any_accounts:
            print("No Google accounts connected. Visit /oauth/google/start.")
    finally:
        db.close()


if __name__ == "__main__":
    main()
