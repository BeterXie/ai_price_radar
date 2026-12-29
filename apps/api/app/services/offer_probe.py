"""On-demand click-time verification probes and periodic hot low-stock scheduling.

Security boundary (ADR-0001 / ADR-0002):
- This API service NEVER contacts untrusted merchant origins directly.
- For 16688 offers, it enqueues `offer_probe_requests(platform='16688', target_key=goods_no)`
  which are claimed and executed by the isolated `detector` worker via `PinnedHTTPSClient`.
- For LDXP offers, it enqueues `offer_probe_requests(platform='ldxp', target_key=shop_token)`
  which are picked up first by the 10-minute `hot_ldxp` browser lane on `collector-ldxp`.
"""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
from decimal import Decimal
import logging
import re
from typing import Any

from sqlalchemy import and_, func, inspect, or_, select, update
from sqlalchemy.orm import Session, joinedload, load_only

from ..models import (
    CatalogSnapshot,
    Offer,
    OfferClick,
    OfferHistory,
    OfferProbeRequest,
    Product,
    RawProduct,
    Shop,
    utcnow,
)

logger = logging.getLogger(__name__)

GOODS_CODE_RE = re.compile(r"^[A-Za-z0-9._~-]{1,128}$")
GOODS_URL_RE = re.compile(r"/goods/([A-Za-z0-9._~-]{1,128})(?:[/?#]|$)")

HOT_PROBE_INTERVAL_SECONDS = 3 * 60
HOT_PROBE_INITIAL_DELAY_SECONDS = 45
DEFAULT_PROBE_COOLDOWN_SECONDS = 120
DEFAULT_CLICK_HOT_STALE_MINUTES = 5
DEFAULT_HOT_STALE_MINUTES = 8
DEFAULT_BACKFILL_STALE_MINUTES = 15
DEFAULT_HOT_16688_BATCH = 60
DEFAULT_HOT_LDXP_SHOPS = 20
MAX_PENDING_PRIORITY1_PROBES = 50
MAX_PENDING_TOTAL_PROBES = 120


def _as_utc(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)


def _probe_table_exists(db: Session) -> bool:
    try:
        return bool(inspect(db.connection()).has_table("offer_probe_requests"))
    except Exception:
        return False


def extract_16688_goods_no(offer: Offer) -> str | None:
    raw = offer.raw_product
    if raw is not None:
        key = str(raw.source_product_key or "").strip()
        if key.startswith("16688:"):
            candidate = key[6:].strip()
            if GOODS_CODE_RE.fullmatch(candidate):
                return candidate
        if isinstance(raw.raw_json, dict):
            candidate = str(raw.raw_json.get("goods_no") or "").strip()
            if GOODS_CODE_RE.fullmatch(candidate):
                return candidate
    url = str(offer.source_url or (raw.source_url if raw is not None else "") or "")
    match = GOODS_URL_RE.search(url)
    if match and GOODS_CODE_RE.fullmatch(match.group(1)):
        return match.group(1)
    return None


def probe_target_for_offer(offer: Offer) -> tuple[str, str] | None:
    platform = str(getattr(offer.shop, "platform", "") or "").strip().casefold()
    if platform == "16688":
        goods_no = extract_16688_goods_no(offer)
        return ("16688", goods_no) if goods_no else None
    if platform == "ldxp":
        token = str(getattr(offer.shop, "token", "") or "").strip()
        return ("ldxp", token) if token else None
    return None


def is_offer_fresh(offer: Offer, *, cooldown_seconds: int = DEFAULT_PROBE_COOLDOWN_SECONDS, now: datetime | None = None) -> bool:
    now_utc = _as_utc(now or utcnow())
    obs_utc = _as_utc(offer.observed_at)
    if obs_utc is None or now_utc is None:
        return False
    return (now_utc - obs_utc).total_seconds() < cooldown_seconds


