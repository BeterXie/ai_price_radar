import os
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.database import Base, get_db
from app.main import app
from app.models import CatalogSnapshot, Offer, OfferHistory, Product, RawProduct, Report, Shop
from app.services import shop_signals
from app.services.catalog import begin_catalog_read, clear_click_read_caches, get_current_snapshot, get_shop_detail
from app.services.shop_signals import compute_shop_trust_signals

NOW = datetime.now(timezone.utc)


def days_ago(value: float) -> datetime:
    return NOW - timedelta(days=value)


def add_offer(
    db: Session,
    *,
    shop: Shop,
    product: Product,
    key: str,
    price: str,
    snapshot: CatalogSnapshot,
    first_seen: datetime | None = None,
    last_seen: datetime | None = None,
    observed_at: datetime | None = None,
    **fields,
) -> Offer:
    raw = RawProduct(
        shop_id=shop.id,
        source_product_key=key,
        original_name=f"ChatGPT Plus {key}",
        first_seen_at=first_seen or days_ago(1),
        last_seen_at=last_seen or NOW,
    )
    db.add(raw)
    db.flush()
    values = {
        "currency": "CNY",
        "stock_status": "in_stock",
        "stock_count": 5,
        "delivery_type": "finished_account",
        "is_comparable": True,
        "source_url": f"https://merchant.example/{key}",
    }
    values.update(fields)
    offer = Offer(
        raw_product_id=raw.id,
        product_id=product.id,
        shop_id=shop.id,
        snapshot_id=snapshot.id,
        price=Decimal(price),
        observed_at=observed_at or NOW,
        **values,
    )
    db.add(offer)
    db.flush()
    return offer


def history(db: Session, offer: Offer, rows: list[tuple[float, str, str]], currency: str = "CNY") -> None:
    for age, price, stock in rows:
        db.add(OfferHistory(
            offer_id=offer.id, price=Decimal(price), currency=currency,
            stock_status=stock, stock_count=5 if stock == "in_stock" else 0, observed_at=days_ago(age),
        ))


POSTGRES_URL = os.getenv("TEST_POSTGRES_URL") or os.getenv("SITE_TEST_DATABASE_URL")


@pytest.fixture(params=[
    "sqlite",
    pytest.param("postgres", marks=pytest.mark.skipif(not POSTGRES_URL, reason="PostgreSQL integration URL required")),
])
def engine(request):
    if request.param == "sqlite":
        engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
        Base.metadata.create_all(engine)
        yield engine
        engine.dispose()
        return
    schema = "shop_signals_" + uuid4().hex
    admin = create_engine(POSTGRES_URL)
    with admin.begin() as conn:
        conn.execute(text(f"CREATE SCHEMA {schema}"))
    engine = create_engine(POSTGRES_URL, connect_args={"options": f"-csearch_path={schema}"})
    try:
        Base.metadata.create_all(engine)
        yield engine
    finally:
        engine.dispose()
        with admin.begin() as conn:
            conn.execute(text(f"DROP SCHEMA {schema} CASCADE"))
        admin.dispose()


