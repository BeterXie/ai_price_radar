"""Add homepage banner media and editorial columns (v36); safe to repeat."""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

from sqlalchemy import create_engine, inspect

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "apps" / "api"))
from app.services.db_migration import ensure_home_banner_columns


def migrate(engine) -> None:
    with engine.begin() as connection:
        if "ad_slots" not in inspect(connection).get_table_names():
            raise RuntimeError("v36 requires the existing ad_slots table")
        ensure_home_banner_columns(connection)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database-url", default=os.getenv("DATABASE_URL", ""))
    args = parser.parse_args()
    if not args.database_url:
        parser.error("--database-url or DATABASE_URL is required")
    engine = create_engine(args.database_url)
    try:
        migrate(engine)
    finally:
        engine.dispose()
    print("Homepage banner v36 migration complete")


if __name__ == "__main__":
    main()
