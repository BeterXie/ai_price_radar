import asyncio
from datetime import datetime, timedelta, timezone
from decimal import Decimal
import json
from threading import Event
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.config import get_settings
from app.database import Base, get_db
from app.main import app
from app.models import CatalogSnapshot, Product, Shop, UserActionLog
from app.services import catalog_snapshot as service
from app.services.catalog import _price_trend, clear_public_read_caches
from app.services.search_popularity import load_click_popularity, query_popularity
from app.services.shop_signals import compute_shop_trust_signals, get_shop_trust_signals_for_token
from app.services.source_platform import DISABLED_SOURCE_PLATFORMS
from test_price_trend import _add_offer, pg_trend_engine


@pytest.fixture
def snapshots(tmp_path, monkeypatch):
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    monkeypatch.setattr(get_settings(), "catalog_snapshot_dir", str(tmp_path))
    service._changed.clear()
    with factory() as db:
        app.dependency_overrides[get_db] = lambda: db
        try:
            yield db, factory, tmp_path
        finally:
            app.dependency_overrides.clear()
            service._changed.clear()
            service._read_file.cache_clear()
    engine.dispose()


def populate_history(db):
    now = datetime.now(timezone.utc)
    day = now - timedelta(days=2)
    product = Product(slug="snapshot-test", platform="OpenAI", display_name="Snapshot test")
    hidden = Product(slug="private-test", platform="OpenAI", display_name="Hidden", is_visible=False)
    empty = Product(slug="empty-test", platform="OpenAI", display_name="Empty")
    published = CatalogSnapshot(published_at=now)
    unpublished = CatalogSnapshot()
    db.add_all([product, hidden, empty, published, unpublished])
    db.flush()
    for index, (platform, values, delivery) in enumerate([
        ("ldxp", ["0.5", "20", "20", "30"], "finished_account"),
        ("yunmao", ["80", "100"], "finished_account"),
        ("merchant_json", ["5", "10", "20"], "credits"),
        ("woocommerce", ["50", "100"], "credits"),
        ("16688", ["70"], ""),
    ]):
        offer = _add_offer(db, product=product, snapshot=published, token=f"source-{index}",
                           delivery_type=delivery, history=[(Decimal(v), "in_stock", day) for v in values])
        shop = db.get(Shop, offer.shop_id)
        shop.platform = platform
        if platform == "yunmao":
            shop.platform = "ldxp"
            shop.source_url = "https://catfk.com/shop/test"
        if platform == "16688":
            offer.active = False  # Historical observations remain eligible.
    mixed = _add_offer(db, product=product, snapshot=published, token="mixed", history=[
        (None, "in_stock", day), (Decimal("999"), "out_of_stock", day),
        (Decimal("0"), "in_stock", day - timedelta(days=1)),
        (Decimal("-5"), "in_stock", day - timedelta(days=1)),
        (Decimal("10"), "in_stock", now - timedelta(days=91)),
    ])
    mixed.hidden_reason = "  "
    _add_offer(db, product=product, snapshot=published, token="incomparable", is_comparable=False,
               history=[(Decimal("777"), "in_stock", day)])
    _add_offer(db, product=product, snapshot=published, token="unapproved", approved=False,
               history=[(Decimal("777"), "in_stock", day)])
    _add_offer(db, product=product, snapshot=published, token="hidden-shop", visible=False,
               history=[(Decimal("777"), "in_stock", day)])
    blocked = _add_offer(db, product=product, snapshot=published, token="hidden-offer",
                         history=[(Decimal("777"), "in_stock", day)])
    blocked.hidden_reason = "blocked"
    _add_offer(db, product=product, snapshot=unpublished, token="unpublished",
               history=[(Decimal("777"), "in_stock", day)])
    _add_offer(db, product=hidden, snapshot=published, token="hidden-product",
               history=[(Decimal("777"), "in_stock", day)])
    db.commit()
    return product


