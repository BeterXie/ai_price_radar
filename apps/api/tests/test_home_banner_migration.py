import importlib.util
import os
from pathlib import Path
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.engine import make_url

spec = importlib.util.spec_from_file_location(
    "home_banner_migration", Path(__file__).resolve().parents[3] / "scripts" / "migrate_home_banners_v36.py",
)
migration = importlib.util.module_from_spec(spec)
spec.loader.exec_module(migration)


@pytest.mark.parametrize("dialect", ["sqlite", "postgresql"])
def test_v36_twice_preserves_existing_ads(dialect):
    base = None
    if dialect == "postgresql":
        url = os.getenv("SITE_TEST_DATABASE_URL")
        if not url:
            pytest.skip("Disposable PostgreSQL not configured")
        assert make_url(url).database == "brand_migration_test", "Use the disposable migration database"
        base = create_engine(url)
        schema = "home_banner_" + uuid4().hex
        with base.begin() as conn:
            conn.execute(text(f'CREATE SCHEMA "{schema}"'))
        engine = create_engine(url, connect_args={"options": f"-csearch_path={schema}"})
    else:
        engine = create_engine("sqlite://")
    try:
        with engine.begin() as conn:
            conn.execute(text("CREATE TABLE ad_slots (id INTEGER PRIMARY KEY, placement TEXT, title TEXT, link_url TEXT, click_count INTEGER)"))
            conn.execute(text("INSERT INTO ad_slots VALUES (23, 'relay_hub', 'Existing sponsor', 'https://example.com/?aff=kept', 42)"))
        migration.migrate(engine)
        migration.migrate(engine)
        with engine.connect() as conn:
            row = conn.execute(text("SELECT * FROM ad_slots")).mappings().one()
            assert (row["placement"], row["title"], row["link_url"], row["click_count"]) == (
                "relay_hub", "Existing sponsor", "https://example.com/?aff=kept", 42,
            )
            assert row["content_type"] == "sponsor" and row["content_id"] is None
            assert row["video_url"] == "" and row["video_autoplay"] and not row["image_only"]
            assert row["logo_url"] == ""
            assert row["navigation_mode"] == "radial" and row["published_at"] is None
            if dialect == "postgresql":
                column = next(c for c in inspect(conn).get_columns("ad_slots") if c["name"] == "published_at")
                assert column["type"].timezone
    finally:
        engine.dispose()
        if base is not None:
            with base.begin() as conn:
                conn.execute(text(f'DROP SCHEMA "{schema}" CASCADE'))
            base.dispose()
