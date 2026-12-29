"""Transparent, per-metric shop signals computed from already collected data.

Every metric is reported with its own sample size and becomes ``None`` when the
underlying data is missing. There is deliberately no composite score and the
signals never influence ranking: they only describe what we observed.
"""

from __future__ import annotations

from collections import Counter
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from statistics import median
from threading import Lock
from weakref import WeakValueDictionary

from sqlalchemy import Numeric, and_, case, cast, func, or_, select, true
from sqlalchemy.orm import Session

from ..core.config import get_settings
from ..models import CatalogSnapshot, Offer, OfferHistory, Product, RawProduct, Report, Shop
from ..schemas import (
    ShopAutoDeliverySignal,
    ShopChurnSignal,
    ShopCorrectionSignal,
    ShopLowPriceSignal,
    ShopOfferLifetimeSignal,
    ShopPriceChangeSignal,
    ShopTrustSignals,
    ShopWarrantyCount,
)
from .catalog import (
    PRICE_CURRENCY,
    _as_utc,
    _available,
    _available_sql,
    _base_public_offer_query,
    _engine_cache_key,
    _market_prices,
    _not_hidden,
    _pinned_read,
    _shop_signals_cache,
    _snapshot_cutoff,
    _stock_cutoff,
    get_current_snapshot,
)
from .pricing import low_price_warning
from .source_platform import get_disabled_source_platforms

LIFETIME_WINDOW_DAYS = 90
RECENT_WINDOW_DAYS = 30
# Signals only move with a new published snapshot (and, rarely, a report
# update), so they can live much longer than the click-sensitive shop cache.
SHOP_SIGNALS_CACHE_TTL_SECONDS = 600.0

_CST = timezone(timedelta(hours=8))
_DAY_SECONDS = 86_400
_signal_locks: WeakValueDictionary[tuple, Lock] = WeakValueDictionary()
_signal_guard = Lock()


def _ratio(numerator: int, denominator: int) -> float | None:
    return round(numerator / denominator, 4) if denominator > 0 else None


def _cache_ttl() -> float:
    return SHOP_SIGNALS_CACHE_TTL_SECONDS if get_settings().public_read_cache_ttl_seconds > 0 else 0.0


def _cache_key(db: Session, token: str, snapshot: CatalogSnapshot | None, disabled: list[str] | set[str]) -> tuple:
    return (
        _engine_cache_key(db),
        snapshot.id if snapshot is not None else None,
        frozenset(disabled),
        datetime.now(_CST).date().isoformat(),
        token,
    )


def get_shop_trust_signals(db: Session, shop: Shop, *, snapshot: CatalogSnapshot | None) -> ShopTrustSignals | None:
    """Return cached signals for an already resolved public shop."""
    if get_settings().catalog_snapshot_dir:
        from .catalog_snapshot import read_shop_signals
        return read_shop_signals(shop.token)
    disabled = get_disabled_source_platforms()
    key = _cache_key(db, shop.token, snapshot, disabled)
    cached, generation = _shop_signals_cache.get(key, ttl_seconds=_cache_ttl(), db=db)
    if cached is not None:
        return cached
    if _cache_ttl() <= 0:
        return compute_shop_trust_signals(db, shop, snapshot=snapshot)
    # Only the cold history calculation is shared. Different pages can read
    # and send their own quotes concurrently. Never cross an admin edit.
    with _signal_guard:
        lock = _signal_locks.setdefault((key, generation), Lock())
    with lock:
        cached, generation = _shop_signals_cache.get(key, ttl_seconds=_cache_ttl(), db=db)
        if cached is not None:
            return cached
        signals = compute_shop_trust_signals(db, shop, snapshot=snapshot)
        _shop_signals_cache.put(key, signals, expected_generation=generation)
        return signals


def get_shop_trust_signals_for_token(db: Session, token: str) -> ShopTrustSignals | None:
    """Resolve a public shop by token and return its cached signals."""
    if get_settings().catalog_snapshot_dir:
        from .catalog_snapshot import read_shop_signals
        conditions = [Shop.token == token, Shop.is_visible.is_(True)]
        disabled = get_disabled_source_platforms()
        if disabled:
            conditions.append(Shop.platform.notin_(disabled))
        if db.scalar(select(Shop.id).where(*conditions)) is None:
            return None
        return read_shop_signals(token)
    snapshot = get_current_snapshot(db)
    disabled = get_disabled_source_platforms()
    key = _cache_key(db, token, snapshot, disabled)
    cached, _ = _shop_signals_cache.get(key, ttl_seconds=_cache_ttl(), db=db)
    if cached is not None:
        return cached
    conditions = [Shop.token == token, Shop.is_visible.is_(True)]
    if disabled:
        conditions.append(Shop.platform.notin_(disabled))
    shop = db.scalar(select(Shop).where(*conditions))
    if shop is None:
        return None
    return get_shop_trust_signals(db, shop, snapshot=snapshot)


