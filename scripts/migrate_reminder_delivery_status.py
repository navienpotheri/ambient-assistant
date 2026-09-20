"""One-off migration adding `reminders.wamid`/`delivery_status`/`delivery_status_at` (there's
no Alembic yet - see app/main.py's create_all comment, which creates missing tables but can't
ALTER existing ones). Idempotent: safe to run more than once.

    python -m scripts.migrate_reminder_delivery_status
"""

from __future__ import annotations

from sqlalchemy import text

from app.db import engine

STATEMENTS = [
    "ALTER TABLE reminders ADD COLUMN IF NOT EXISTS wamid VARCHAR(128)",
    "CREATE INDEX IF NOT EXISTS ix_reminders_wamid ON reminders (wamid)",
    "ALTER TABLE reminders ADD COLUMN IF NOT EXISTS delivery_status VARCHAR(16)",
    "ALTER TABLE reminders ADD COLUMN IF NOT EXISTS delivery_status_at TIMESTAMPTZ",
]


def main() -> None:
    with engine.begin() as conn:
        for stmt in STATEMENTS:
            print(f"-> {stmt}")
            conn.execute(text(stmt))
    print("done")


if __name__ == "__main__":
    main()