def enqueue_offer_probe(
    db: Session,
    offer: Offer,
    *,
    priority: int = 1,
    cooldown_seconds: int = DEFAULT_PROBE_COOLDOWN_SECONDS,
    max_pending_total: int = MAX_PENDING_TOTAL_PROBES,
    max_pending_priority1: int = MAX_PENDING_PRIORITY1_PROBES,
) -> tuple[OfferProbeRequest | None, bool]:
    """Queue a verification probe with deduplication, freshness cooldown, and global backpressure caps.

    Returns (probe_row_or_none, newly_created).
    """
    if not _probe_table_exists(db):
        return None, False
    target = probe_target_for_offer(offer)
    if target is None:
        return None, False
    platform, target_key = target
    now = utcnow()
    if is_offer_fresh(offer, cooldown_seconds=cooldown_seconds, now=now):
        return None, False

    if platform == "16688":
        existing = db.scalar(
            select(OfferProbeRequest)
            .where(
                OfferProbeRequest.offer_id == offer.id,
                OfferProbeRequest.platform == "16688",
                OfferProbeRequest.status.in_(("pending", "claimed")),
            )
            .order_by(OfferProbeRequest.id.desc())
            .limit(1)
        )
    else:
        existing = db.scalar(
            select(OfferProbeRequest)
            .where(
                OfferProbeRequest.platform == "ldxp",
                OfferProbeRequest.target_key == target_key,
                OfferProbeRequest.status.in_(("pending", "claimed")),
            )
            .order_by(OfferProbeRequest.id.desc())
            .limit(1)
        )
    if existing is not None:
        if priority < existing.priority:
            existing.priority = priority
            existing.updated_at = now
        return existing, False

    # Global queue backpressure: never allow unbounded probe bursts to flood detector/upstream.
    active_total = int(
        db.scalar(
            select(func.count(OfferProbeRequest.id)).where(
                OfferProbeRequest.platform == platform,
                OfferProbeRequest.status.in_(("pending", "claimed")),
            )
        )
        or 0
    )
    if active_total >= max_pending_total:
        return None, False
    if priority <= 1:
        active_p1 = int(
            db.scalar(
                select(func.count(OfferProbeRequest.id)).where(
                    OfferProbeRequest.platform == platform,
                    OfferProbeRequest.priority <= 1,
                    OfferProbeRequest.status.in_(("pending", "claimed")),
                )
            )
            or 0
        )
        if active_p1 >= max_pending_priority1:
            return None, False

    probe = OfferProbeRequest(
        offer_id=offer.id,
        platform=platform,
        target_key=target_key,
        priority=priority,
        status="pending",
        created_at=now,
        updated_at=now,
    )
    db.add(probe)
    db.flush()
    return probe, True


def claim_offer_probes(
    db: Session,
    *,
    platform: str = "16688",
    limit: int = 5,
    lease_seconds: int = 60,
) -> list[OfferProbeRequest]:
    if not _probe_table_exists(db):
        return []
    now = utcnow()
    lease_until = now + timedelta(seconds=lease_seconds)
    claimable = or_(
        OfferProbeRequest.status == "pending",
        and_(
            OfferProbeRequest.status == "claimed",
            or_(OfferProbeRequest.lease_expires_at.is_(None), OfferProbeRequest.lease_expires_at <= now),
        ),
    )
    rows = list(
        db.scalars(
            select(OfferProbeRequest)
            .where(OfferProbeRequest.platform == platform, claimable)
            .order_by(OfferProbeRequest.priority.asc(), OfferProbeRequest.created_at.asc(), OfferProbeRequest.id.asc())
            .with_for_update(skip_locked=True)
            .limit(limit)
        )
    )
    for row in rows:
        row.status = "claimed"
        row.lease_expires_at = lease_until
        row.updated_at = now
    db.commit()
    return rows


