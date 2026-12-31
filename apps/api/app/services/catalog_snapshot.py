"""Private, atomic catalog statistics snapshots built outside visitor requests."""
from __future__ import annotations

import asyncio
from collections import defaultdict
from contextlib import suppress
from datetime import datetime, timedelta, timezone
from functools import lru_cache
import logging
import os
from pathlib import Path
from tempfile import NamedTemporaryFile
from threading import Event, Lock
import time
from typing import Literal

from pydantic import BaseModel
from sqlalchemy import and_, case, func, select
from sqlalchemy.dialects.postgresql import aggregate_order_by
from sqlalchemy.orm import load_only

from ..core.config import get_settings
from ..models import CatalogSnapshot, Offer, OfferHistory, Product, Shop
from ..schemas import PriceTrendPoint, ProductHistoryResponse, ShopTrustSignals
from .account_plans import canonical_product_slug
from .source_platform import (
    INDEPENDENT_SOURCE_PLATFORMS, canonical_source_platform,
    get_disabled_source_platforms, public_source_platform_column,
)

logger = logging.getLogger(__name__)
HISTORY_SECONDS = 3600
POLL_SECONDS = 30
RETRY_SECONDS = 60
MAX_SNAPSHOT_BYTES = 64 * 1024 * 1024
_changed = Event()
_publishing = Lock()


class SnapshotPending(Exception):
    pass


class BuildCancelled(Exception):
    pass


class HistorySnapshot(BaseModel):
    schema_version: Literal[1] = 1
    generated_at: datetime
    snapshot_id: int | None
    disabled_sources: list[str]
    products: dict[str, dict[str, list[PriceTrendPoint]]]


class PopularitySnapshot(BaseModel):
    schema_version: Literal[1] = 1
    generated_at: datetime
    queries: dict[str, list[tuple[int, str, float]]]


class ShopSignalsSnapshot(BaseModel):
    schema_version: Literal[1] = 1
    generated_at: datetime
    snapshot_id: int | None
    disabled_sources: list[str]
    shops: dict[str, ShopTrustSignals]


def request_catalog_snapshot() -> None:
    """Wake the worker only after a catalog mutation has committed."""
    _changed.set()


def _check_cancelled(stop: Event | None) -> None:
    if stop is not None and stop.is_set():
        raise BuildCancelled()


def latest_snapshot_id(db) -> int | None:
    return db.scalar(select(CatalogSnapshot.id).where(
        CatalogSnapshot.published_at.is_not(None),
    ).order_by(CatalogSnapshot.id.desc()).limit(1))


