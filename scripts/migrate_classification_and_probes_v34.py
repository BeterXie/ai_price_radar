"""Add classification_decisions, offer_probe_requests, and reports.reporter_hash (v34); safe to repeat."""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

from sqlalchemy import create_engine, inspect

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "apps" / "api"))
from app.services.db_migration import ensure_classification_decisions, ensure_offer_probes_and_feedback


def migrate(engine) -> None:
    with engine.begin() as connection:
        inspector = inspect(connection)
        tables = set(inspector.get_table_names())
        if "offers" not in tables or "reports" not in tables:
            raise RuntimeError("v34 requires base catalog tables (offers, reports)")
        ensure_classification_decisions(connection)
        ensure_offer_probes_and_feedback(connection)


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
    print("Classification arbiter & offer probes v34 migration complete")


if __name__ == "__main__":
    main()
