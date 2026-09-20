"""Run one proactivity sweep for every registered user.

    python -m scripts.run_sweep [--dry-run] [--at 2026-09-17T08:30]

Wire it to cron (e.g. every 15 min) for the real thing.
"""

from __future__ import annotations

import argparse
from datetime import datetime, timezone

import sentry_sdk

from app import models  # noqa: F401
from app.db import Base, SessionLocal, engine
from app.proactivity import run_sweep
from app.proactivity.engine import check_due_reminders
from app.sentry import init_sentry
from app.users import all_users


def _sweep_one(db, user, *, now, dry_run: bool) -> None:
    result = run_sweep(db, user.id, now=now, send=not dry_run)

    # Reminders don't depend on the timeline, so check them even if the sweep itself
    # was skipped (e.g. an empty timeline).
    reminders = check_due_reminders(db, user.id, now=now, send=not dry_run)
    print(f"REMINDERS DUE ({len(reminders)}){' [dry run]' if dry_run else ''}:")
    for m in reminders:
        print(f"  - {m}")

    if result.skipped:
        print(f"\nsweep skipped: {result.skipped}")
        return
    print(f"\n{len(result.candidates)} candidate(s) at {result.now:%Y-%m-%d %H:%M %Z}\n")
    print(f"NUDGES ({len(result.nudges)}){' [dry run]' if dry_run else ''}:")
    for m in result.nudges:
        print(f"  - {m}")
    print(f"\nHELD FOR DIGEST ({len(result.digest_items)}):")
    for m in result.digest_items:
        print(f"  - {m}")


def main() -> None:
    init_sentry()
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true", help="detect and decide, but don't send")
    ap.add_argument("--at", help="ISO timestamp to treat as 'now' (for testing meeting prep)")
    args = ap.parse_args()

    now = None
    if args.at:
        now = datetime.fromisoformat(args.at)
        if now.tzinfo is None:
            now = now.replace(tzinfo=timezone.utc)

    Base.metadata.create_all(bind=engine)
    db = SessionLocal()
    try:
        users = all_users(db)
        for user in users:
            print(f"=== user {user.id} ({user.phone or user.email or 'no contact'}) ===")
            try:
                _sweep_one(db, user, now=now, dry_run=args.dry_run)
            except Exception:
                # One user's failure (e.g. a stale OAuth token) must not stop the sweep
                # from reaching everyone else.
                sentry_sdk.capture_exception()
                print("  ERROR sweeping this user (see Sentry)")
            print()
    finally:
        db.close()


if __name__ == "__main__":
    main()
