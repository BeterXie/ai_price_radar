from __future__ import annotations

import os
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from threading import Event
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, select, text, update
from sqlalchemy.orm import Session

import publish_catalog
from app.database import Base as ApiBase
from app.models import Offer as ApiOffer
from common import Base, CatalogSnapshot, Offer, OfferHistory, begin_snapshot, ensure_products, upsert_offer, utcnow
from connectors import CONNECTORS
from offer_staging import StagedCatalogConflict, prepare_offer_staging
from publish_catalog import SourceSpec, publish_sources


def record(**changes):
    result = dict(token="stage-shop", shop_name="Stage Shop", shop_url="https://stage.example",
                  source_platform="woocommerce", product_key="one", product_name="ChatGPT Plus 月卡 独享",
                  product_url="https://stage.example/one", price="30.00", currency="CNY",
                  stock_count=5, stock_status="in_stock", observed_at=utcnow(), raw_json={})
    result.update(changes)
    return result


@pytest.fixture
def pg_engine(tmp_path, monkeypatch):
    url = os.getenv("TEST_POSTGRES_URL")
    if not url:
        pytest.skip("TEST_POSTGRES_URL is required for real offer-row locking")
    schema = "offer_stage_" + uuid4().hex
    admin = create_engine(url)
    with admin.begin() as conn:
        conn.execute(text(f'CREATE SCHEMA "{schema}"'))
    engine = create_engine(url, connect_args={"options": f"-csearch_path={schema},public"})
    ApiBase.metadata.create_all(engine)
    Base.metadata.create_all(engine)
    monkeypatch.setenv("PUBLIC_DATA_DIR", str(tmp_path / "feed"))
    import export_snapshot
    from app.services import notification_hub
    monkeypatch.setattr(export_snapshot, "DEFAULT_OUTPUT_DIR", tmp_path / "feed")
    monkeypatch.setattr(notification_hub, "dispatch_price_changes", lambda *args, **kwargs: [])
    try:
        yield engine
    finally:
        engine.dispose()
        assert schema.startswith("offer_stage_") and len(schema) == 44
        with admin.begin() as conn:
            conn.execute(text(f'DROP SCHEMA "{schema}" CASCADE'))
        admin.dispose()


def seed(engine):
    with Session(engine, expire_on_commit=False) as db:
        products = ensure_products(db)
        snapshot = begin_snapshot(db, "seed")
        ids = set()
        upsert_offer(db, record(), products, snapshot.id, collected_offer_ids=ids)
        db.flush()
        offer_id = next(iter(ids))
        db.execute(update(Offer).where(Offer.id == offer_id).values(click_count=7))
        snapshot.published_at = utcnow()
        snapshot.offer_count = 1
        db.commit()
        from export_snapshot import export_public_snapshot
        export_public_snapshot(db, snapshot.id)
        return offer_id, snapshot.id


@pytest.mark.parametrize("carry_forward", [False, True])
def test_click_commits_while_publisher_replays_then_survives_merge(pg_engine, monkeypatch, carry_forward):
    offer_id, old_snapshot = seed(pg_engine)
    entered, release = Event(), Event()
    original = publish_catalog.upsert_offer
    monkeypatch.setitem(CONNECTORS, "stage-test", lambda _source: [record(price="31.00")])

    def paused(db, *args, **kwargs):
        result = original(db, *args, **kwargs)
        db.flush()
        entered.set()
        assert release.wait(10), "test release timeout"
        return result

    monkeypatch.setattr(publish_catalog, "upsert_offer", paused)

    def publish():
        with Session(pg_engine, expire_on_commit=False) as db:
            return publish_sources(db, [SourceSpec("stage-test", "stage")], carry_forward_current=carry_forward)

    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(publish)
        try:
            assert entered.wait(8), "publisher did not reach local replay"
            with Session(pg_engine) as click:
                click.execute(text("SET LOCAL lock_timeout='1000ms'"))
                # The API model also updates updated_at; it must not cause a staging conflict.
                count = click.scalar(update(ApiOffer).where(ApiOffer.id == offer_id)
                                     .values(click_count=ApiOffer.click_count + 1).returning(ApiOffer.click_count))
                click.commit()
                assert count == 8
        finally:
            release.set()
        result = future.result(timeout=10)
    with Session(pg_engine) as db:
        offer = db.get(Offer, offer_id)
        assert offer.click_count == 8
        assert offer.price == Decimal("31.00")
        assert offer.snapshot_id == result.snapshot_id != old_snapshot
        assert db.scalar(select(OfferHistory).where(OfferHistory.offer_id == offer_id).order_by(OfferHistory.id.desc())).price == Decimal("31.00")


