"""One-off migration adding `users.address` (there's no Alembic yet - see
app/main.py's create_all comment, which creates missing tables but can't ALTER
existing ones). Idempotent: safe to run more than once.

    python -m scripts.migrate_user_address
"""

from __future__ import annotations

from sqlalchemy import text

from app.db import engine

STATEMENTS = [
    "ALTER TABLE users ADD COLUMN IF NOT EXISTS address TEXT",
]


def main() -> None:
    with engine.begin() as conn:
        for stmt in STATEMENTS:
            print(f"-> {stmt}")
            conn.execute(text(stmt))
    print("done")


if __name__ == "__main__":
    main()
