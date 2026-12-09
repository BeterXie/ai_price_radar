from __future__ import annotations

import sys
from pathlib import Path

from sqlalchemy import create_engine, inspect

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(ROOT / "scripts"))
if str(ROOT / "apps" / "api") not in sys.path:
    sys.path.insert(0, str(ROOT / "apps" / "api"))

import migrate_perf_indexes_v32 as migration
from app.models import Base


def test_migrate_perf_indexes_v32_is_idempotent_on_sqlite(tmp_path):
    db_path = tmp_path / "perf_v32.db"
    engine = create_engine(f"sqlite:///{db_path}")
    try:
        Base.metadata.create_all(engine)
        first = migration.migrate(engine)
        second = migration.migrate(engine)
        assert first["offer_history_covering"] is True
        assert first["offer_clicks_offer_created"] is True
        assert second["offer_history_covering"] is True
        assert second["offer_clicks_offer_created"] is True

        insp = inspect(engine)
        hist_indexes = {idx["name"] for idx in insp.get_indexes("offer_history")}
        click_indexes = {idx["name"] for idx in insp.get_indexes("offer_clicks")}
        assert "ix_offer_history_offer_currency_observed" in hist_indexes
        assert "ix_offer_clicks_offer_created" in click_indexes
    finally:
        engine.dispose()