def apply_offer_probe_result(
    db: Session,
    probe_id: int,
    *,
    status: str,
    stock_status: str | None = None,
    stock_count: int | None = None,
    price: Decimal | None = None,
    error: str = "",
    expected_lease_expires_at: datetime | None = None,
) -> dict[str, Any]:
    probe = db.get(OfferProbeRequest, probe_id)
    if probe is None:
        raise LookupError("offer probe request not found")

    now = utcnow()
    final_status = "done" if status == "done" else "failed"
    valid_count = stock_count if (stock_count is not None and stock_count >= 0) else None
    valid_price = (
        price
        if (price is not None and price.is_finite() and Decimal("0") < price <= Decimal("1000000"))
        else None
    )

    current_lease = _as_utc(probe.lease_expires_at)
    expected_lease = _as_utc(expected_lease_expires_at)
    if (
        probe.status != "claimed"
        or current_lease is None
        or current_lease < now
        or (expected_lease is not None and current_lease != expected_lease)
    ):
        db.rollback()
        return {
            "ok": False,
            "stale": True,
            "probe_id": probe_id,
            "offer_id": probe.offer_id,
            "status": probe.status,
            "offer_updated": False,
        }

    # Atomically claim completion only if the exact active, unexpired lease is still held (CAS fence).
    transition = db.execute(
        update(OfferProbeRequest)
        .where(
            OfferProbeRequest.id == probe_id,
            OfferProbeRequest.status == "claimed",
            OfferProbeRequest.lease_expires_at == probe.lease_expires_at,
            OfferProbeRequest.lease_expires_at >= now,
        )
        .values(
            status=final_status,
            lease_expires_at=None,
            result_stock_status=stock_status,
            result_stock_count=valid_count,
            result_price=valid_price,
            error=(error or "")[:300],
            finished_at=now,
            updated_at=now,
        )
        .execution_options(synchronize_session=False)
    )
    if (transition.rowcount or 0) != 1:
        db.rollback()
        return {
            "ok": False,
            "stale": True,
            "probe_id": probe_id,
            "offer_id": probe.offer_id,
            "status": probe.status,
            "offer_updated": False,
        }

    offer_updated = False
    if final_status == "done" and stock_status in {"in_stock", "out_of_stock", "unavailable", "unknown"}:
        offer = db.get(Offer, probe.offer_id)
        if offer is not None:
            offer_obs = _as_utc(offer.observed_at)
            probe_created = _as_utc(probe.created_at)
            # Never overwrite an offer that was already refreshed by a newer scan/publish.
            if offer_obs is None or probe_created is None or offer_obs <= probe_created:
                new_price = valid_price if valid_price is not None else offer.price
                new_count = 0 if stock_status in {"out_of_stock", "unavailable"} else valid_count
                changed = (
                    offer.stock_status != stock_status
                    or offer.stock_count != new_count
                    or offer.price != new_price
                )
                offer.stock_status = stock_status
                offer.stock_count = new_count
                if valid_price is not None:
                    offer.price = valid_price
                offer.observed_at = now
                offer.updated_at = now
                if changed:
                    db.add(
                        OfferHistory(
                            offer_id=offer.id,
                            price=offer.price,
                            currency=offer.currency or "CNY",
                            stock_count=offer.stock_count,
                            stock_status=offer.stock_status,
                            observed_at=now,
                        )
                    )
                offer_updated = True
    db.commit()
    if offer_updated:
        from .catalog import clear_public_read_caches
        # Probes can arrive every few seconds. Daily trends retain their
        # published-snapshot/TTL cadence; admin visibility edits still clear them.
        clear_public_read_caches(clear_history=False)
    return {"ok": True, "probe_id": probe_id, "offer_id": probe.offer_id, "status": final_status, "offer_updated": offer_updated}


def _latest_published_snapshot_id(db: Session) -> int | None:
    return db.scalar(
        select(CatalogSnapshot.id)
        .where(CatalogSnapshot.published_at.is_not(None))
        .order_by(CatalogSnapshot.id.desc())
        .limit(1)
    )