@pytest.fixture
def catalog(engine):
    with Session(engine) as db:
        old_snapshot = CatalogSnapshot(published_at=days_ago(6))
        db.add(old_snapshot)
        db.flush()
        snapshot = CatalogSnapshot(published_at=NOW)
        product = Product(slug="chatgpt-plus", platform="OpenAI", display_name="ChatGPT Plus")
        hidden_product = Product(slug="hidden-plan", platform="OpenAI", display_name="Hidden", is_visible=False)
        shop = Shop(token="target-shop", name="目标店铺", source_url="https://target.example", first_seen_at=days_ago(100), status="success")
        other = Shop(token="other-shop", name="其他店铺", source_url="https://other.example", first_seen_at=days_ago(300), status="success")
        empty = Shop(token="empty-shop", name="新店铺", source_url="https://empty.example", first_seen_at=NOW)
        db.add_all([snapshot, product, hidden_product, shop, other, empty])
        db.flush()

        # Current public offers of the target shop.
        normal = add_offer(
            db, shop=shop, product=product, key="normal", price="100.00", snapshot=snapshot,
            first_seen=days_ago(60), warranty="seven_days", auto_delivery=True,
        )
        cheap = add_offer(
            db, shop=shop, product=product, key="cheap", price="30.00", snapshot=snapshot,
            first_seen=days_ago(10), auto_delivery=None,
        )
        # Disappeared: last seen 5 days ago and stuck on the previous snapshot.
        gone = add_offer(
            db, shop=shop, product=product, key="gone", price="45.00", snapshot=old_snapshot,
            first_seen=days_ago(25), last_seen=days_ago(5), observed_at=days_ago(5),
        )
        # Too old for the 90 day lifetime window.
        add_offer(
            db, shop=shop, product=product, key="ancient", price="80.00", snapshot=old_snapshot,
            first_seen=days_ago(200), last_seen=days_ago(120), observed_at=days_ago(120),
        )
        # Excluded from every metric: hidden, unapproved and invisible product.
        hidden = add_offer(
            db, shop=shop, product=product, key="hidden", price="1.00", snapshot=snapshot,
            first_seen=days_ago(1), hidden_reason="spam", warranty="none", auto_delivery=False,
        )
        unapproved = add_offer(
            db, shop=shop, product=product, key="unapproved", price="2.00", snapshot=snapshot,
            first_seen=days_ago(1), approved=False, auto_delivery=False,
        )
        invisible = add_offer(
            db, shop=shop, product=hidden_product, key="invisible", price="3.00", snapshot=snapshot,
            first_seen=days_ago(1), auto_delivery=False,
        )
        # Market peers that set the comparable median to 100.
        peers = [
            add_offer(db, shop=other, product=product, key=f"peer-{index}", price="100.00", snapshot=snapshot,
                      first_seen=days_ago(50))
            for index in range(3)
        ]

        history(db, normal, [
            (40, "90.00", "in_stock"),      # anchor before the window
            (20, "100.00", "in_stock"),     # real change against the anchor
            (10, "100.00", "out_of_stock"),  # stock-only change
            (3, "100.00", "in_stock"),       # stock-only change
        ])
        history(db, normal, [(4, "15.00", "in_stock")], currency="USD")  # first row of a new currency
        history(db, cheap, [(15, "35.00", "in_stock"), (2, "30.00", "in_stock")])
        history(db, gone, [(25, "50.00", "in_stock"), (6, "45.00", "in_stock")])
        history(db, hidden, [(10, "1.00", "in_stock"), (2, "2.00", "in_stock")])
        history(db, unapproved, [(10, "1.00", "in_stock"), (2, "2.00", "in_stock")])
        history(db, invisible, [(10, "1.00", "in_stock"), (2, "2.00", "in_stock")])
        history(db, peers[0], [(10, "90.00", "in_stock"), (2, "100.00", "in_stock")])

        db.add_all([
            Report(offer_id=normal.id, kind="correction", message="私密描述", contact="secret@example.com",
                   status="resolved", merchant_response="已补货", resolved_at=days_ago(1)),
            Report(offer_id=cheap.id, kind="unavailable", message="买不到", contact="x@example.com", status="open"),
            Report(offer_id=normal.id, kind="shop_request", message="收录", contact="", status="resolved"),
            Report(offer_id=normal.id, kind="correction", message="刷", contact="", status="rejected",
                   merchant_response="无效"),
            Report(offer_id=peers[0].id, kind="correction", message="别家", contact="", status="resolved",
                   merchant_response="别家回应"),
        ])
        db.commit()
        app.dependency_overrides[get_db] = lambda: db
        try:
            with TestClient(app) as client:
                yield db, client, {"shop": shop, "empty": empty, "normal": normal, "cheap": cheap}
        finally:
            app.dependency_overrides.clear()


