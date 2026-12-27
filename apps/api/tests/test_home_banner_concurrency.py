from concurrent.futures import ThreadPoolExecutor
import os
from threading import Barrier
import time
from uuid import uuid4

from fastapi import HTTPException
import pytest
from sqlalchemy import create_engine, func, select, text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session

from app.home_banner_schemas import HomeBannerInput, HomeBannerToggle
from app.models import AdSlot
from app.routers import home_banners as routes


@pytest.mark.parametrize("operation", ["create", "replace", "toggle"])
def test_concurrent_enabling_keeps_three_item_limit(monkeypatch, operation):
    url = os.getenv("SITE_TEST_DATABASE_URL")
    if not url:
        pytest.skip("Disposable PostgreSQL not configured")
    assert make_url(url).database == "brand_migration_test"
    base = create_engine(url)
    schema = "banner_race_" + uuid4().hex
    with base.begin() as conn:
        conn.execute(text(f'CREATE SCHEMA "{schema}"'))
    engine = create_engine(url, connect_args={"options": f"-csearch_path={schema}"})
    try:
        AdSlot.__table__.create(engine)
        with Session(engine) as db:
            db.add_all([AdSlot(placement="home_banner", content_type="news", title=f"Existing {i}", link_url="/skills") for i in range(2)])
            drafts = [AdSlot(placement="home_banner", content_type="news", title=f"Draft {i}", link_url="/skills", is_enabled=False) for i in range(2)]
            db.add_all(drafts)
            db.commit()
            ids = [row.id for row in drafts]

        original_validate = routes.validate_banner

        def slow_validate(*args):
            original_validate(*args)
            # Widen the check/write window to expose the original race.
            time.sleep(.1)

        monkeypatch.setattr(routes, "validate_banner", slow_validate)
        barrier = Barrier(2)

        def enable(index):
            with Session(engine) as db:
                barrier.wait(timeout=5)
                try:
                    payload = HomeBannerInput(title=f"New {index}", link_url="/skills", is_enabled=True)
                    if operation == "create":
                        routes.create_banner(payload, db)
                    elif operation == "replace":
                        routes.replace_banner(ids[index], payload, db)
                    else:
                        routes.toggle_banner(ids[index], HomeBannerToggle(is_enabled=True), db)
                    return 200
                except HTTPException as exc:
                    return exc.status_code

        with ThreadPoolExecutor(max_workers=2) as pool:
            assert sorted(pool.map(enable, [0, 1])) == [200, 422]
        with Session(engine) as db:
            assert db.scalar(select(func.count()).select_from(AdSlot).where(AdSlot.is_enabled)) == 3
    finally:
        engine.dispose()
        with base.begin() as conn:
            conn.execute(text(f'DROP SCHEMA "{schema}" CASCADE'))
        base.dispose()
