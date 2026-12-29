from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest
from sqlalchemy import create_engine, inspect, text


spec = importlib.util.spec_from_file_location("catalog_reads_v37", Path(__file__).resolve().parents[1] / "migrate_catalog_reads_v37.py")
migration = importlib.util.module_from_spec(spec)
spec.loader.exec_module(migration)


def test_repeated_migration_preserves_rows_and_replaces_only_superseded_index(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'catalog_v37.db'}")
    with engine.begin() as conn:
        conn.execute(text("CREATE TABLE offer_history (id INTEGER PRIMARY KEY, offer_id INTEGER, currency TEXT, observed_at TEXT, price NUMERIC, stock_status TEXT)"))
        conn.execute(text("CREATE TABLE raw_products (id INTEGER PRIMARY KEY, shop_id INTEGER, first_seen_at TEXT, last_seen_at TEXT)"))
        conn.execute(text("CREATE INDEX ix_offer_history_offer_currency_observed ON offer_history (offer_id,currency,observed_at)"))
        conn.execute(text("CREATE INDEX unrelated_history_index ON offer_history (observed_at)"))
        conn.execute(text("INSERT INTO offer_history VALUES (1,1,'CNY','2026-12-29',19.9,'in_stock')"))
    migration.migrate(engine)
    migration.migrate(engine)
    indexes = {i["name"]:i for i in inspect(engine).get_indexes("offer_history")}
    assert indexes["ix_offer_history_offer_currency_time_id"]["column_names"] == ["offer_id","currency","observed_at","id"]
    assert "ix_offer_history_offer_currency_observed" not in indexes
    assert "unrelated_history_index" in indexes
    with engine.connect() as conn:
        assert conn.scalar(text("SELECT price FROM offer_history WHERE id=1")) == 19.9
    engine.dispose()


def test_missing_tables_abort_migration(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'missing_v37.db'}")
    with pytest.raises(RuntimeError, match="existing"):
        migration.migrate(engine)
    engine.dispose()
