"""One-off migration for the account/auth layer, run once against production Postgres
before deploying the new code (there's no Alembic yet - see app/main.py's create_all
comment). Idempotent: safe to run more than once.

    python -m scripts.migrate_auth_tables

The new `user_sessions` table itself doesn't need anything here - Base.metadata.create_all()
on boot creates missing tables just fine; it just can't ALTER existing ones, which is what
this script is for.
"""

from __future__ import annotations

from sqlalchemy import text

from app.db import engine

STATEMENTS = [
    "ALTER TABLE users ADD COLUMN IF NOT EXISTS google_sub VARCHAR(255)",
    "ALTER TABLE users ALTER COLUMN phone DROP NOT NULL",
    "CREATE UNIQUE INDEX IF NOT EXISTS ix_users_google_sub ON users (google_sub)",
    "CREATE INDEX IF NOT EXISTS ix_users_email ON users (email)",
]


def main() -> None:
    with engine.begin() as conn:
        for stmt in STATEMENTS:
            print(f"-> {stmt}")
            conn.execute(text(stmt))
    print("done")


if __name__ == "__main__":
    main()