def test_batch_prefetch_serializes_concurrent_merchant_rename(pg_engine):
    from common import OfferBatch, Shop

    seed(pg_engine)
    started = Event()
    def rename():
        with Session(pg_engine) as merchant:
            started.set()
            merchant.execute(update(Shop).where(Shop.token == "stage-shop")
                             .values(name="Reviewed", custom_name="Reviewed"))
            merchant.commit()

    with Session(pg_engine) as publisher, ThreadPoolExecutor(max_workers=1) as pool:
        products = ensure_products(publisher)
        batch = OfferBatch(publisher, [record()])
        future = pool.submit(rename)
        try:
            assert started.wait(2)
            with pytest.raises(TimeoutError):
                future.result(timeout=0.2)
            upsert_offer(publisher, record(shop_name="New upstream"), products, batch=batch)
            publisher.commit()
        finally:
            publisher.rollback()
        future.result(timeout=5)
    with Session(pg_engine) as db:
        shop = db.scalar(select(Shop).where(Shop.token == "stage-shop"))
        assert shop.name == shop.custom_name == "Reviewed"


@pytest.mark.parametrize("warm_first", [True, False])
def test_card_page_distinguishes_historical_and_current_transaction(pg_engine, warm_first):
    from app.services import catalog

    offer_id, snapshot_id = seed(pg_engine)
    opts = dict(snapshot_id=snapshot_id, sort="quality", offset=0, limit=10)
    catalog.clear_public_read_caches()
    with Session(pg_engine) as old, Session(pg_engine) as new:
        catalog.begin_catalog_read(old)
        if warm_first:
            assert catalog.get_product_card_page(old, **opts)[1] == 1
        with Session(pg_engine) as writer:
            next_snapshot = begin_snapshot(writer, "next")
            next_snapshot.published_at = utcnow()
            writer.get(Offer, offer_id).snapshot_id = next_snapshot.id
            writer.commit()
        catalog.begin_catalog_read(new)
        assert catalog.get_product_card_page(new, **opts) == ([], 0)
        assert catalog.get_product_card_page(old, **opts)[1] == 1


def test_card_page_cannot_fill_after_admin_invalidation(pg_engine):
    from app.services import catalog

    offer_id, snapshot_id = seed(pg_engine)
    opts = dict(snapshot_id=snapshot_id, sort="quality", offset=0, limit=10)
    catalog.clear_public_read_caches()
    with Session(pg_engine) as old, Session(pg_engine) as new:
        catalog.begin_catalog_read(old)
        with Session(pg_engine) as admin:
            admin.get(Offer, offer_id).approved = False
            admin.commit()
        catalog.clear_public_read_caches()
        assert catalog.get_product_card_page(old, **opts)[1] == 1
        catalog.begin_catalog_read(new)
        assert catalog.get_product_card_page(new, **opts) == ([], 0)
        assert catalog.get_product_card_page(old, **opts)[1] == 1


def test_inherited_offer_keeps_live_moderation_and_stock_feedback(pg_engine):
    offer_id, old_snapshot = seed(pg_engine)
    with Session(pg_engine) as publisher:
        staging = prepare_offer_staging(publisher)
        new_snapshot = begin_snapshot(publisher, "ldxp").id
        publisher.get(Offer, offer_id).snapshot_id = new_snapshot
        with Session(pg_engine) as admin:
            admin.execute(update(ApiOffer).where(ApiOffer.id == offer_id).values(
                approved=False, tags=["manual_unapproved"], stock_status="unknown"))
            admin.commit()
        staging.apply(publisher)
        publisher.commit()
    with Session(pg_engine) as db:
        offer = db.get(Offer, offer_id)
        assert offer.snapshot_id == new_snapshot != old_snapshot
        assert offer.approved is False and offer.tags == ["manual_unapproved"]
        assert offer.stock_status == "unknown"


def test_inherited_offer_still_rejects_concurrent_snapshot_removal(pg_engine):
    offer_id, _ = seed(pg_engine)
    with Session(pg_engine) as publisher:
        staging = prepare_offer_staging(publisher)
        publisher.get(Offer, offer_id).snapshot_id = begin_snapshot(publisher, "ldxp").id
        with Session(pg_engine) as admin:
            admin.execute(update(ApiOffer).where(ApiOffer.id == offer_id).values(snapshot_id=None))
            admin.commit()
        with pytest.raises(StagedCatalogConflict, match="inherited"):
            staging.apply(publisher)
        publisher.rollback()


def test_concurrent_manual_decision_aborts_merge_without_overwriting_it(pg_engine):
    offer_id, snapshot_id = seed(pg_engine)
    with Session(pg_engine) as publisher:
        staging = prepare_offer_staging(publisher)
        publisher.get(Offer, offer_id).price = Decimal("80.00")
        publisher.flush()
        with Session(pg_engine) as admin:
            admin.execute(update(ApiOffer).where(ApiOffer.id == offer_id).values(
                approved=False, tags=["manual_override"], classification_confidence=100))
            admin.commit()
        with pytest.raises(StagedCatalogConflict):
            staging.apply(publisher)
        publisher.rollback()
    with Session(pg_engine) as db:
        offer = db.get(Offer, offer_id)
        assert offer.approved is False and offer.tags == ["manual_override"]
        assert offer.classification_confidence == 100
        assert offer.price == Decimal("30.00") and offer.snapshot_id == snapshot_id