def test_shop_read_does_not_mix_concurrent_publications(catalog, engine):
    if engine.dialect.name != "postgresql":
        pytest.skip("requires two independent PostgreSQL transactions")
    db, _, items = catalog
    offer_id = items["normal"].id
    db.rollback()
    begin_catalog_read(db)
    original = get_current_snapshot(db).id
    with Session(engine) as publisher:
        newer = CatalogSnapshot(source="refresh", published_at=datetime.now(timezone.utc))
        publisher.add(newer)
        publisher.flush()
        new_id = newer.id
        publisher.get(Offer, offer_id).snapshot_id = new_id
        publisher.commit()
    assert db.get(Offer, offer_id).snapshot_id == original
    db.rollback()
    begin_catalog_read(db)
    assert get_current_snapshot(db).id == new_id
    assert db.get(Offer, offer_id).snapshot_id == new_id


def test_shop_signals_count_only_public_scope_with_counter_examples(catalog):
    db, _client, items = catalog
    signals = compute_shop_trust_signals(db, items["shop"], snapshot=get_current_snapshot(db), now=NOW)

    assert signals.listed_days == 100

    # normal 60d, cheap 10d, gone 20d; ancient is outside 90d, hidden ones excluded.
    assert signals.offer_lifetime.sample_size == 3
    assert signals.offer_lifetime.median_days == pytest.approx(20.0, abs=0.1)

    assert signals.churn.sample_size == 3
    assert signals.churn.new_count == 2  # cheap + gone
    assert signals.churn.gone_count == 1  # gone

    # normal: 90 -> 100 (anchor), cheap: 35 -> 30, gone: 50 -> 45. Stock-only rows,
    # a new currency partition, excluded offers and the other shop never count.
    assert signals.price_changes.change_count == 3
    assert signals.price_changes.offer_sample_size == 2
    assert signals.price_changes.per_offer == pytest.approx(1.0)

    assert signals.low_price.sample_size == 2
    assert signals.low_price.flagged_count == 1
    assert signals.low_price.share == pytest.approx(0.5)

    assert signals.warranty_sample_size == 2
    assert {item.warranty: item.count for item in signals.warranty_mix} == {"seven_days": 1, "unknown": 1}
    assert signals.auto_delivery.model_dump() == {
        "auto_count": 1, "manual_count": 0, "unknown_count": 1, "share": 0.5, "sample_size": 2,
    }

    assert signals.corrections.model_dump() == {"total": 2, "resolved": 1, "merchant_responded": 1}


def test_shop_price_changes_keep_currency_anchors_nulls_and_tie_order(catalog):
    db, _, items = catalog
    offer = items["cheap"]
    # First USD row has no anchor. A missing observation breaks the previous
    # price chain. Rows with identical timestamps use insertion ID for ties.
    for value in ("5", None, "7", "8", "8", "6"):
        db.add(OfferHistory(offer_id=offer.id, price=Decimal(value) if value else None, currency="USD",
                            observed_at=days_ago(3), stock_status="in_stock"))
    db.flush()
    changes = shop_signals._price_changes_by_offer(db, items["shop"].id, days_ago(30))
    assert changes[offer.id] == 3  # one CNY and two USD changes
    assert changes[items["normal"].id] == 1
    assert sum(changes.values()) == 5
    assert shop_signals._price_changes_by_offer(db, items["empty"].id, days_ago(30)) == {}


def test_changes_already_prove_history_exists(catalog, monkeypatch):
    db, _client, items = catalog
    monkeypatch.setattr(shop_signals, "_has_any_history", lambda *_: pytest.fail("redundant history lookup"))
    signals = compute_shop_trust_signals(db, items["shop"], snapshot=get_current_snapshot(db), now=NOW)
    assert signals.price_changes.change_count > 0