def enqueue_hot_16688_probes(
    db: Session,
    *,
    max_offers: int = DEFAULT_HOT_16688_BATCH,
    stale_minutes: int = DEFAULT_HOT_STALE_MINUTES,
    click_hot_stale_minutes: int = DEFAULT_CLICK_HOT_STALE_MINUTES,
) -> int:
    """Enqueue click-heat tiered live probes for 16688 offers within strict global caps.

    Tier 0 (priority=1, >=5m stale): clicked in the last 2 hours, ranked by recent click heat.
    Tier 1 (priority=2, >=8m stale): clicked in the last 24 hours or low numeric stock (1..10).
    Tier 2 (priority=3, >=15m stale): cheapest top-5 in-stock offers per product.
    """
    if not _probe_table_exists(db):
        return 0
    snapshot_id = _latest_published_snapshot_id(db)
    if snapshot_id is None:
        return 0
    now = utcnow()
    hot_stale_cutoff = now - timedelta(minutes=min(click_hot_stale_minutes, stale_minutes))
    normal_stale_cutoff = now - timedelta(minutes=stale_minutes)
    backfill_stale_cutoff = now - timedelta(minutes=max(DEFAULT_BACKFILL_STALE_MINUTES, stale_minutes))
    click_2h_cutoff = now - timedelta(hours=2)
    click_24h_cutoff = now - timedelta(hours=24)

    click_rows = db.execute(
        select(OfferClick.offer_id, func.count(OfferClick.id),
               func.count(OfferClick.id).filter(OfferClick.created_at >= click_2h_cutoff))
        .where(OfferClick.offer_id.is_not(None), OfferClick.created_at >= click_24h_cutoff)
        .group_by(OfferClick.offer_id)
    ).all()
    clicks_24h = {int(offer_id): int(day_count) for offer_id, day_count, _ in click_rows}
    clicks_2h = {int(offer_id): int(hot_count) for offer_id, _, hot_count in click_rows}

    eligible = (
        select(Offer.id, Offer.observed_at)
        .join(Shop, Offer.shop_id == Shop.id)
        .join(Product, Offer.product_id == Product.id)
        .where(
            Offer.snapshot_id == snapshot_id, Offer.active.is_(True), Offer.approved.is_(True),
            Shop.is_visible.is_(True), Shop.platform == "16688",
            or_(Shop.status.is_(None), Shop.status != "closed"),
            or_(Offer.stock_status.is_(None), Offer.stock_status != "unavailable"),
            Product.is_visible.is_(True), Offer.observed_at < hot_stale_cutoff,
        ).cte("hot_eligible").prefix_with("MATERIALIZED", dialect="postgresql")
    )
    # Materialize the eligible ID/time pairs before sorting. Otherwise LIMIT
    # encourages PostgreSQL to walk the entire oldest-observation index and
    # repeatedly visit unrelated snapshot/platform rows to find 1,500 hits.
    candidates = (
        select(eligible.c.id).order_by(eligible.c.observed_at.asc()).limit(1500)
        .cte("hot_candidates")
    )

    rows = list(
        db.scalars(
            select(Offer)
            .join(candidates, candidates.c.id == Offer.id)
            .options(
                load_only(Offer.id, Offer.raw_product_id, Offer.product_id, Offer.shop_id, Offer.price,
                          Offer.stock_count, Offer.stock_status, Offer.observed_at, Offer.click_count, Offer.source_url),
                joinedload(Offer.raw_product).load_only(RawProduct.source_product_key, RawProduct.source_url),
                joinedload(Offer.shop).load_only(Shop.platform, Shop.token),
            )
            .order_by(Offer.observed_at.asc())
        )
    )

    def _obs_ts(offer: Offer) -> float:
        obs = _as_utc(offer.observed_at)
        return obs.timestamp() if obs is not None else 0.0

    # Tier 0: actively clicked in the last 2 hours (fastest ~5 min cadence).
    tier0: list[Offer] = [
        offer for offer in rows
        if clicks_2h.get(offer.id, 0) > 0
    ]
    tier0.sort(
        key=lambda o: (
            -clicks_2h.get(o.id, 0),
            -clicks_24h.get(o.id, 0),
            -(o.click_count or 0),
            _obs_ts(o),
        )
    )

    # Tier 1: clicked in last 24 hours, low numeric stock (1..10), or historically clicked.
    seen_ids: set[int] = {offer.id for offer in tier0}
    tier1: list[Offer] = []
    for offer in rows:
        if offer.id in seen_ids:
            continue
        obs = _as_utc(offer.observed_at)
        if obs is not None and obs >= normal_stale_cutoff:
            continue
        is_low_stock = (
            offer.stock_status == "in_stock"
            and offer.stock_count is not None
            and 0 < offer.stock_count <= 10
        )
        if clicks_24h.get(offer.id, 0) > 0 or is_low_stock or (offer.click_count or 0) > 0:
            tier1.append(offer)
            seen_ids.add(offer.id)
    tier1.sort(
        key=lambda o: (
            -clicks_24h.get(o.id, 0),
            0 if (o.stock_status == "in_stock" and o.stock_count is not None and 0 < o.stock_count <= 10) else 1,
            -(o.click_count or 0),
            _obs_ts(o),
        )
    )

    # Tier 2: cheapest top-5 in-stock offers per product (backfill if budget remains).
    tier2: list[Offer] = []
    by_product: dict[int, list[Offer]] = {}
    for offer in rows:
        if offer.id in seen_ids:
            continue
        obs = _as_utc(offer.observed_at)
        if obs is not None and obs >= backfill_stale_cutoff:
            continue
        if offer.stock_status == "in_stock" and offer.price is not None and offer.price > 0 and offer.product_id is not None:
            by_product.setdefault(offer.product_id, []).append(offer)
    for product_offers in by_product.values():
        product_offers.sort(key=lambda o: (o.price or Decimal("999999"), o.id))
        for offer in product_offers[:5]:
            if offer.id not in seen_ids:
                tier2.append(offer)
                seen_ids.add(offer.id)

    # Allocate soft quotas across tiers so sustained click hotspots cannot starve
    # low-stock (Tier 1) or cheapest top-5 (Tier 2) refreshes, while spilling unused slots back.
    t0_items = [(offer, 1, click_hot_stale_minutes * 60) for offer in tier0]
    t1_items = [(offer, 2, stale_minutes * 60) for offer in tier1]
    t2_items = [(offer, 3, max(DEFAULT_BACKFILL_STALE_MINUTES, stale_minutes) * 60) for offer in tier2]

    t0_quota = max(1, int(max_offers * 0.7)) if (t1_items or t2_items) else max_offers
    t1_quota = max(1, int(max_offers * 0.2)) if t2_items else max(0, max_offers - min(len(t0_items), t0_quota))
    scheduled: list[tuple[Offer, int, int]] = []
    scheduled.extend(t0_items[:t0_quota])
    scheduled.extend(t1_items[:t1_quota])
    remaining = max(0, max_offers - len(scheduled))
    scheduled.extend(t2_items[:remaining])
    # Fill any remaining budget in priority order.
    if len(scheduled) < max_offers:
        used_ids = {offer.id for offer, _, _ in scheduled}
        for pool in (t0_items[t0_quota:], t1_items[t1_quota:], t2_items):
            for entry in pool:
                if entry[0].id not in used_ids:
                    scheduled.append(entry)
                    used_ids.add(entry[0].id)
                    if len(scheduled) >= max_offers:
                        break
            if len(scheduled) >= max_offers:
                break

    enqueued = 0
    for offer, priority, cooldown_secs in scheduled[:max_offers]:
        _, created = enqueue_offer_probe(db, offer, priority=priority, cooldown_seconds=cooldown_secs)
        if created:
            enqueued += 1
    db.commit()
    return enqueued


