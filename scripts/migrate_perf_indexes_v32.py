"""Add covering history/click performance indexes and refresh stats (v32)."""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

from sqlalchemy import create_engine

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "apps" / "api"))
from app.services.db_migration import ensure_perf_indexes


def migrate(engine, *, reindex_offers: bool = False) -> dict[str, bool]:
    return ensure_perf_indexes(engine, reindex_offers=reindex_offers)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database-url", default=os.getenv("DATABASE_URL", ""))
    parser.add_argument(
        "--reindex-offers",
        action="store_true",
        help="Also run REINDEX TABLE CONCURRENTLY offers on PostgreSQL to reclaim B-tree bloat.",
    )
    args = parser.parse_args()
    if not args.database_url:
        parser.error("--database-url or DATABASE_URL is required")
    engine = create_engine(args.database_url)
    try:
        results = migrate(engine, reindex_offers=args.reindex_offers)
    finally:
        engine.dispose()
    print(
        "Performance indexes v32 migration complete "
        f"(offer_history_covering={results['offer_history_covering']}, "
        f"offer_clicks_offer_created={results['offer_clicks_offer_created']}, "
        f"offers_reindexed={results['offers_reindexed']}, "
        f"analyzed={results['analyzed']})"
    )