def test_shop_without_history_reports_nulls(catalog):
    db, _client, items = catalog
    signals = compute_shop_trust_signals(db, items["empty"], snapshot=get_current_snapshot(db), now=NOW)

    assert signals.listed_days == 0
    assert signals.offer_lifetime.median_days is None
    assert signals.offer_lifetime.sample_size == 0
    assert signals.churn.new_count is None and signals.churn.gone_count is None
    assert signals.price_changes.change_count is None and signals.price_changes.per_offer is None
    assert signals.low_price.share is None and signals.low_price.sample_size == 0
    assert signals.auto_delivery.share is None
    assert signals.warranty_mix == []
    assert signals.corrections.total == 0


def test_history_without_window_changes_is_zero_not_null(catalog):
    db, _client, items = catalog
    db.query(OfferHistory).filter(OfferHistory.observed_at >= days_ago(30)).delete()
    db.commit()
    signals = compute_shop_trust_signals(db, items["shop"], snapshot=get_current_snapshot(db), now=NOW)
    assert signals.price_changes.change_count == 0
    assert signals.price_changes.per_offer == 0


def test_shop_and_offer_endpoints_expose_signals_without_private_report_fields(catalog):
    _db, client, items = catalog
    response = client.get("/api/v1/shops/target-shop")
    assert response.status_code == 200
    data = response.json()
    assert data["trust_signals"]["corrections"] == {"total": 2, "resolved": 1, "merchant_responded": 1}
    assert data["trust_signals"]["churn"]["window_days"] == 30
    for private in ("secret@example.com", "私密描述", "已补货"):
        assert private not in response.text

    offer_response = client.get(f"/api/v1/offers/{items['cheap'].id}")
    assert offer_response.status_code == 200
    offer = offer_response.json()
    assert offer["shop_signals"]["listed_days"] == 100
    assert offer["shop_signals"]["offer_lifetime"]["sample_size"] == 3
    assert "secret@example.com" not in offer_response.text

    empty = client.get("/api/v1/shops/empty-shop").json()
    assert empty["trust_signals"]["price_changes"]["change_count"] is None


def test_pinned_shop_reads_share_medians_with_price_and_visibility_boundaries(catalog, monkeypatch):
    from app.services import catalog as reads
    db, _, items = catalog
    db.rollback()
    reads.clear_public_read_caches()
    begin_catalog_read(db)
    snapshot = get_current_snapshot(db)
    product = items["normal"].product_id
    calls = []
    original = db.execute
    def execute(query, *args, **kwargs):
        if "row_number" in str(query):
            calls.append(1)
        return original(query, *args, **kwargs)
    monkeypatch.setattr(db, "execute", execute)
    expected = {(product, "finished_account", "CNY"): Decimal("100.00")}
    assert shop_signals._market_medians(db, snapshot, {product}) == expected
    assert shop_signals._market_medians(db, snapshot, {product + 10}) == {}
    assert len(calls) == 1
    monkeypatch.setattr(shop_signals, "_stock_cutoff", lambda *_: NOW + timedelta(hours=1))
    assert shop_signals._market_medians(db, snapshot, {product}) == {}
    assert len(calls) == 2
    reads.clear_public_read_caches()


def test_signals_are_cached_apart_from_paginated_and_click_sensitive_shop_cache(catalog, monkeypatch):
    db, _client, _items = catalog
    calls = []
    original = shop_signals.compute_shop_trust_signals

    def counting(*args, **kwargs):
        calls.append(1)
        return original(*args, **kwargs)

    monkeypatch.setattr(shop_signals, "compute_shop_trust_signals", counting)
    first = get_shop_detail(db, "target-shop", offer_offset=0, offer_limit=1)
    second = get_shop_detail(db, "target-shop", offer_offset=1, offer_limit=1)
    clear_click_read_caches()
    third = get_shop_detail(db, "target-shop", offer_offset=0, offer_limit=1)
    shop_signals.get_shop_trust_signals_for_token(db, "target-shop")

    assert len(calls) == 1
    assert first.offers[0].id != second.offers[0].id
    assert first.trust_signals == second.trust_signals == third.trust_signals