def select_hot_ldxp_shop_tokens(
    db: Session,
    *,
    max_shops: int = DEFAULT_HOT_LDXP_SHOPS,
    stale_minutes: int = DEFAULT_HOT_STALE_MINUTES,
) -> list[str]:
    """Select priority-queued + click-heat + low-stock LDXP shop tokens for fast refresh."""
    now = utcnow()
    stale_cutoff = now - timedelta(minutes=stale_minutes)
    click_2h_cutoff = now - timedelta(hours=2)
    click_24h_cutoff = now - timedelta(hours=24)
    tokens: list[str] = []
    seen: set[str] = set()

    def _add(token: str | None) -> None:
        cleaned = str(token or "").strip()
        if cleaned and cleaned not in seen and len(tokens) < max_shops:
            seen.add(cleaned)
            tokens.append(cleaned)

    # 1. Explicit user feedback / admin probes (priority=1 first).
    if _probe_table_exists(db):
        pending_tokens = db.scalars(
            select(OfferProbeRequest.target_key)
            .where(
                OfferProbeRequest.platform == "ldxp",
                OfferProbeRequest.status == "pending",
            )
            .order_by(OfferProbeRequest.priority.asc(), OfferProbeRequest.created_at.asc())
            .limit(max_shops * 2)
        ).all()
        for token in pending_tokens:
            _add(token)

    if len(tokens) >= max_shops:
        return tokens

    snapshot_id = _latest_published_snapshot_id(db)
    if snapshot_id is None:
        return tokens

    # 2. Recently clicked LDXP shops (2h window first, then 24h window), only if stale.
    stale_ldxp_shop_ids = set(
        db.scalars(
            select(Offer.shop_id)
            .join(Shop, Offer.shop_id == Shop.id)
            .where(
                Offer.snapshot_id == snapshot_id,
                Offer.active.is_(True),
                Offer.approved.is_(True),
                Shop.platform == "ldxp",
                Shop.is_visible.is_(True),
                or_(Shop.status.is_(None), Shop.status != "closed"),
                Offer.observed_at < stale_cutoff,
            )
            .distinct()
        ).all()
    )
    if not stale_ldxp_shop_ids:
        return tokens

    for cutoff in (click_2h_cutoff, click_24h_cutoff):
        if len(tokens) >= max_shops:
            break
        clicked_shops = db.execute(
            select(Shop.token, func.count(OfferClick.id).label("cnt"))
            .join(OfferClick, OfferClick.shop_id == Shop.id)
            .where(
                Shop.id.in_(stale_ldxp_shop_ids),
                OfferClick.created_at >= cutoff,
            )
            .group_by(Shop.id, Shop.token)
            .order_by(func.count(OfferClick.id).desc(), Shop.id.asc())
            .limit(max_shops * 2)
        ).all()
        for row in clicked_shops:
            _add(row[0])
            if len(tokens) >= max_shops:
                break

    if len(tokens) >= max_shops:
        return tokens

    # 3. Low numeric stock (1..10) or historically clicked LDXP shops in current snapshot.
    hot_rows = db.execute(
        select(Shop.token, Offer.stock_count, Offer.click_count, Offer.price, Offer.observed_at)
        .join(Offer, Offer.shop_id == Shop.id)
        .where(
            Offer.snapshot_id == snapshot_id,
            Offer.active.is_(True),
            Offer.approved.is_(True),
            Shop.id.in_(stale_ldxp_shop_ids),
            Offer.stock_status == "in_stock",
            Offer.observed_at < stale_cutoff,
            or_(
                and_(Offer.stock_count.is_not(None), Offer.stock_count > 0, Offer.stock_count <= 10),
                Offer.click_count > 0,
            ),
        )
        .order_by(
            Offer.click_count.desc(),
            Offer.observed_at.asc(),
        )
        .limit(max_shops * 4)
    ).all()
    for row in hot_rows:
        _add(row[0])
        if len(tokens) >= max_shops:
            break
    return tokens