def _eligible_offer_conditions(shop_id: int) -> list:
    """Offers that belong to the public catalog scope, regardless of freshness.

    Hidden, rejected, deactivated and unclassified offers never count. Freshness
    and the snapshot pointer are intentionally not required so offers that have
    since disappeared still contribute to history-based metrics.
    """
    return [
        Offer.shop_id == shop_id,
        Offer.active.is_(True),
        Offer.approved.is_(True),
        _not_hidden(),
        Offer.product_id.is_not(None),
        or_(Offer.price.is_(None), Offer.price > 0),
        Product.is_visible.is_(True),
    ]


def _eligible_offer_ids(shop_id: int):
    return (
        select(Offer.id)
        .join(Product, Offer.product_id == Product.id)
        .where(*_eligible_offer_conditions(shop_id))
    )


def _current_offers(db: Session, shop: Shop, snapshot: CatalogSnapshot | None) -> list:
    stmt = (
        _base_public_offer_query(db, include_details=False, join_raw_product=False, snapshot=snapshot)
        .join(Product, Offer.product_id == Product.id)
        .where(Offer.shop_id == shop.id, Product.is_visible.is_(True))
        .with_only_columns(
            Offer.id,
            Offer.product_id,
            Offer.delivery_type,
            Offer.currency,
            Offer.price,
            Offer.stock_status,
            Offer.observed_at,
            Offer.is_comparable,
            Offer.warranty,
            Offer.auto_delivery,
            maintain_column_froms=True,
        )
    )
    return list(db.execute(stmt))


def _median_key(product_id: int | None, delivery: str | None, currency: str | None) -> tuple:
    return product_id, delivery or "unknown", currency or PRICE_CURRENCY


def _market_medians(db: Session, snapshot: CatalogSnapshot | None, product_ids: set[int]) -> dict[tuple, Decimal]:
    """Comparable in-stock medians per (product, delivery, currency) across all public shops.

    Mirrors the peer definition used by the offer detail median so the low
    price share agrees with the warning shown on each offer.
    """
    if not product_ids:
        return {}
    cutoff = _stock_cutoff(db, snapshot)
    ttl = float(get_settings().public_read_cache_ttl_seconds)
    cache_key = None
    if ttl > 0 and snapshot is not None and _pinned_read(db):
        cache_key = (_engine_cache_key(db), snapshot.id, frozenset(get_disabled_source_platforms()))
        entry, generation = _market_prices.get(cache_key, ttl_seconds=ttl, db=db)
        if entry and entry[0] >= max(cutoff, _snapshot_cutoff(db, snapshot)):
            return {k: v for k, v in entry[1].items() if k[0] in product_ids}
    delivery = func.coalesce(func.nullif(Offer.delivery_type, ""), "unknown")
    currency = func.coalesce(func.nullif(Offer.currency, ""), PRICE_CURRENCY)
    partition = (Offer.product_id, delivery, currency)
    peers = (
        _base_public_offer_query(db, include_details=False, join_raw_product=False, snapshot=snapshot)
        .where(
            # A directory walk needs the same public market for every shop.
            # Compute it once per pinned snapshot, not once per shop.
            Offer.product_id.in_(sorted(product_ids)) if cache_key is None else Offer.product_id.is_not(None),
            Shop.status != "closed",
            Offer.is_comparable.is_(True),
            _available_sql(cutoff),
            Offer.price > 0,
        )
        .with_only_columns(
            Offer.product_id.label("product_id"),
            delivery.label("delivery"),
            currency.label("currency"),
            Offer.price.label("price"),
            func.row_number().over(partition_by=partition, order_by=(Offer.price, Offer.id)).label("position"),
            func.count().over(partition_by=partition).label("total"),
            func.min(Offer.observed_at).over(partition_by=partition).label("oldest"),
            maintain_column_froms=True,
        )
        .subquery()
    )
    stmt = (
        select(
            peers.c.product_id,
            peers.c.delivery,
            peers.c.currency,
            cast(func.avg(peers.c.price), Numeric(13, 3)),
            func.min(peers.c.oldest),
        )
        .where(peers.c.position * 2 >= peers.c.total, peers.c.position * 2 <= peers.c.total + 2)
        .group_by(peers.c.product_id, peers.c.delivery, peers.c.currency)
    )
    medians: dict[tuple, Decimal] = {}
    oldest = None
    for product_id, delivery_value, currency_value, value, first in db.execute(stmt):
        if value is not None:
            medians[_median_key(product_id, delivery_value, currency_value)] = Decimal(str(value))
            oldest = first if oldest is None else min(oldest, first)
    if cache_key is not None and oldest is not None:
        _market_prices.put(cache_key, (_as_utc(oldest), medians), expected_generation=generation)
    return {k: v for k, v in medians.items() if k[0] in product_ids}