def build_history_snapshot(db, *, now: datetime | None = None, stop: Event | None = None) -> HistorySnapshot:
    from .catalog import _bucket_datetime, _day_bucket_column, _public_history_offer_conditions, _trusted_lowest_and_median

    moment = now or datetime.now(timezone.utc)
    disabled_sources = sorted(get_disabled_source_platforms())
    snapshot_id = latest_snapshot_id(db)
    products = dict(db.execute(select(Product.id, Product.slug).where(Product.is_visible.is_(True))).all())
    result: dict[str, dict[str, list[PriceTrendPoint]]] = {slug: {"": []} for slug in products.values()}
    dialect = db.get_bind().dialect.name
    bucket = _day_bucket_column(dialect)
    source = public_source_platform_column(Shop.platform, Shop.source_url)
    delivery = func.coalesce(func.nullif(Offer.delivery_type, ""), "unknown")
    in_stock = OfferHistory.stock_status == "in_stock"
    price = case((and_(Offer.is_comparable.is_(True), in_stock, OfferHistory.price > 0), OfferHistory.price))
    # One pass for every product and source. Never transfer individual history
    # observations into Python or run one full-table aggregate per product.
    grouped = select(
        Offer.product_id.label("product_id"), source.label("source"), bucket.label("bucket"),
        delivery.label("delivery"), price.label("price"), func.count().label("observations"),
        func.sum(case((in_stock, 1), else_=0)).label("in_stock_count"),
    ).select_from(OfferHistory).join(Offer, OfferHistory.offer_id == Offer.id).join(
        Shop, Offer.shop_id == Shop.id,
    ).join(CatalogSnapshot, Offer.snapshot_id == CatalogSnapshot.id).join(
        Product, Offer.product_id == Product.id,
    ).where(
        Product.is_visible.is_(True), *_public_history_offer_conditions(),
        OfferHistory.currency == "CNY", OfferHistory.observed_at >= moment - timedelta(days=90),
    ).group_by(Offer.product_id, source, bucket, delivery, price).subquery("history_prices")
    if dialect == "postgresql":
        stmt = select(
            grouped.c.product_id, grouped.c.source, grouped.c.bucket, grouped.c.delivery,
            func.sum(grouped.c.observations).label("observations"),
            func.sum(grouped.c.in_stock_count).label("in_stock_count"),
            func.array_agg(aggregate_order_by(grouped.c.price, grouped.c.price)).filter(grouped.c.price.is_not(None)).label("prices"),
            func.array_agg(aggregate_order_by(grouped.c.observations, grouped.c.price)).filter(grouped.c.price.is_not(None)).label("weights"),
        ).group_by(grouped.c.product_id, grouped.c.source, grouped.c.bucket, grouped.c.delivery)
    else:
        stmt = select(grouped)
    stmt = stmt.order_by(grouped.c.product_id, grouped.c.bucket)
    current = None
    counts = defaultdict(lambda: [0, 0])
    histograms = defaultdict(lambda: defaultdict(list))

    def finish_day():
        if current is None:
            return
        product_id, day = current
        for platform, (observations, available) in counts.items():
            lowest, median = _trusted_lowest_and_median(histograms[platform])
            result[products[product_id]].setdefault(platform, []).append(PriceTrendPoint(
                bucket_at=day, price_currency="CNY", trusted_lowest_price=lowest,
                median_price=median, in_stock_count=available, observation_count=observations,
            ))
        counts.clear()
        histograms.clear()

    with db.execute(stmt.execution_options(yield_per=32)) as rows:
        for row in rows:
            _check_cancelled(stop)
            key = (row.product_id, _bucket_datetime(row.bucket))
            if key != current:
                finish_day()
                current = key
            platforms = {"", row.source}
            if row.source in INDEPENDENT_SOURCE_PLATFORMS:
                platforms.add("independent")
            pairs = list(zip(row.prices or [], row.weights or [])) if dialect == "postgresql" else (
                [(row.price, int(row.observations))] if row.price is not None else []
            )
            for platform in platforms:
                counts[platform][0] += int(row.observations)
                counts[platform][1] += int(row.in_stock_count or 0)
                histograms[platform][row.delivery].extend(pairs)
    finish_day()
    _check_cancelled(stop)
    if disabled_sources != sorted(get_disabled_source_platforms()):
        request_catalog_snapshot()
        raise BuildCancelled()
    return HistorySnapshot(
        generated_at=moment, snapshot_id=snapshot_id,
        disabled_sources=disabled_sources, products=result,
    )


def _atomic_write(filename: str, snapshot: BaseModel) -> None:
    directory = Path(get_settings().catalog_snapshot_dir)
    body = snapshot.model_dump_json().encode("utf-8")
    if len(body) > MAX_SNAPSHOT_BYTES:
        raise ValueError("Catalog snapshot exceeds size limit")
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    temporary = None
    try:
        with NamedTemporaryFile(dir=directory, prefix=".catalog-", suffix=".tmp", delete=False) as stream:
            temporary = Path(stream.name)
            stream.write(body)
            stream.flush()
            os.fsync(stream.fileno())
        # Search queries are private. Neither file belongs in public-data.
        temporary.chmod(0o600)
        os.replace(temporary, directory / filename)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


@lru_cache(maxsize=3)
def _read_file(path: Path, modified: int, size: int, inode: int):
    if size > MAX_SNAPSHOT_BYTES:
        raise ValueError("Catalog snapshot exceeds size limit")
    model = {"history.json": HistorySnapshot, "search-popularity.json": PopularitySnapshot,
             "shop-signals.json": ShopSignalsSnapshot}[path.name]
    return model.model_validate_json(path.read_bytes())


