"""Manual Postgres backup - interim solution until upgrading to Railway's native PITR
(Postgres > Backups tab there is plan-gated; see the go-live punch list). Pure Python -
no pg_dump binary required, no new Railway service or volume. Writes one restorable
.sql file (CREATE TABLE + INSERT statements, in FK-safe order) and prunes old backups.

Usage - the target DB has no public endpoint, so tunnel to it first:

    railway connect Postgres --tunnel-only
    # prints a postgresql://... URL on 127.0.0.1:<port> - leave that terminal running

    python -m scripts.backup_db "postgresql://postgres:...@127.0.0.1:<port>/railway"

Restore target must be an empty database - this does not emit DROP TABLE statements,
so it will not overwrite an existing schema:

    psql "<fresh-db-url>" -f backups/caff2_20260915T120000Z.sql
"""

from __future__ import annotations

import sys
from datetime import datetime, timezone
from pathlib import Path

import psycopg
from psycopg import sql as pg_sql
from psycopg.types.json import Json as PgJson
from sqlalchemy import create_engine
from sqlalchemy.schema import CreateTable

from app import models  # noqa: F401 - register tables on Base.metadata
from app.db import Base

BACKUP_DIR = Path(__file__).resolve().parent.parent / "backups"
RETENTION_COUNT = 14  # keep the last N dumps, prune anything older


def dump(database_url: str, out_path: Path) -> int:
    """Write a full logical backup to `out_path`. Returns the row count written."""
    # SQLAlchemy engine is only used to compile CreateTable DDL for the postgres dialect -
    # force the psycopg (v3) driver so it doesn't need psycopg2 installed as well.
    sa_url = database_url.replace("postgresql://", "postgresql+psycopg://", 1)
    sa_engine = create_engine(sa_url)
    total_rows = 0

    with psycopg.connect(database_url) as conn, out_path.open("w", encoding="utf-8") as out:
        out.write(f"-- Caff2 backup - {datetime.now(timezone.utc).isoformat()}\n")
        out.write("-- Restore into an EMPTY database: psql <url> -f this-file.sql\n\n")

        for table in Base.metadata.sorted_tables:
            ddl = str(CreateTable(table).compile(sa_engine)).strip()
            out.write(ddl + ";\n\n")

        for table in Base.metadata.sorted_tables:
            with conn.cursor() as cur:
                cur.execute(f'SELECT * FROM "{table.name}"')  # noqa: S608 - table names are our own schema, not user input
                columns = [d.name for d in cur.description]
                col_list = ", ".join(f'"{c}"' for c in columns)
                for row in cur:
                    values = ", ".join(
                        pg_sql.Literal(PgJson(v) if isinstance(v, (dict, list)) else v).as_string(conn)
                        for v in row
                    )
                    out.write(
                        f'INSERT INTO "{table.name}" ({col_list}) VALUES ({values});\n'
                    )
                    total_rows += 1
            out.write("\n")

    sa_engine.dispose()
    return total_rows


def prune_old_backups() -> list[Path]:
    dumps = sorted(BACKUP_DIR.glob("caff2_*.sql"), key=lambda p: p.name)
    stale = dumps[:-RETENTION_COUNT] if len(dumps) > RETENTION_COUNT else []
    for p in stale:
        p.unlink()
    return stale


def main() -> None:
    if len(sys.argv) != 2:
        print(__doc__)
        raise SystemExit(1)
    database_url = sys.argv[1]

    BACKUP_DIR.mkdir(exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    out_path = BACKUP_DIR / f"caff2_{stamp}.sql"

    print(f"-> dumping to {out_path}")
    rows = dump(database_url, out_path)
    print(f"-> wrote {rows} rows across {len(Base.metadata.sorted_tables)} tables "
          f"({out_path.stat().st_size / 1024:.1f} KiB)")

    removed = prune_old_backups()
    if removed:
        print(f"-> pruned {len(removed)} backup(s) older than the last {RETENTION_COUNT}")


if __name__ == "__main__":
    main()