def mark_ldxp_probes_done(db: Session, observed_by_shop: dict[str, datetime]) -> int:
    """A late publication must not acknowledge requests newer than its observations."""
    if not observed_by_shop or not _probe_table_exists(db):
        return 0
    now = utcnow()
    eligible = (
        OfferProbeRequest.platform == "ldxp",
        or_(
            OfferProbeRequest.status == "pending",
            and_(
                OfferProbeRequest.status == "claimed",
                OfferProbeRequest.lease_expires_at.is_not(None),
                OfferProbeRequest.lease_expires_at < now,
            ),
        ),
    )
    # The probe queue is bounded and much smaller than the full shop catalog.
    pending = db.execute(select(
        OfferProbeRequest.id, OfferProbeRequest.target_key, OfferProbeRequest.created_at,
    ).where(*eligible))
    covered = [
        row.id for row in pending
        if row.target_key in observed_by_shop
        and _as_utc(row.created_at) <= _as_utc(observed_by_shop[row.target_key])
    ]
    if not covered:
        return 0
    result = db.execute(
        update(OfferProbeRequest)
        .where(*eligible, OfferProbeRequest.id.in_(covered))
        .values(status="done", finished_at=now, updated_at=now, lease_expires_at=None)
        .execution_options(synchronize_session=False)
    )
    return int(result.rowcount or 0)


def prune_old_probe_requests(db: Session, *, keep_hours: int = 24) -> int:
    if not _probe_table_exists(db):
        return 0
    cutoff = utcnow() - timedelta(hours=keep_hours)
    rows = list(
        db.scalars(
            select(OfferProbeRequest)
            .where(
                OfferProbeRequest.status.in_(("done", "failed")),
                OfferProbeRequest.updated_at < cutoff,
            )
            .limit(1000)
        )
    )
    for row in rows:
        db.delete(row)
    if rows:
        db.commit()
    return len(rows)


async def hot_probe_scheduler_loop(session_factory) -> None:
    """Periodically enqueue priority=2 live probes for hot/low-stock 16688 offers."""
    await asyncio.sleep(HOT_PROBE_INITIAL_DELAY_SECONDS)
    while True:
        def _tick() -> tuple[int, int]:
            with session_factory() as db:
                enqueued = enqueue_hot_16688_probes(db)
                pruned = prune_old_probe_requests(db)
                return enqueued, pruned

        try:
            enqueued, pruned = await asyncio.to_thread(_tick)
            if enqueued or pruned:
                logger.info("Hot 16688 probe scheduler: enqueued=%d pruned=%d", enqueued, pruned)
        except Exception:
            logger.exception("Hot 16688 probe scheduler tick failed")
        await asyncio.sleep(HOT_PROBE_INTERVAL_SECONDS)
