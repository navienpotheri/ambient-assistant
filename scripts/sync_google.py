"""Poll every connected Google account into the timeline, and (re)register push channels.

    python -m scripts.sync_google                 # sync + renew watches
    python -m scripts.sync_google --no-watches    # sync only

Wire to cron every ~10-15 min. Backfill happens automatically on an account's first run.
"""

from __future__ import annotations

import argparse

from app import models  # noqa: F401
from app.db import Base, SessionLocal, engine
from app.ingest.run import sync_user
from app.sentry import init_sentry
from app.users import get_or_create_owner


def main() -> None:
    init_sentry()
    ap = argparse.ArgumentParser()
    ap.add_argument("--no-watches", action="store_true", help="don't register/renew push channels")
    args = ap.parse_args()

    Base.metadata.create_all(bind=engine)
    db = SessionLocal()
    try:
        user = get_or_create_owner(db)
        results = sync_user(db, user.id, register_watches=not args.no_watches)
        if not results:
            print("No Google accounts connected. Visit /oauth/google/start.")
            return
        for account, r in results.items():
            if r.get("error"):
                print(f"{account}: ERROR (see logs)")
            else:
                print(f"{account}: {r['gmail']} message(s), {r['calendar']} event(s)")
    finally:
        db.close()


if __name__ == "__main__":
    main()
