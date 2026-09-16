"""One-off migration for the Swiggy login handoff (there's no Alembic yet - see
app/main.py's create_all comment, which creates missing tables but can't ALTER existing
ones). Idempotent: safe to run more than once.

    python -m scripts.migrate_swiggy_login
"""

from __future__ import annotations

from sqlalchemy import text

from app.db import engine

STATEMENTS = [
    "ALTER TABLE users ADD COLUMN IF NOT EXISTS swiggy_context_id VARCHAR(128)",
    "ALTER TABLE web_action_sessions ADD COLUMN IF NOT EXISTS kind VARCHAR(24) DEFAULT 'cart_review'",
]


def main() -> None:
    with engine.begin() as conn:
        for stmt in STATEMENTS:
            print(f"-> {stmt}")
            conn.execute(text(stmt))
    print("done")


if __name__ == "__main__":
    main()