def _read_snapshot(filename: str):
    path = Path(get_settings().catalog_snapshot_dir) / filename
    try:
        stat = path.stat()
        return _read_file(path, stat.st_mtime_ns, stat.st_size, stat.st_ino)
    except (OSError, ValueError) as exc:
        raise SnapshotPending() from exc


def read_product_history(slug: str, source_platform: str = "") -> ProductHistoryResponse | None:
    snapshot = _read_snapshot("history.json")
    if snapshot.disabled_sources != sorted(get_disabled_source_platforms()):
        request_catalog_snapshot()
        raise SnapshotPending()
    sources = snapshot.products.get(canonical_product_slug(slug))
    if sources is None:
        return None
    return ProductHistoryResponse(
        trend=sources.get(canonical_source_platform(source_platform), []),
        generated_at=snapshot.generated_at, snapshot_id=snapshot.snapshot_id,
    )


def read_query_popularity(query: str) -> dict[tuple[int, str], float]:
    try:
        snapshot = _read_snapshot("search-popularity.json")
    except SnapshotPending:
        return {}
    return {(product_id, fingerprint): weight for product_id, fingerprint, weight in snapshot.queries.get(query, [])}


def read_shop_signals(token: str) -> ShopTrustSignals | None:
    try:
        snapshot = _read_snapshot("shop-signals.json")
    except SnapshotPending:
        return None
    if snapshot.disabled_sources != sorted(get_disabled_source_platforms()):
        request_catalog_snapshot()
        return None
    return snapshot.shops.get(token)


def _background_transaction(db) -> None:
    if db.get_bind().dialect.name == "postgresql":
        connection = db.connection(execution_options={"isolation_level": "REPEATABLE READ", "postgresql_readonly": True})
        # Only this single background reader gets a longer query budget.
        connection.exec_driver_sql("SET LOCAL statement_timeout='120s'")
        connection.exec_driver_sql("SET LOCAL idle_in_transaction_session_timeout='60s'")


def publish_history_snapshot(session_factory, *, stop: Event | None = None) -> HistorySnapshot:
    with _publishing:
        _check_cancelled(stop)
        with session_factory() as db:
            _background_transaction(db)
            snapshot = build_history_snapshot(db, stop=stop)
        _check_cancelled(stop)
        _atomic_write("history.json", snapshot)
        return snapshot


def publish_popularity_snapshot(session_factory, *, stop: Event | None = None) -> PopularitySnapshot:
    from .search_popularity import load_click_popularity

    with _publishing:
        _check_cancelled(stop)
        moment = datetime.now(timezone.utc)
        with session_factory() as db:
            _background_transaction(db)
            data = load_click_popularity(db, now=moment)
        snapshot = PopularitySnapshot(generated_at=moment, queries={
            query: [(product, fingerprint, weight) for (product, fingerprint), weight in groups.items()]
            for query, groups in data.items()
        })
        _check_cancelled(stop)
        _atomic_write("search-popularity.json", snapshot)
        return snapshot


def publish_shop_signals_snapshot(session_factory, *, stop: Event | None = None) -> ShopSignalsSnapshot:
    from .catalog import begin_catalog_read, get_current_snapshot
    from .shop_signals import _market_medians, compute_shop_trust_signals

    with _publishing:
        _check_cancelled(stop)
        moment = datetime.now(timezone.utc)
        disabled = sorted(get_disabled_source_platforms())
        with session_factory() as db:
            begin_catalog_read(db)
            if db.get_bind().dialect.name == "postgresql":
                db.connection().exec_driver_sql("SET LOCAL statement_timeout='120s'")
                db.connection().exec_driver_sql("SET LOCAL idle_in_transaction_session_timeout='60s'")
            current = get_current_snapshot(db)
            snapshot_id = current.id if current is not None else None
            products = set(db.scalars(select(Product.id).where(Product.is_visible.is_(True))))
            # All shops share the same market. Compute its medians once.
            medians = _market_medians(db, current, products)
            stmt = select(Shop).where(Shop.is_visible.is_(True)).options(
                load_only(Shop.id, Shop.token, Shop.first_seen_at),
            ).order_by(Shop.id)
            if disabled:
                stmt = stmt.where(Shop.platform.notin_(disabled))
            shops = {}
            for shop in db.scalars(stmt).all():
                _check_cancelled(stop)
                shops[shop.token] = compute_shop_trust_signals(
                    db, shop, snapshot=current, now=moment, market_medians=medians,
                )
        _check_cancelled(stop)
        if disabled != sorted(get_disabled_source_platforms()):
            request_catalog_snapshot()
            raise BuildCancelled()
        result = ShopSignalsSnapshot(generated_at=moment, snapshot_id=snapshot_id,
                                     disabled_sources=disabled, shops=shops)
        _atomic_write("shop-signals.json", result)
        return result


