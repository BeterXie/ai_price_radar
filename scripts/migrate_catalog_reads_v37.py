"""Cover shop history tie-breaking and lifetimes without fetching merchant payloads."""
from __future__ import annotations

import argparse
import os

from sqlalchemy import create_engine, inspect, text


INDEXES = {
    "ix_offer_history_offer_currency_time_id": (
        "offer_history", "offer_id, currency, observed_at, id", "price, stock_status",
    ),
    "ix_raw_products_shop_lifetime": (
        "raw_products", "shop_id, id", "first_seen_at, last_seen_at",
    ),
}


def migrate(engine) -> None:
    postgres = engine.dialect.name == "postgresql"
    with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as conn:
        tables = set(inspect(conn).get_table_names())
        if not {spec[0] for spec in INDEXES.values()} <= tables:
            raise RuntimeError("v37 requires the existing offer_history and raw_products tables")
        if postgres:
            # Do not inherit the interactive API statement budget for an online
            # index build. A short lock budget still protects active writers.
            conn.execute(text("SET statement_timeout=0"))
            conn.execute(text("SET lock_timeout='5s'"))
        for name, (table, keys, included) in INDEXES.items():
            if postgres:
                invalid = conn.execute(text(
                    "SELECT 1 FROM pg_index i JOIN pg_class c ON c.oid=i.indexrelid "
                    "JOIN pg_namespace n ON n.oid=c.relnamespace "
                    "WHERE n.nspname=current_schema() AND c.relname=:name AND NOT i.indisvalid"
                ), {"name": name}).first()
                if invalid:
                    conn.execute(text(f"DROP INDEX CONCURRENTLY {name}"))
            concurrent = " CONCURRENTLY" if postgres else ""
            include = f" INCLUDE ({included})" if postgres else ""
            conn.execute(text(f"CREATE INDEX{concurrent} IF NOT EXISTS {name} ON {table} ({keys}){include}"))
            actual = next((idx for idx in inspect(conn).get_indexes(table) if idx["name"] == name), None)
            if not actual or actual["column_names"] != keys.split(", "):
                raise RuntimeError(f"unexpected index definition: {name}")
            if postgres and actual.get("dialect_options", {}).get("postgresql_include") != included.split(", "):
                raise RuntimeError(f"missing covering columns: {name}")
        # The new history index has the same leading keys and includes the
        # same values. Retire only this proven redundant index, after validation.
        concurrent = " CONCURRENTLY" if postgres else ""
        conn.execute(text(f"DROP INDEX{concurrent} IF EXISTS ix_offer_history_offer_currency_observed"))
        if postgres:
            for table in ("offer_history", "raw_products"):
                conn.execute(text(f"ANALYZE {table}"))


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
    print("Catalog read indexes v37 migration complete")


if __name__ == "__main__":
    main()
