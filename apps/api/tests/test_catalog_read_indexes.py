"""Run v37 against PostgreSQL with CI's installed SQLAlchemy, not only SQLite."""
import importlib.util
import os
from pathlib import Path
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, inspect, text

URL = os.getenv("TEST_POSTGRES_URL") or os.getenv("SITE_TEST_DATABASE_URL")


@pytest.mark.skipif(not URL, reason="PostgreSQL integration URL required")
def test_catalog_covering_migration_repeats_and_preserves_history():
    script = Path(__file__).resolve().parents[3] / "scripts" / "migrate_catalog_reads_v37.py"
    spec = importlib.util.spec_from_file_location("catalog_reads_migration", script)
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)
    schema = "catalog_reads_" + uuid4().hex
    admin = create_engine(URL)
    with admin.begin() as conn:
        conn.execute(text(f"CREATE SCHEMA {schema}"))
    engine = create_engine(URL, connect_args={"options": f"-csearch_path={schema}"})
    try:
        with engine.begin() as conn:
            conn.execute(text("CREATE TABLE offer_history(id BIGINT PRIMARY KEY, offer_id BIGINT, currency TEXT, observed_at TIMESTAMPTZ, price NUMERIC(12,2), stock_status TEXT)"))
            conn.execute(text("CREATE TABLE raw_products(id BIGINT PRIMARY KEY, shop_id BIGINT, first_seen_at TIMESTAMPTZ, last_seen_at TIMESTAMPTZ)"))
            conn.execute(text("CREATE INDEX ix_offer_history_offer_currency_observed ON offer_history(offer_id,currency,observed_at) INCLUDE(price,stock_status)"))
            conn.execute(text("INSERT INTO offer_history VALUES (1,1,'CNY',now(),10,'in_stock'),(2,1,'CNY',now(),20,'in_stock')"))
        migration.migrate(engine)
        migration.migrate(engine)
        indexes = {row["name"]:row for row in inspect(engine).get_indexes("offer_history")}
        assert "ix_offer_history_offer_currency_observed" not in indexes
        actual = indexes["ix_offer_history_offer_currency_time_id"]
        assert actual["column_names"] == ["offer_id","currency","observed_at","id"]
        assert actual["dialect_options"]["postgresql_include"] == ["price","stock_status"]
        with engine.connect() as conn:
            assert [tuple(row) for row in conn.execute(text("SELECT id,price FROM offer_history ORDER BY id"))] == [(1,10),(2,20)]
    finally:
        engine.dispose()
        with admin.begin() as conn:
            conn.execute(text(f"DROP SCHEMA {schema} CASCADE"))
        admin.dispose()