@pytest.mark.parametrize("existing_restriction", ["", "非独立商品"])
def test_new_snapshot_keeps_a_concurrent_review_and_publishes_other_inventory(pg_engine, existing_restriction):
    offer_id, old_snapshot = seed(pg_engine)
    with Session(pg_engine) as publisher:
        products = ensure_products(publisher)
        upsert_offer(publisher, record(token="another-shop", product_key="two", product_url="https://stage.example/two"),
                     products, old_snapshot)
        if existing_restriction:
            publisher.execute(update(Offer).where(Offer.id == offer_id).values(
                approved=False, hidden_reason=existing_restriction, tags=["manual_unapproved"]))
        publisher.commit()
        staging = prepare_offer_staging(publisher)
        new_snapshot = begin_snapshot(publisher, "ldxp").id
        for row in publisher.scalars(select(Offer)):
            row.stock_count = 17
            row.observed_at = utcnow()
            row.snapshot_id = new_snapshot
        publisher.flush()
        with Session(pg_engine) as admin:
            admin.execute(update(ApiOffer).where(ApiOffer.id == offer_id).values(
                approved=False, tags=["manual_unapproved"], classification_confidence=100, click_count=15))
            admin.commit()
        staging.apply(publisher)
        publisher.commit()
    with Session(pg_engine) as db:
        rows = db.scalars(select(Offer).order_by(Offer.id)).all()
        assert len(rows) == 2 and all(row.stock_count == 17 and row.snapshot_id == new_snapshot for row in rows)
        assert not rows[0].approved and rows[0].tags == ["manual_unapproved"]
        assert rows[0].hidden_reason == existing_restriction
        assert rows[0].classification_confidence == 100 and rows[0].click_count == 15


def test_changed_staged_restriction_keeps_conflict_protection(pg_engine):
    offer_id, _ = seed(pg_engine)
    with Session(pg_engine) as publisher:
        staging = prepare_offer_staging(publisher)
        staged = publisher.get(Offer, offer_id)
        staged.snapshot_id = begin_snapshot(publisher, "ldxp").id
        staged.hidden_reason = "新命中的下架规则"
        staged.approved = False
        with Session(pg_engine) as admin:
            admin.execute(update(ApiOffer).where(ApiOffer.id == offer_id).values(tags=["manual_override"]))
            admin.commit()
        with pytest.raises(StagedCatalogConflict):
            staging.apply(publisher)
        publisher.rollback()


def test_new_offer_and_history_merge_with_real_foreign_keys(pg_engine):
    seed(pg_engine)
    with Session(pg_engine) as db:
        staging = prepare_offer_staging(db)
        products = ensure_products(db)
        snapshot = begin_snapshot(db, "new")
        ids = set()
        upsert_offer(db, record(product_key="two", product_url="https://stage.example/two"),
                     products, snapshot.id, collected_offer_ids=ids)
        db.flush()
        offer_id = next(iter(ids))
        staging.apply(db)
        db.commit()
        db.expire_all()
        assert db.get(Offer, offer_id).click_count == 0
        assert db.scalar(select(OfferHistory).where(OfferHistory.offer_id == offer_id)) is not None


def test_source_savepoint_rolls_back_staged_offer_and_history(pg_engine):
    offer_id, _ = seed(pg_engine)
    with Session(pg_engine) as db:
        staging = prepare_offer_staging(db)
        try:
            with db.begin_nested():
                db.get(Offer, offer_id).price = Decimal("999.00")
                db.add(OfferHistory(offer_id=offer_id, price=Decimal("999.00"), currency="CNY",
                                    stock_count=1, stock_status="in_stock", observed_at=utcnow()))
                db.flush()
                raise ValueError("source failed")
        except ValueError:
            pass
        staging.apply(db)
        db.commit()
    with Session(pg_engine) as db:
        assert db.get(Offer, offer_id).price == Decimal("30.00")
        assert not db.scalar(select(OfferHistory.id).where(OfferHistory.price == Decimal("999.00")))


@pytest.mark.parametrize("finish", ["commit", "rollback"])
def test_temp_tables_and_search_path_are_cleaned(pg_engine, finish):
    seed(pg_engine)
    with pg_engine.connect() as connection, Session(bind=connection) as db:
        original = db.scalar(text("SHOW search_path"))
        backend = db.scalar(text("SELECT pg_backend_pid()"))
        real_oid = db.scalar(text("SELECT 'offers'::regclass::oid"))
        staging = prepare_offer_staging(db)
        assert db.scalar(text("SELECT to_regclass('pg_temp.offers')")) is not None
        if finish == "commit":
            staging.apply(db)
            db.commit()
        else:
            db.rollback()
        assert db.scalar(text("SHOW search_path")) == original
        assert db.scalar(text("SELECT pg_backend_pid()")) == backend
        assert db.scalar(text("SELECT 'offers'::regclass::oid")) == real_oid
        for name in ["offers", "offer_history", "_catalog_offer_baseline"]:
            assert db.scalar(text("SELECT to_regclass(:name)"), {"name": "pg_temp." + name}) is None