async def _publish(builder, session_factory):
    stop = Event()
    task = asyncio.create_task(asyncio.to_thread(builder, session_factory, stop=stop))
    try:
        return await asyncio.shield(task)
    except asyncio.CancelledError:
        stop.set()
        # Do not leave a publishing thread behind on lifespan shutdown.
        with suppress(Exception):
            await task
        raise


async def catalog_snapshot_loop(session_factory) -> None:
    from .search_popularity import REFRESH_SECONDS

    next_history = next_popularity = next_pointer = next_shops = 0.0
    history_retry_at = 0.0
    seen_id = None
    try:
        previous = _read_snapshot("history.json") if get_settings().catalog_snapshot_dir else None
        if previous is not None:
            seen_id = previous.snapshot_id
            age = (datetime.now(timezone.utc) - previous.generated_at).total_seconds()
            next_history = time.monotonic() + max(0, HISTORY_SECONDS - age)
    except SnapshotPending:
        pass
    try:
        previous_shops = _read_snapshot("shop-signals.json") if get_settings().catalog_snapshot_dir else None
        if previous_shops is not None and previous_shops.snapshot_id == seen_id:
            age = (datetime.now(timezone.utc) - previous_shops.generated_at).total_seconds()
            next_shops = time.monotonic() + max(0, HISTORY_SECONDS - age)
    except SnapshotPending:
        pass
    while True:
        if not get_settings().catalog_snapshot_dir:
            await asyncio.sleep(POLL_SECONDS)
            continue
        if time.monotonic() >= next_pointer:
            def pointer():
                with session_factory() as db:
                    return latest_snapshot_id(db)
            try:
                current_id = await asyncio.to_thread(pointer)
                if current_id != seen_id:
                    # A slow or failed history build must not keep triggering
                    # fresh shop builds for the very same catalog publication.
                    seen_id = current_id
                    _changed.set()
            except Exception as exc:
                logger.warning("Catalog snapshot pointer check pending (%s)", type(exc).__name__)
            next_pointer = time.monotonic() + POLL_SECONDS
        if _changed.is_set():
            _changed.clear()
            # Keep the retry interval even if a new edit arrives during
            # backoff. Shop visibility changes can still publish immediately.
            next_history = history_retry_at
            next_shops = 0.0
        if time.monotonic() >= next_history:
            try:
                snapshot = await _publish(publish_history_snapshot, session_factory)
                seen_id = snapshot.snapshot_id
                history_retry_at = 0.0
                next_history = time.monotonic() + HISTORY_SECONDS
                logger.info("Catalog history snapshot published: %s products, catalog %s", len(snapshot.products), seen_id)
            except Exception as exc:
                logger.warning("Catalog history snapshot retained (%s)", type(exc).__name__)
                next_history = history_retry_at = time.monotonic() + RETRY_SECONDS
        if time.monotonic() >= next_shops:
            try:
                snapshot = await _publish(publish_shop_signals_snapshot, session_factory)
                next_shops = time.monotonic() + HISTORY_SECONDS
                logger.info("Shop signals snapshot published: %s shops, catalog %s", len(snapshot.shops), snapshot.snapshot_id)
            except Exception as exc:
                logger.warning("Shop signals snapshot retained (%s)", type(exc).__name__)
                next_shops = time.monotonic() + RETRY_SECONDS
        if time.monotonic() >= next_popularity:
            try:
                await _publish(publish_popularity_snapshot, session_factory)
                next_popularity = time.monotonic() + REFRESH_SECONDS
            except Exception as exc:
                logger.warning("Search popularity snapshot retained (%s)", type(exc).__name__)
                next_popularity = time.monotonic() + RETRY_SECONDS
        await asyncio.sleep(2)