def assert_same_history(db):
    product = populate_history(db)
    snapshot = service.build_history_snapshot(db)
    assert "private-test" not in snapshot.products
    assert snapshot.products["empty-test"] == {"": []}
    for source in ("", "ldxp", "yunmao", "independent", "merchant_json", "woocommerce", "16688", "kmdian"):
        expected = _price_trend(db, product.id, source_platform=source)
        actual = snapshot.products[product.slug].get(source, [])
        assert actual == expected, source
    assert sum(p.observation_count for p in snapshot.products[product.slug][""]) == 17
    assert snapshot.products[product.slug][""][-1].median_price == Decimal("25")


def test_batch_history_preserves_counts_visibility_and_source_medians(snapshots):
    assert_same_history(snapshots[0])


def test_catalog_canceled_read_is_retryable_but_other_database_errors_propagate(snapshots, monkeypatch):
    from app.routers import public

    populate_history(snapshots[0])
    client = TestClient(app)
    cause = RuntimeError("private query detail")
    cause.sqlstate = "57014"

    def fail(*args, **kwargs):
        raise OperationalError("SELECT private", {}, cause)

    monkeypatch.setattr(public, "get_catalog_group_page", fail)
    response = client.get("/api/v1/catalog/groups?q=test")
    assert response.status_code == 503
    assert response.headers["retry-after"] == "6"
    assert response.headers["cache-control"] == "no-store"
    assert "private" not in response.text and "items" not in response.json()
    cause.sqlstate = "08006"
    with pytest.raises(OperationalError):
        client.get("/api/v1/catalog/groups?q=test")


def test_postgres_batch_history_matches_existing_utc_statistics(pg_trend_engine):
    with Session(pg_trend_engine) as db:
        assert_same_history(db)


def test_history_http_reads_no_database_even_on_miss_or_missing_file(snapshots):
    db, factory, directory = snapshots
    populate_history(db)
    published = service.publish_history_snapshot(factory)
    client = TestClient(app)

    def no_sql(*_args):
        raise AssertionError("Snapshot endpoint attempted SQL")

    event.listen(db.get_bind(), "before_cursor_execute", no_sql)
    try:
        response = client.get("/api/v1/products/snapshot-test/history?source_platform=independent")
        assert response.status_code == 200, response.text
        assert response.json()["trend"]
        assert response.json()["generated_at"] == published.model_dump(mode="json")["generated_at"]
        assert response.json()["snapshot_id"] == published.snapshot_id
        assert client.get("/api/v1/products/private-test/history").status_code == 404
        assert client.get("/api/v1/products/absent/history").status_code == 404
        assert client.get("/api/v1/products/empty-test/history").json()["trend"] == []
        (directory / "history.json").unlink()
        pending = client.get("/api/v1/products/snapshot-test/history")
        assert pending.status_code == 202 and pending.json() == {"status": "pending"}
        assert pending.headers["retry-after"] == "5"
        assert "trend" not in pending.json()
    finally:
        event.remove(db.get_bind(), "before_cursor_execute", no_sql)


def test_failed_or_cancelled_publication_keeps_last_complete_snapshot(snapshots, monkeypatch):
    db, factory, directory = snapshots
    product = populate_history(db)
    service.publish_history_snapshot(factory)
    file = directory / "history.json"
    original = file.read_bytes()
    product.is_visible = False
    db.commit()
    with monkeypatch.context() as patch:
        def fail_replace(*_args):
            raise OSError("disk error")
        patch.setattr(service.os, "replace", fail_replace)
        with pytest.raises(OSError):
            service.publish_history_snapshot(factory)
    assert file.read_bytes() == original
    assert service.read_product_history(product.slug).trend
    assert list(directory.glob(".catalog-*.tmp")) == []
    stop = Event()
    stop.set()
    with pytest.raises(service.BuildCancelled):
        service.publish_history_snapshot(factory, stop=stop)
    assert file.read_bytes() == original
    service.publish_history_snapshot(factory)
    assert service.read_product_history(product.slug) is None


