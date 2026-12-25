"""Widen shop_coupons.code to TEXT and add account-reward fields (v35); safe to repeat."""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

from sqlalchemy import create_engine, inspect

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "apps" / "api"))
from app.services.db_migration import ensure_coupon_account_rewards


def migrate(engine) -> None:
    with engine.begin() as connection:
        inspector = inspect(connection)
        tables = set(inspector.get_table_names())
        if "shop_coupons" not in tables or "coupon_campaigns" not in tables:
            raise RuntimeError("v35 requires base coupon tables (shop_coupons, coupon_campaigns)")
        ensure_coupon_account_rewards(connection)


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
    print("Coupon account rewards v35 migration complete")


if __name__ == "__main__":
    main()