def _price_changes_by_offer(db: Session, shop_id: int, window_start: datetime) -> dict[int, int]:
    """Count real price changes per offer inside the window.

    History rows are written whenever price *or* stock changes, so each row is
    compared with the previous row of the same offer and currency. The first
    row inside the window is compared with the latest row before the window,
    found through the (offer_id, currency, observed_at) index.
    """
    # A large shop can otherwise pick a hash join over the entire market's
    # last 30 days. PostgreSQL evaluates each lateral window on a single
    # eligible offer's indexed history, keeping the same currency partitions.
    postgres = db.get_bind().dialect.name == "postgresql"
    eligible = _eligible_offer_ids(shop_id).cte("eligible").prefix_with("MATERIALIZED", dialect="postgresql")
    partition = (OfferHistory.offer_id, OfferHistory.currency)
    ordering = (OfferHistory.observed_at, OfferHistory.id)
    window_rows = (
        select(
            OfferHistory.offer_id.label("offer_id"),
            OfferHistory.currency.label("currency"),
            OfferHistory.price.label("price"),
            func.lag(OfferHistory.price).over(partition_by=partition, order_by=ordering).label("previous_price"),
            func.row_number().over(partition_by=partition, order_by=ordering).label("position"),
        )
        .where(
            OfferHistory.offer_id == eligible.c.id if postgres else OfferHistory.offer_id.in_(select(eligible.c.id)),
            OfferHistory.observed_at >= window_start,
        )
        .correlate(eligible)
        .subquery("window_rows")
    )
    before = OfferHistory.__table__.alias("before_window")
    anchor_price = (
        select(before.c.price)
        .where(
            before.c.offer_id == window_rows.c.offer_id,
            before.c.currency == window_rows.c.currency,
            before.c.observed_at < window_start,
        )
        .order_by(before.c.observed_at.desc(), before.c.id.desc())
        .limit(1)
        .correlate(window_rows)
        .scalar_subquery()
    )
    compared = (
        select(
            window_rows.c.offer_id,
            window_rows.c.price,
            case((window_rows.c.position == 1, anchor_price), else_=window_rows.c.previous_price).label("compare_price"),
        )
        .subquery("compared")
    )
    # SQL inequality ignores NULL on either side, including missing anchors.
    changed = compared.c.price != compared.c.compare_price
    if postgres:
        counts = (
            select(func.count().label("changes"))
            .select_from(compared).where(changed).lateral("per_offer")
        )
        stmt = select(eligible.c.id, counts.c.changes).select_from(eligible.join(counts, true()))
    else:
        stmt = select(compared.c.offer_id, func.count()).where(changed).group_by(compared.c.offer_id)
    return {int(offer_id): int(count) for offer_id, count in db.execute(stmt) if count}


def _has_any_history(db: Session, shop_id: int) -> bool:
    # Start at this shop. LIMIT on a history-first semi-join can make PostgreSQL
    # scan millions of unrelated history rows before finding the first match.
    history_offer = (
        select(OfferHistory.offer_id)
        .where(OfferHistory.offer_id == Offer.id)
        .correlate(Offer)
        .limit(1)
        .scalar_subquery()
    )
    return db.scalar(_eligible_offer_ids(shop_id).where(history_offer.is_not(None)).limit(1)) is not None