def test_disabled_sources_and_committed_edit_refresh_signal(snapshots, monkeypatch):
    db, factory, _ = snapshots
    populate_history(db)
    service.publish_history_snapshot(factory)
    service._changed.clear()
    clear_public_read_caches(clear_history=False)
    assert not service._changed.is_set()
    clear_public_read_caches()
    assert service._changed.is_set()
    original = set(DISABLED_SOURCE_PLATFORMS)
    try:
        DISABLED_SOURCE_PLATFORMS.add("woocommerce")
        with pytest.raises(service.SnapshotPending):
            service.read_product_history("snapshot-test")
        fresh = service.publish_history_snapshot(factory)
        assert "woocommerce" not in fresh.products["snapshot-test"]
        assert sum(p.observation_count for p in fresh.products["snapshot-test"][""]) == 15
    finally:
        DISABLED_SOURCE_PLATFORMS.clear()
        DISABLED_SOURCE_PLATFORMS.update(original)


def test_search_requests_only_read_private_aggregate_snapshot(snapshots, monkeypatch):
    db, factory, directory = snapshots
    now = datetime.now(timezone.utc)
    for position in (4, 9):
        db.add(UserActionLog(action_type="offer_click", created_at=now, ip_address="192.0.2.5",
                             extra_data={"q": "claude", "position": position, "product_id": 7,
                                         "fingerprint": "monthly", "ip_hash": "private-visitor"}))
    db.commit()
    expected = load_click_popularity(db)
    assert query_popularity(db, "claude") == {}  # No lazy SQL refresh.
    service.publish_popularity_snapshot(factory)
    body = (directory / "search-popularity.json").read_text()
    assert "192.0.2.5" not in body and "private-visitor" not in body
    assert json.loads(body)["queries"]["claude"]

    def no_sql(*_args):
        raise AssertionError("Search attempted live popularity aggregation")

    event.listen(db.get_bind(), "before_cursor_execute", no_sql)
    try:
        assert query_popularity(db, "claude") == expected["claude"]
        assert query_popularity(db, "unknown") == {}
    finally:
        event.remove(db.get_bind(), "before_cursor_execute", no_sql)


def test_worker_shutdown_waits_for_builder_and_prevents_late_write():
    started = Event()
    finished = Event()

    def builder(_factory, *, stop):
        started.set()
        assert stop.wait(5)
        finished.set()
        raise service.BuildCancelled()

    async def run():
        task = asyncio.create_task(service._publish(builder, None))
        while not started.is_set():
            await asyncio.sleep(0.001)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert finished.is_set()

    asyncio.run(run())


def test_worker_detects_new_publication_and_committed_visibility_edit(snapshots, monkeypatch):
    db, factory, _ = snapshots
    product = populate_history(db)
    monkeypatch.setattr(service, "POLL_SECONDS", 0)
    cycles = []

    async def next_cycle(_seconds):
        current = service._read_snapshot("history.json")
        cycles.append(current)
        if len(cycles) == 1:
            db.add(CatalogSnapshot(published_at=datetime.now(timezone.utc)))
            db.commit()
        elif len(cycles) == 2:
            product.is_visible = False
            db.commit()
            clear_public_read_caches()
        else:
            raise asyncio.CancelledError()

    monkeypatch.setattr(service.asyncio, "sleep", next_cycle)
    with pytest.raises(asyncio.CancelledError):
        asyncio.run(service.catalog_snapshot_loop(factory))
    assert len(cycles) == 3
    assert cycles[1].snapshot_id > cycles[0].snapshot_id
    assert product.slug in cycles[1].products and product.slug not in cycles[2].products


