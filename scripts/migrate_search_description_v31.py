"""Add raw_products.description_text plain-text search column, backfill, and pg_trgm indexes (v31)."""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

from sqlalchemy import create_engine, text

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "apps" / "api"))
from app.services.db_migration import (
    backfill_search_descriptions,
    ensure_search_description,
    ensure_search_description_indexes,
)


def migrate(engine, *, batch_size: int = 1000) -> tuple[int, int, bool]:
    with engine.begin() as connection:
        if engine.dialect.name == "postgresql":
            connection.execute(text("SET LOCAL lock_timeout='15s'"))
        ensure_search_description(connection)

    scanned, updated = backfill_search_descriptions(engine, batch_size=batch_size)

    with engine.begin() as connection:
        if engine.dialect.name == "postgresql":
            connection.execute(text("SET LOCAL lock_timeout='15s'"))
        indexed = ensure_search_description_indexes(connection)

    return scanned, updated, indexed


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database-url", default=os.getenv("DATABASE_URL", ""))
    parser.add_argument("--batch-size", type=int, default=1000)
    args = parser.parse_args()
    if not args.database_url:
        parser.error("--database-url or DATABASE_URL is required")
    engine = create_engine(args.database_url)
    try:
        scanned, updated, indexed = migrate(engine, batch_size=max(100, args.batch_size))
    finally:
        engine.dispose()
    print(
        f"Search description v31 migration complete "
        f"(scanned={scanned}, updated={updated}, pg_trgm_indexed={indexed})"
    )