def compute_shop_trust_signals(
    db: Session,
    shop: Shop,
    *,
    snapshot: CatalogSnapshot | None,
    now: datetime | None = None,
    market_medians: dict[tuple, Decimal] | None = None,
) -> ShopTrustSignals:
    moment = now or datetime.now(timezone.utc)
    lifetime_start = moment - timedelta(days=LIFETIME_WINDOW_DAYS)
    recent_start = moment - timedelta(days=RECENT_WINDOW_DAYS)

    listed_days = None
    if shop.first_seen_at is not None:
        listed_days = max(0, int((moment - _as_utc(shop.first_seen_at)).total_seconds() // _DAY_SECONDS))

    current = _current_offers(db, shop, snapshot)
    current_ids = {int(row.id) for row in current}
    offer_total = len(current)

    # Lifetime and churn share one bounded read of this shop's raw products.
    raw_rows = list(db.execute(
        select(RawProduct.first_seen_at, RawProduct.last_seen_at, Offer.id)
        .join(Offer, Offer.raw_product_id == RawProduct.id)
        .join(Product, Offer.product_id == Product.id)
        .where(
            RawProduct.shop_id == shop.id,
            RawProduct.last_seen_at >= lifetime_start,
            *_eligible_offer_conditions(shop.id),
        )
    ))
    lifetimes: list[float] = []
    recent_sample = new_count = gone_count = 0
    for first_seen, last_seen, offer_id in raw_rows:
        first_at = _as_utc(first_seen)
        last_at = _as_utc(last_seen)
        lifetimes.append(max(0.0, (last_at - first_at).total_seconds() / _DAY_SECONDS))
        if last_at >= recent_start:
            recent_sample += 1
            if first_at >= recent_start:
                new_count += 1
            if int(offer_id) not in current_ids:
                gone_count += 1
    offer_lifetime = ShopOfferLifetimeSignal(
        window_days=LIFETIME_WINDOW_DAYS,
        median_days=round(float(median(lifetimes)), 1) if lifetimes else None,
        sample_size=len(lifetimes),
    )
    churn = ShopChurnSignal(
        window_days=RECENT_WINDOW_DAYS,
        new_count=new_count if recent_sample else None,
        gone_count=gone_count if recent_sample else None,
        sample_size=recent_sample,
    )

    per_offer_changes = _price_changes_by_offer(db, shop.id, recent_start)
    if per_offer_changes or _has_any_history(db, shop.id):
        change_count: int | None = sum(per_offer_changes.values())
        current_changes = sum(count for offer_id, count in per_offer_changes.items() if offer_id in current_ids)
        per_offer = round(current_changes / offer_total, 2) if offer_total else None
    else:
        change_count = None
        per_offer = None
    price_changes = ShopPriceChangeSignal(
        window_days=RECENT_WINDOW_DAYS,
        change_count=change_count,
        per_offer=per_offer,
        offer_sample_size=offer_total,
    )

    stock_cutoff = _stock_cutoff(db, snapshot)
    comparable = [
        row for row in current
        if row.is_comparable and _available(row, stock_cutoff) and row.price is not None and row.price > 0
    ]
    medians = market_medians if market_medians is not None else _market_medians(
        db, snapshot, {int(row.product_id) for row in comparable},
    )
    flagged = sum(
        1 for row in comparable
        if low_price_warning(
            row.price,
            medians.get(_median_key(row.product_id, row.delivery_type, row.currency)),
            row.currency or PRICE_CURRENCY,
        ) is not None
    )
    low_price = ShopLowPriceSignal(
        flagged_count=flagged,
        share=_ratio(flagged, len(comparable)),
        sample_size=len(comparable),
    )

    warranty_counts = Counter((row.warranty or "unknown") for row in current)
    warranty_mix = [
        ShopWarrantyCount(warranty=warranty, count=count)
        for warranty, count in sorted(warranty_counts.items(), key=lambda item: (-item[1], item[0]))
    ]
    auto_count = sum(1 for row in current if row.auto_delivery is True)
    manual_count = sum(1 for row in current if row.auto_delivery is False)
    auto_delivery = ShopAutoDeliverySignal(
        auto_count=auto_count,
        manual_count=manual_count,
        unknown_count=offer_total - auto_count - manual_count,
        share=_ratio(auto_count, offer_total),
        sample_size=offer_total,
    )

    has_response = and_(Report.merchant_response.is_not(None), func.trim(Report.merchant_response) != "")
    report_row = db.execute(
        select(
            func.count(Report.id),
            func.coalesce(func.sum(case((Report.status == "resolved", 1), else_=0)), 0),
            func.coalesce(func.sum(case((has_response, 1), else_=0)), 0),
        )
        .join(Offer, Report.offer_id == Offer.id)
        .where(
            Offer.shop_id == shop.id,
            Report.kind != "shop_request",
            Report.status != "rejected",
        )
    ).one()
    corrections = ShopCorrectionSignal(
        total=int(report_row[0] or 0),
        resolved=int(report_row[1] or 0),
        merchant_responded=int(report_row[2] or 0),
    )

    return ShopTrustSignals(
        computed_at=moment,
        listed_days=listed_days,
        offer_lifetime=offer_lifetime,
        churn=churn,
        price_changes=price_changes,
        low_price=low_price,
        warranty_mix=warranty_mix,
        warranty_sample_size=offer_total,
        auto_delivery=auto_delivery,
        corrections=corrections,
    )