def test_history_backoff_survives_pointer_polls_and_edits_while_shop_signals_refresh(snapshots, monkeypatch):
    db, factory, _ = snapshots
    populate_history(db)
    clock = [0]
    histories, shops = [], []
    publish_shop = service.publish_shop_signals_snapshot

    def unavailable(*_args, **_kwargs):
        histories.append(clock[0])
        raise OSError("history unavailable")

    def publish(*args, **kwargs):
        shops.append(clock[0])
        return publish_shop(*args, **kwargs)

    async def next_cycle(_seconds):
        clock[0] += 10
        if clock[0] == 20:
            service.request_catalog_snapshot()
        if clock[0] > 60:
            raise asyncio.CancelledError()

    monkeypatch.setattr(service, "time", SimpleNamespace(monotonic=lambda: clock[0]))
    monkeypatch.setattr(service, "POLL_SECONDS", 0)
    monkeypatch.setattr(service, "RETRY_SECONDS", 60)
    monkeypatch.setattr(service, "publish_history_snapshot", unavailable)
    monkeypatch.setattr(service, "publish_shop_signals_snapshot", publish)
    monkeypatch.setattr(service.asyncio, "sleep", next_cycle)
    with pytest.raises(asyncio.CancelledError):
        asyncio.run(service.catalog_snapshot_loop(factory))
    assert histories == [0, 60]
    assert shops == [0, 20]


def test_shop_statistics_snapshot_matches_existing_metrics_and_never_aggregates_on_read(snapshots):
    db, factory, _ = snapshots
    populate_history(db)
    hidden = db.query(Shop).filter_by(token="hidden-shop").one()
    file = service.publish_shop_signals_snapshot(factory)
    assert hidden.token not in file.shops
    current = db.get(CatalogSnapshot, file.snapshot_id)
    for token, actual in file.shops.items():
        shop = db.query(Shop).filter_by(token=token).one()
        expected = compute_shop_trust_signals(db, shop, snapshot=current, now=file.generated_at)
        assert actual == expected, token
    seen = []

    def allow_visibility_only(conn, cursor, statement, parameters, context, many):
        seen.append(statement)
        assert "offer_history" not in statement and "raw_products" not in statement
        assert "offers" not in statement

    event.listen(db.get_bind(), "before_cursor_execute", allow_visibility_only)
    try:
        assert get_shop_trust_signals_for_token(db, "source-0") == file.shops["source-0"]
        assert len(seen) == 1
        assert get_shop_trust_signals_for_token(db, hidden.token) is None
    finally:
        event.remove(db.get_bind(), "before_cursor_execute", allow_visibility_only)

    shop = db.query(Shop).filter_by(token="source-0").one()
    shop.is_visible = False
    db.commit()
    assert get_shop_trust_signals_for_token(db, shop.token) is None


def test_missing_shop_statistics_does_not_compute_or_invent_empty_metrics(snapshots):
    db, _, _ = snapshots
    populate_history(db)
    assert get_shop_trust_signals_for_token(db, "source-0") is None


def test_shop_snapshot_failure_keeps_last_complete_metrics(snapshots, monkeypatch):
    db, factory, directory = snapshots
    populate_history(db)
    first = service.publish_shop_signals_snapshot(factory)
    body = (directory / "shop-signals.json").read_bytes()
    with monkeypatch.context() as patch:
        def fail(*_args):
            raise OSError("disk error")
        patch.setattr(service.os, "replace", fail)
        with pytest.raises(OSError):
            service.publish_shop_signals_snapshot(factory)
    assert (directory / "shop-signals.json").read_bytes() == body
    assert service.read_shop_signals("source-0") == first.shops["source-0"]


def test_committed_edit_refreshes_shops_even_if_history_publication_fails(snapshots, monkeypatch):
    db, factory, _ = snapshots
    populate_history(db)
    service.publish_history_snapshot(factory)
    service.publish_shop_signals_snapshot(factory)
    shop = db.query(Shop).filter_by(token="source-0").one()
    shop.is_visible = False
    db.commit()
    service.request_catalog_snapshot()

    def fail_history(*_args, **_kwargs):
        raise OSError("history temporarily unavailable")

    async def stop_after_cycle(_seconds):
        raise asyncio.CancelledError()

    monkeypatch.setattr(service, "publish_history_snapshot", fail_history)
    monkeypatch.setattr(service.asyncio, "sleep", stop_after_cycle)
    with pytest.raises(asyncio.CancelledError):
        asyncio.run(service.catalog_snapshot_loop(factory))
    assert service.read_shop_signals("source-0") is None
    assert service.read_product_history("snapshot-test").trend
