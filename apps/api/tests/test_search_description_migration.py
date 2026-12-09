from __future__ import annotations

import json
import sys
from pathlib import Path

from sqlalchemy import create_engine, inspect, text

ROOT_DIR = Path(__file__).resolve().parents[3]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from scripts.migrate_search_description_v31 import migrate


def test_search_description_v31_migration_is_idempotent_and_backfills_plain_text(tmp_path):
    db_file = tmp_path / "legacy_v30.sqlite"
    engine = create_engine(f"sqlite:///{db_file}")
    try:
        with engine.begin() as conn:
            conn.execute(text(
                """
                CREATE TABLE raw_products (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    shop_id INTEGER NOT NULL,
                    source_product_key VARCHAR(300) NOT NULL,
                    original_name TEXT NOT NULL,
                    original_category TEXT DEFAULT '',
                    source_url TEXT DEFAULT '',
                    raw_json JSON DEFAULT '{}',
                    first_seen_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    last_seen_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
                """
            ))
            conn.execute(
                text(
                    "INSERT INTO raw_products (shop_id, source_product_key, original_name, raw_json) "
                    "VALUES (:shop_id, :key, :name, :raw_json)"
                ),
                [
                    {
                        "shop_id": 1,
                        "key": "k1",
                        "name": "Gemini Pro 直充",
                        "raw_json": json.dumps({"description": "<p><strong>真机手工注册</strong>，发CDK兑换码</p><style>.a{color:red}</style>"}),
                    },
                    {
                        "shop_id": 1,
                        "key": "k2",
                        "name": "独角数卡测试",
                        "raw_json": json.dumps({"description": "", "content": "<div>支持反重力 Antigravity</div>"}),
                    },
                    {
                        "shop_id": 1,
                        "key": "k3",
                        "name": "无描述商品",
                        "raw_json": json.dumps({}),
                    },
                ],
            )

        # First migration adds column and backfills rows with descriptions
        scanned_1, updated_1, indexed_1 = migrate(engine, batch_size=2)
        assert scanned_1 == 3
        assert updated_1 == 2
        assert indexed_1 is False  # SQLite has no pg_trgm

        cols = {col["name"] for col in inspect(engine).get_columns("raw_products")}
        assert "description_text" in cols

        with engine.connect() as conn:
            rows = dict(conn.execute(text("SELECT source_product_key, description_text FROM raw_products")).fetchall())
        assert rows["k1"] == "真机手工注册 ，发CDK兑换码" or ("真机手工注册" in rows["k1"] and "CDK兑换码" in rows["k1"] and "style" not in rows["k1"] and "<p>" not in rows["k1"])
        assert rows["k2"] == "支持反重力 Antigravity"
        assert rows["k3"] == ""

        # Second migration is idempotent (only empty row k3 is scanned, 0 updated)
        scanned_2, updated_2, indexed_2 = migrate(engine, batch_size=2)
        assert scanned_2 == 1
        assert updated_2 == 0
        assert indexed_2 is False
    finally:
        engine.dispose()
