from __future__ import annotations

import asyncio
import hashlib
import hmac
import html
import ipaddress
import json
import logging
import math
import re
import urllib.parse
from collections.abc import AsyncIterator, Iterator
from datetime import datetime, timedelta, timezone
from decimal import Decimal

from fastapi import APIRouter, Depends, HTTPException, Path, Query, Request, Response, status
from fastapi.routing import APIRoute
from fastapi.responses import JSONResponse
from sqlalchemy import JSON, Text, and_, case, cast, false, func, literal, or_, select, text, tuple_, update
from sqlalchemy.orm import Session, contains_eager, joinedload

from ..core.config import get_settings
from ..database import get_db
from ..models import (
    AdSlot,
    Offer,
    OfferClick,
    Product,
    RelayStation,
    Report,
    ReportRateLimit,
    Shop,
    SourceIntake,
    SystemSetting,
    User,
    UserActionLog,
)
from ..security import get_current_user, get_token_from_request, require_current_user
from sqlalchemy.exc import IntegrityError, OperationalError

from ..schemas import (
    AlipayPacketContent,
    RelaySubmissionCreate,
    AdSlotListOut,
    CatalogOfferGroupPageResponse,
    CatalogActivityResponse,
    ProductActivityPublic,
    QuoteActivityPublic,
    QuoteActivityResponse,
    PromoClickResponse,
    RelayHistoryOut,
    RelayModelCatalog,
    RelayPelicanArtworkOut,
    RelayStationListOut,
    CatalogResponse,
    CatalogSitemap,
    CatalogSnapshotPublic,
    SitemapProduct,
    SitemapSource,
    GroupOffersResponse,
    MetaResponse,
    SiteNoticeOut,
    CommunityNoticeOut,
    OfferClickResponse,
    OfferDescriptionResponse,
    OfferDetailPublic,
    OfferPublic,
    OfferGroupPageResponse,
    OfferPageResponse,
    ProductDetail,
    ProductHistoryResponse,
    PublicCorrectionPage,
    ReportCreate,
    ReportOut,
    ShopDetail,
    ShopListResponse,
    ShopRequestCreate,
    ShopRequestOut,
    CommunitySkillDetailOut,
    CommunitySkillPageOut,
    WeeklyReportListOut,
    WeeklyReportOut,
)
from ..services.click_locks import click_locks
from ..services.community_skills import (
    get_community_skill_by_slug,
    list_community_skills,
    record_community_skill_copy,
)
from ..services.promo import (
    AD_SLOTS_ENABLED_KEY,
    RELAY_HUB_ENABLED_KEY,
    alipay_packet_config,
    count_enabled_relay_stations,
    is_ad_live,
    list_enabled_relay_stations,
    list_live_ad_slots,
    setting_enabled,
)
from ..services.account_plans import canonical_product_slug
from ..services.source_intake import enqueue_submission_notifications
from ..services.relay_history import cached_relay_history, public_relay_station
from ..services.relay_icons import RelayIconBusy, get_relay_icon, make_icon_cache, read_icon_cache
from ..services.weekly_reports import WEEK_PATTERN, get_weekly_report, list_weekly_reports, parse_week
from ..services.auth import get_session_by_token, settle_session_activity
from ..services.catalog import (
    OfferFilters,
    _as_utc,
    _base_public_offer_query,
    _fresh_cutoff,
    _not_hidden,
    begin_catalog_read,
    clear_click_read_caches,
    get_product_card_page,
    get_cached_meta,
    get_cached_offer_activity,
    get_catalog_group_page,
    get_current_snapshot,
    get_group_offers,
    get_offer_description,
    get_offer_detail,
    get_product_detail,
    get_product_history,
    get_product_group_page,
    get_product_offer_page,
    get_shop_detail,
    list_public_shop_tokens,
    list_public_shops,
    get_snapshot,
    list_product_cards,
    normalize_search_key,
    put_cached_meta,
    put_cached_offer_activity,
    SnapshotNotFoundError,
)
from ..services.shop_signals import get_shop_trust_signals_for_token
from ..services.source_platform import (
    SOURCE_PLATFORM_GROUP_LABELS,
    canonical_source_platform,
    get_disabled_source_platforms,
    prepare_source_submission,
    kmdian_identity,
    public_https_url_or_empty,
    source_platform_group,
    source_platform_filter_values,
    source_platform_label,
    public_source_platform_column,
    workflow_status,
)

router = APIRouter(prefix="/api/v1", tags=["public"])


class _ClickRoute(APIRoute):
    """Hold click keys until sync endpoint workers and request cleanup finish."""

    async def handle(self, scope, receive, send):
        # Wrap handle, not get_route_handler: the request-scope dependency stack
        # is closed by the outer ASGI app, after endpoint serialization/sending.
        task = asyncio.create_task(super().handle(scope, receive, send))
        try:
            await asyncio.shield(task)
        except asyncio.CancelledError:
            if not scope.get("_click_lock_acquired"):
                task.cancel()
            try:
                await asyncio.shield(task)
            except asyncio.CancelledError:
                pass
            raise


_click_router = APIRouter(tags=["public"], route_class=_ClickRoute)
settings = get_settings()


def _catalog_db(db: Session = Depends(get_db)) -> Iterator[Session]:
    try:
        begin_catalog_read(db)
        yield db
    except OperationalError as exc:
        # A canceled read has no valid result. Let get_db roll back the
        # transaction and keep the same backoff as the public queue guard.
        if getattr(exc.orig, "sqlstate", None) != "57014":
            raise
        logging.getLogger(__name__).warning("Catalog read canceled by PostgreSQL (57014)")
        raise HTTPException(
            status_code=503,
            detail="报价查询繁忙，请稍后重试。",
            headers={"Cache-Control": "no-store", "Retry-After": "6"},
        ) from None


def _snapshot_or_404(db: Session, snapshot_id: int | None):
    try:
        return get_snapshot(db, snapshot_id)
    except SnapshotNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


def _offer_filters(
    *,
    search: str = "",
    source_platform: str = "",
    delivery_type: str = "",
    period: str = "",
    warranty: str = "",
    auto_delivery: bool | None = None,
    updated_within_hours: int | None = None,
    comparable: bool | None = None,
    exclude: str = "",
    in_stock: bool = False,
    min_price: Decimal | None = None,
    max_price: Decimal | None = None,
    sort: str = "",
) -> OfferFilters:
    return OfferFilters(
        search=search,
        source_platform=canonical_source_platform(source_platform),
        delivery_type=delivery_type,
        service_period=period,
        warranty=warranty,
        auto_delivery=auto_delivery,
        updated_within_hours=updated_within_hours,
        comparable=comparable,
        exclude=exclude,
        in_stock=in_stock,
        min_price=min_price,
        max_price=max_price,
        sort=sort,
    )


def _client_address(request: Request) -> str:
    peer = request.client.host if request.client else "unknown"
    try:
        peer_ip = ipaddress.ip_address(peer)
    except ValueError:
        return peer

    trusted_ranges = []
    for value in settings.trusted_proxy_cidrs.split(","):
        value = value.strip()
        if value:
            try:
                trusted_ranges.append(ipaddress.ip_network(value))
            except ValueError:
                continue
    if any(peer_ip in network for network in trusted_ranges):
        forwarded = request.headers.get("x-forwarded-for", "").split(",", 1)[0].strip()
        try:
            return str(ipaddress.ip_address(forwarded))
        except ValueError:
            pass
    return str(peer_ip)


def _enforce_client_rate_limit(
    request: Request,
    db: Session,
    *,
    namespace: str,
    max_requests: int,
    window_seconds: int,
    detail: str,
) -> None:
    client_key = hashlib.sha256(
        f"{settings.admin_api_key}:{namespace}:{_client_address(request)}".encode()
    ).hexdigest()
    if db.get_bind().dialect.name == "postgresql":
        lock_key = int(client_key[:16], 16)
        if lock_key >= 2**63:
            lock_key -= 2**64
        db.execute(text("SELECT pg_advisory_xact_lock(:key)"), {"key": lock_key})

    now = datetime.now(timezone.utc)
    window = timedelta(seconds=window_seconds)
    rate = db.get(ReportRateLimit, client_key)
    if rate is None:
        db.add(ReportRateLimit(client_key=client_key, window_started_at=now, request_count=1))
        # Commit immediately so the attempt is still counted when the endpoint
        # later fails validation and its transaction is rolled back/closed.
        db.commit()
        return

    started_at = rate.window_started_at
    if started_at.tzinfo is None:
        started_at = started_at.replace(tzinfo=timezone.utc)
    elapsed = now - started_at
    if elapsed >= window:
        rate.window_started_at = now
        rate.request_count = 1
        db.commit()
        return
    if rate.request_count >= max_requests:
        retry_after = max(1, math.ceil((window - elapsed).total_seconds()))
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=detail,
            headers={"Retry-After": str(retry_after)},
        )
    rate.request_count += 1
    db.commit()


def _enforce_report_rate_limit(request: Request, db: Session) -> None:
    _enforce_client_rate_limit(
        request,
        db,
        namespace="public-report",
        max_requests=settings.report_rate_limit_count,
        window_seconds=settings.report_rate_limit_window_seconds,
        detail="too many reports",
    )


@router.get("/products", response_model=CatalogResponse)
def products(
    q: str = Query(default="", max_length=100),
    platform: str = Query(default="", max_length=50),
    brand: str = Query(default="", max_length=50),
    product: str = Query(default="", max_length=160),
    products: str = Query(default="", max_length=4000),
    source_platform: str = Query(default="", max_length=50),
    product_type: str = Query(default="", max_length=60),
    tag: str = Query(default="", max_length=80),
    in_stock: bool = False,
    min_price: Decimal | None = Query(default=None, ge=0),
    max_price: Decimal | None = Query(default=None, ge=0),
    delivery_type: str = Query(default="", max_length=40),
    period: str = Query(default="", max_length=40),
    warranty: str = Query(default="", max_length=40),
    auto_delivery: bool | None = None,
    updated_within_hours: int | None = Query(default=None, ge=1, le=24 * 7),
    comparable: bool | None = None,
    exclude: str = Query(default="", max_length=200),
    snapshot: int | None = Query(default=None, ge=1),
    sort: str = Query(default="quality", pattern="^(quality|price|price_desc|updated|offers)$"),
    offset: int = Query(default=0, ge=0, le=10000),
    limit: int = Query(default=50, ge=1, le=100),
    db: Session = Depends(_catalog_db),
) -> CatalogResponse:
    product_slugs = tuple(dict.fromkeys(value.strip().casefold() for value in products.split(",") if value.strip()))
    if len(product_slugs) > 20 or any(re.fullmatch(r"[a-z0-9][a-z0-9-]{0,159}", value) is None for value in product_slugs):
        raise HTTPException(status_code=422, detail="products must contain at most 20 valid product slugs")
    current = _snapshot_or_404(db, snapshot)
    filters = _offer_filters(
        source_platform=source_platform,
        delivery_type=delivery_type,
        period=period,
        warranty=warranty,
        auto_delivery=auto_delivery,
        updated_within_hours=updated_within_hours,
        comparable=comparable,
        exclude=exclude,
        in_stock=in_stock,
        min_price=min_price,
        max_price=max_price,
    )
    catalog_args = {
        "q": q,
        "platform": brand or platform,
        "product_slug": product,
        "product_slugs": product_slugs,
        "product_type": product_type,
        "tag": tag,
        "filters": filters,
        "snapshot_id": current.id if current else None,
    }
    items, total = get_product_card_page(db, **catalog_args, sort=sort, offset=offset, limit=limit)
    return CatalogResponse(
        items=items,
        total=total,
        offer_count=sum(item.offer_count for item in items),
        in_stock_count=sum(item.in_stock_count for item in items),
        comparable_offer_count=sum(item.comparable_offer_count for item in items),
        trusted_offer_count=sum(item.trusted_offer_count for item in items),
        metrics_note="报价统计范围为当前筛选条件、当前已发布快照和当前页商品。",
        snapshot_id=current.id if current else None,
        snapshot_at=current.published_at if current else None,
    )


@router.get("/snapshot", response_model=CatalogSnapshotPublic)
def snapshot(db: Session = Depends(_catalog_db)) -> CatalogSnapshotPublic:
    current = get_current_snapshot(db)
    return CatalogSnapshotPublic(
        id=current.id if current else None,
        published_at=current.published_at if current else None,
    )


@router.get("/catalog/sitemap", response_model=CatalogSitemap)
def catalog_sitemap(db: Session = Depends(_catalog_db)) -> CatalogSitemap:
    """Resolve all product and source URLs from one public snapshot, without pricing cards."""
    current = get_current_snapshot(db)
    if current is None:
        return CatalogSitemap(snapshot_id=None, snapshot_at=None, items=[], shop_tokens=[])
    cutoff = _fresh_cutoff()
    key = ("sitemap", current.id, frozenset(get_disabled_source_platforms()))
    cached, generation = get_cached_meta(db, key)
    if cached is not None and cached[0] >= cutoff:
        return cached[1]

    source = public_source_platform_column(Shop.platform, Shop.source_url)
    collect = func.json_agg if db.get_bind().dialect.name == "postgresql" else func.json_group_array
    rows = (
        _base_public_offer_query(db, include_details=False, join_raw_product=False, snapshot=current, cutoff=cutoff)
        .join(Product, Offer.product_id == Product.id)
        .where(Product.is_visible.is_(True))
        .with_only_columns(
            Product.slug, Product.platform, source, func.count(), func.max(Offer.observed_at),
            func.min(Offer.observed_at), collect(Shop.token.distinct(), type_=JSON),
            func.coalesce(func.sum(case((Offer.is_comparable.is_(True), 1), else_=0)), 0),
        )
        .group_by(Product.slug, Product.platform, source)
        .order_by(Product.slug)
    )
    products: dict[str, SitemapProduct] = {}
    oldest = None
    shop_tokens: set[str] = set()
    for slug, brand, platform, count, latest, first, tokens, comparable_count in db.execute(rows):
        shop_tokens.update(tokens)
        oldest = min(oldest or first, first)
        if slug not in products:
            products[slug] = SitemapProduct(slug=slug, brand=brand, last_updated_at=latest)
        product = products[slug]
        product.last_updated_at = max(product.last_updated_at, latest)
        product.comparable_offer_count += int(comparable_count or 0)
        group = source_platform_group(platform)
        if group not in SOURCE_PLATFORM_GROUP_LABELS or platform not in source_platform_filter_values(group):
            continue
        # Several independent connectors can contribute to one indexable page.
        if group in product.sources:
            previous = product.sources[group]
            count += previous.offer_count
            latest = max(latest, previous.last_updated_at)
        product.sources[group] = SitemapSource(offer_count=count, last_updated_at=latest)
    result = CatalogSitemap(
        snapshot_id=current.id, snapshot_at=current.published_at, items=list(products.values()),
        shop_tokens=sorted(shop_tokens),
    )
    if oldest is not None:
        put_cached_meta(db, key, (_as_utc(oldest), result), generation=generation)
    return result


@router.get("/catalog/activity", response_model=CatalogActivityResponse)
def catalog_activity(db: Session = Depends(get_db)) -> CatalogActivityResponse:
    """Recent outbound interest per product, independent of quote snapshots.

    Count recorded events, never lifetime counters. Shop-only visits and hidden
    products are excluded; zero is returned for a visible product with no events.
    """
    end_at = datetime.now(timezone.utc)
    start_at = end_at - timedelta(days=7)
    counts = (
        select(OfferClick.product_slug, func.count(OfferClick.id).label("clicks"))
        .where(
            OfferClick.created_at >= start_at,
            OfferClick.created_at <= end_at,
            OfferClick.offer_id.is_not(None),
        )
        .group_by(OfferClick.product_slug)
        .subquery()
    )
    rows = db.execute(
        select(Product.slug, func.coalesce(counts.c.clicks, 0))
        .outerjoin(counts, counts.c.product_slug == Product.slug)
        .where(Product.is_visible.is_(True))
        .order_by(Product.slug)
    ).all()
    return CatalogActivityResponse(
        window_days=7, start_at=start_at, end_at=end_at,
        items=[ProductActivityPublic(product_slug=slug, click_count=count) for slug, count in rows],
    )


@router.get("/offers/activity", response_model=QuoteActivityResponse)
def quote_activity(
    offer_id: list[int] = Query(min_length=1, max_length=100),
    grouped: bool = True,
    db: Session = Depends(_catalog_db),
) -> QuoteActivityResponse:
    """Seven-day recorded outbound visits for the requested quotes or same-item groups."""
    if any(value < 1 for value in offer_id):
        raise HTTPException(status_code=422, detail="offer_id must be positive")
    snapshot = get_current_snapshot(db)
    cache_key = (
        snapshot.id if snapshot is not None else None,
        frozenset(get_disabled_source_platforms()),
        bool(grouped),
        tuple(sorted(set(offer_id))),
    )
    cached, cache_generation = get_cached_offer_activity(db, cache_key)
    if cached is not None:
        return cached

    end_at = datetime.now(timezone.utc)
    start_at = end_at - timedelta(days=7)
    # Use the catalogue's fingerprint fallback; empty fingerprints are separate offers.
    fingerprint = func.coalesce(func.nullif(Offer.item_fingerprint, ""), literal("offer-") + cast(Offer.id, Text))
    group_key = fingerprint if grouped else Offer.id
    base = (
        _base_public_offer_query(db, include_details=False, join_raw_product=False, snapshot=snapshot)
        .join(Product, Offer.product_id == Product.id)
        .where(Product.is_visible.is_(True))
    )
    targets = db.execute(
        base.where(Offer.id.in_(offer_id))
        .with_only_columns(Offer.id, Offer.product_id, Offer.item_fingerprint, group_key, maintain_column_froms=True)
    ).all()
    counts: dict[tuple[int | None, Any], int] = {}
    if targets:
        if not grouped:
            match_predicate = Offer.id.in_([row[0] for row in targets])
        else:
            fp_pairs = {(row[1], row[2]) for row in targets if row[2]}
            fallback_ids = [row[0] for row in targets if not row[2]]
            clauses = []
            if fp_pairs:
                clauses.append(
                    and_(
                        Offer.item_fingerprint.in_({fp for _, fp in fp_pairs}),
                        tuple_(Offer.product_id, Offer.item_fingerprint).in_(fp_pairs),
                    )
                )
            if fallback_ids:
                clauses.append(
                    and_(
                        or_(Offer.item_fingerprint.is_(None), Offer.item_fingerprint == ""),
                        Offer.id.in_(fallback_ids),
                    )
                )
            match_predicate = or_(*clauses) if len(clauses) > 1 else clauses[0]
        rows = db.execute(
            base.join(OfferClick, OfferClick.offer_id == Offer.id)
            .where(
                match_predicate,
                OfferClick.product_slug == Product.slug,
                OfferClick.created_at >= start_at,
                OfferClick.created_at <= end_at,
            )
            .with_only_columns(Offer.product_id, group_key, func.count(OfferClick.id), maintain_column_froms=True)
            .group_by(Offer.product_id, group_key)
        ).all()
        counts = {(product_id, key): int(count or 0) for product_id, key, count in rows}
    result = QuoteActivityResponse(
        window_days=7, start_at=start_at, end_at=end_at,
        items=[QuoteActivityPublic(offer_id=oid, click_count=counts.get((product_id, key), 0)) for oid, product_id, _, key in targets],
    )
    put_cached_offer_activity(db, cache_key, result, generation=cache_generation)
    return result


@router.get("/catalog/groups", response_model=CatalogOfferGroupPageResponse)
def catalog_groups(
    q: str = Query(default="", max_length=100),
    platform: str = Query(default="", max_length=50),
    brand: str = Query(default="", max_length=50),
    product: str = Query(default="", max_length=160),
    source_platform: str = Query(default="", max_length=50),
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=30, ge=1, le=100),
    delivery_type: str = Query(default="", max_length=40),
    period: str = Query(default="", max_length=40),
    warranty: str = Query(default="", max_length=40),
    auto_delivery: bool | None = None,
    updated_within_hours: int | None = Query(default=None, ge=1, le=24 * 7),
    comparable: bool | None = None,
    exclude: str = Query(default="", max_length=200),
    in_stock: bool = False,
    min_price: Decimal | None = Query(default=None, ge=0),
    max_price: Decimal | None = Query(default=None, ge=0),
    sort: str = Query(default="", pattern="^(|default|relevance|price|price_asc|price_desc|updated|heat)$"),
    snapshot: int | None = Query(default=None, ge=1),
    db: Session = Depends(_catalog_db),
) -> CatalogOfferGroupPageResponse:
    current = _snapshot_or_404(db, snapshot)
    items, total, offer_total, in_stock_count, comparable_offer_count, trusted_offer_count, last_updated_at = get_catalog_group_page(
        db,
        q=q,
        platform=brand or platform,
        product_slug=product,
        offset=offset,
        limit=limit,
        filters=_offer_filters(
            source_platform=source_platform,
            delivery_type=delivery_type,
            period=period,
            warranty=warranty,
            auto_delivery=auto_delivery,
            updated_within_hours=updated_within_hours,
            comparable=comparable,
            exclude=exclude,
            in_stock=in_stock,
            min_price=min_price,
            max_price=max_price,
            sort=sort,
        ),
        snapshot=current,
    )
    return CatalogOfferGroupPageResponse(
        items=items,
        total=total,
        offer_total=offer_total,
        in_stock_count=in_stock_count,
        comparable_offer_count=comparable_offer_count,
        trusted_offer_count=trusted_offer_count,
        last_updated_at=last_updated_at,
        snapshot_id=current.id if current else None,
        snapshot_at=current.published_at if current else None,
    )


@router.get("/products/{slug}", response_model=ProductDetail)
def product_detail(
    slug: str,
    q: str = Query(default="", max_length=100),
    source_platform: str = Query(default="", max_length=50),
    delivery_type: str = Query(default="", max_length=40),
    period: str = Query(default="", max_length=40),
    warranty: str = Query(default="", max_length=40),
    auto_delivery: bool | None = None,
    updated_within_hours: int | None = Query(default=None, ge=1, le=24 * 7),
    comparable: bool | None = None,
    exclude: str = Query(default="", max_length=200),
    in_stock: bool = False,
    min_price: Decimal | None = Query(default=None, ge=0),
    max_price: Decimal | None = Query(default=None, ge=0),
    sort: str = Query(default="", pattern="^(|default|relevance|price|price_asc|price_desc|updated|heat)$"),
    snapshot: int | None = Query(default=None, ge=1),
    db: Session = Depends(_catalog_db),
) -> ProductDetail:
    current = _snapshot_or_404(db, snapshot)
    result = get_product_detail(
        db,
        slug,
        filters=_offer_filters(
            search=q,
            source_platform=source_platform,
            delivery_type=delivery_type,
            period=period,
            warranty=warranty,
            auto_delivery=auto_delivery,
            updated_within_hours=updated_within_hours,
            comparable=comparable,
            exclude=exclude,
            in_stock=in_stock,
            min_price=min_price,
            max_price=max_price,
            sort=sort,
        ),
        snapshot_id=current.id if current else None,
    )
    if result is None:
        raise HTTPException(status_code=404, detail="product not found")
    return result


@router.get("/products/{slug}/history", response_model=ProductHistoryResponse)
def product_history(
    slug: str,
    source_platform: str = Query(default="", max_length=50),
    db: Session = Depends(get_db),
) -> ProductHistoryResponse:
    from ..services.catalog_snapshot import SnapshotPending
    if not get_settings().catalog_snapshot_dir:
        begin_catalog_read(db)
    try:
        result = get_product_history(
            db, slug, source_platform=_offer_filters(source_platform=source_platform).source_platform,
        )
    except SnapshotPending:
        return JSONResponse(status_code=202, content={"status": "pending"}, headers={"Retry-After": "5", "Cache-Control": "no-store"})
    if result is None:
        raise HTTPException(status_code=404, detail="product not found")
    return result


@router.get("/products/{slug}/offers", response_model=OfferPageResponse)
def product_offers(
    slug: str,
    q: str = Query(default="", max_length=100),
    source_platform: str = Query(default="", max_length=50),
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=30, ge=1, le=100),
    delivery_type: str = Query(default="", max_length=40),
    period: str = Query(default="", max_length=40),
    warranty: str = Query(default="", max_length=40),
    auto_delivery: bool | None = None,
    updated_within_hours: int | None = Query(default=None, ge=1, le=24 * 7),
    comparable: bool | None = None,
    exclude: str = Query(default="", max_length=200),
    in_stock: bool = False,
    min_price: Decimal | None = Query(default=None, ge=0),
    max_price: Decimal | None = Query(default=None, ge=0),
    sort: str = Query(default="", pattern="^(|default|relevance|price|price_asc|price_desc|updated|heat)$"),
    snapshot: int | None = Query(default=None, ge=1),
    db: Session = Depends(_catalog_db),
) -> OfferPageResponse:
    current = _snapshot_or_404(db, snapshot)
    items = get_product_offer_page(
        db,
        slug,
        offset=offset,
        limit=limit,
        filters=_offer_filters(
            search=q, source_platform=source_platform, delivery_type=delivery_type,
            period=period, warranty=warranty, auto_delivery=auto_delivery,
            updated_within_hours=updated_within_hours, comparable=comparable,
            exclude=exclude, in_stock=in_stock, min_price=min_price, max_price=max_price,
            sort=sort,
        ),
        snapshot_id=current.id if current else None,
    )
    if items is None:
        raise HTTPException(status_code=404, detail="product not found")
    return OfferPageResponse(items=items)


@router.get("/products/{slug}/groups", response_model=OfferGroupPageResponse)
def product_groups(
    slug: str,
    q: str = Query(default="", max_length=100),
    source_platform: str = Query(default="", max_length=50),
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=30, ge=1, le=100),
    delivery_type: str = Query(default="", max_length=40),
    period: str = Query(default="", max_length=40),
    warranty: str = Query(default="", max_length=40),
    auto_delivery: bool | None = None,
    updated_within_hours: int | None = Query(default=None, ge=1, le=24 * 7),
    comparable: bool | None = None,
    exclude: str = Query(default="", max_length=200),
    in_stock: bool = False,
    min_price: Decimal | None = Query(default=None, ge=0),
    max_price: Decimal | None = Query(default=None, ge=0),
    sort: str = Query(default="", pattern="^(|default|relevance|price|price_asc|price_desc|updated|heat)$"),
    snapshot: int | None = Query(default=None, ge=1),
    db: Session = Depends(_catalog_db),
) -> OfferGroupPageResponse:
    product = db.scalar(select(Product).where(Product.slug == canonical_product_slug(slug), Product.is_visible.is_(True)))
    if product is None:
        raise HTTPException(status_code=404, detail="product not found")
    current = _snapshot_or_404(db, snapshot)
    items, total, offer_total = get_product_group_page(
        db,
        product.id,
        offset=offset,
        limit=limit,
        filters=_offer_filters(
            search=q,
            source_platform=source_platform,
            delivery_type=delivery_type,
            period=period,
            warranty=warranty,
            auto_delivery=auto_delivery,
            updated_within_hours=updated_within_hours,
            comparable=comparable,
            exclude=exclude,
            in_stock=in_stock,
            min_price=min_price,
            max_price=max_price,
            sort=sort,
        ),
        snapshot=current,
    )
    return OfferGroupPageResponse(
        items=items,
        total=total,
        offer_total=offer_total,
        snapshot_id=current.id if current else None,
    )


@router.get("/products/{slug}/groups/{fingerprint}", response_model=GroupOffersResponse)
def product_group_offers(
    slug: str,
    fingerprint: str,
    q: str = Query(default="", max_length=100),
    currency: str = Query(default="", min_length=0, max_length=10),
    source_platform: str = Query(default="", max_length=50),
    delivery_type: str = Query(default="", max_length=40),
    period: str = Query(default="", max_length=40),
    warranty: str = Query(default="", max_length=40),
    auto_delivery: bool | None = None,
    updated_within_hours: int | None = Query(default=None, ge=1, le=24 * 7),
    comparable: bool | None = None,
    exclude: str = Query(default="", max_length=200),
    in_stock: bool = False,
    min_price: Decimal | None = Query(default=None, ge=0),
    max_price: Decimal | None = Query(default=None, ge=0),
    sort: str = Query(default="", pattern="^(|default|relevance|price|price_asc|price_desc|updated|heat)$"),
    snapshot: int | None = Query(default=None, ge=1),
    db: Session = Depends(_catalog_db),
) -> GroupOffersResponse:
    if snapshot is not None:
        _snapshot_or_404(db, snapshot)
    items = get_group_offers(
        db,
        slug,
        fingerprint,
        currency=currency,
        filters=_offer_filters(
            search=q,
            source_platform=source_platform,
            delivery_type=delivery_type,
            period=period,
            warranty=warranty,
            auto_delivery=auto_delivery,
            updated_within_hours=updated_within_hours,
            comparable=comparable,
            exclude=exclude,
            in_stock=in_stock,
            min_price=min_price,
            max_price=max_price,
            sort=sort,
        ),
        snapshot_id=snapshot,
    )
    if items is None:
        raise HTTPException(status_code=404, detail="product not found")
    return GroupOffersResponse(items=items)


@router.get("/offers/{offer_id}", response_model=OfferDetailPublic)
def offer_detail(offer_id: int, db: Session = Depends(get_db)) -> OfferDetailPublic:
    if not 0 < offer_id <= 2**63 - 1:
        raise HTTPException(status_code=404, detail="offer not found")
    offer = get_offer_detail(db, offer_id)
    if offer is None:
        raise HTTPException(status_code=404, detail="offer not found")
    # Shop signals are cached per shop and snapshot, so the detail page gets
    # them without a second request or a recomputed shop offer page.
    signals = get_shop_trust_signals_for_token(db, offer.shop_token)
    return OfferDetailPublic(**offer.model_dump(), shop_signals=signals)


@router.get("/offers/{offer_id}/description", response_model=OfferDescriptionResponse)
def offer_description(offer_id: int, db: Session = Depends(get_db)) -> OfferDescriptionResponse:
    description = get_offer_description(db, offer_id)
    if description is None:
        raise HTTPException(status_code=404, detail="offer not found")
    return OfferDescriptionResponse(offer_id=offer_id, **description)


@router.get("/shops", response_model=list[str])
def shops(db: Session = Depends(_catalog_db)) -> list[str]:
    return list_public_shop_tokens(db)


@router.get("/shops/cards", response_model=ShopListResponse)
def shop_cards(
    source_platform: str = Query("", description="Filter by source platform, e.g. 16688"),
    q: str = Query("", description="Search shop name"),
    offset: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=200),
    sort: str = Query("offer_count", description="Sort: offer_count | name | last_seen"),
    db: Session = Depends(_catalog_db),
) -> ShopListResponse:
    return list_public_shops(
        db,
        source_platform=source_platform,
        q=q,
        offset=offset,
        limit=limit,
        sort=sort,
    )


@router.get("/shops/tokens", response_model=list[str])
def shop_tokens(db: Session = Depends(_catalog_db)) -> list[str]:
    """Return a flat list of shop tokens (used by sitemap and legacy callers)."""
    return list_public_shop_tokens(db)


@router.get("/shops/{token}", response_model=ShopDetail)
def shop_detail(
    token: str,
    offer_offset: int = Query(default=0, ge=0, le=10000),
    offer_limit: int = Query(default=30, ge=1, le=100),
    db: Session = Depends(_catalog_db),
) -> ShopDetail:
    result = get_shop_detail(db, token, offer_offset=offer_offset, offer_limit=offer_limit)
    if result is None:
        raise HTTPException(status_code=404, detail="shop not found")
    return result


@router.get("/alipay-packet")
def alipay_packet(response: Response, db: Session = Depends(get_db)) -> AlipayPacketContent | None:
    # Read copy, image and switches together, including for previously opened tabs.
    response.headers["Cache-Control"] = "no-store"
    values = dict(db.execute(
        select(SystemSetting.key, SystemSetting.value).where(
            SystemSetting.key.in_((AD_SLOTS_ENABLED_KEY, "alipay_packet", "alipay_packet_png"))
        )
    ).tuples().all())
    packet = alipay_packet_config(values.get("alipay_packet"))
    ads_enabled = values.get(AD_SLOTS_ENABLED_KEY, "true").strip().lower() in ("true", "1", "yes", "on")
    if not packet.enabled or not ads_enabled or not values.get("alipay_packet_png"):
        return None
    return AlipayPacketContent(**packet.model_dump(), png=values["alipay_packet_png"])


_META_SETTING_KEYS = (
    "alipay_packet",
    "advertise_enabled",
    "site_notice_enabled",
    "site_notice_badge",
    "site_notice_title",
    "site_notice_content",
    "site_notice_link_text",
    "site_notice_link_url",
    "community_enabled",
    "community_title",
    "community_desc",
    "community_qq_group",
    "community_qq_url",
    "community_btn_text",
    "bot_enabled",
    AD_SLOTS_ENABLED_KEY,
    RELAY_HUB_ENABLED_KEY,
)


@router.get("/meta", response_model=MetaResponse)
def meta(db: Session = Depends(_catalog_db)) -> MetaResponse:
    current = get_current_snapshot(db)
    disabled_platforms = get_disabled_source_platforms()
    cache_key = (
        current.id if current is not None else None,
        frozenset(disabled_platforms),
    )
    cached, cache_generation = get_cached_meta(db, cache_key)
    if cached is not None:
        return cached

    brands = sorted(
        value
        for value in db.scalars(
            select(Product.platform)
            .where(Product.is_visible.is_(True), Product.platform != "")
            .distinct()
        )
        if value
    )
    product_types = sorted(
        value
        for value in db.scalars(
            select(Product.product_type)
            .where(Product.is_visible.is_(True), Product.product_type != "")
            .distinct()
        )
        if value
    )
    offer_conditions = [
        Offer.active.is_(True),
        Offer.approved.is_(True),
        _not_hidden(),
        (Offer.price.is_(None) | (Offer.price > 0)),
        Shop.is_visible.is_(True),
        Product.is_visible.is_(True),
        Offer.observed_at >= datetime.now(timezone.utc) - timedelta(hours=settings.stale_offer_hours),
    ]
    if disabled_platforms:
        offer_conditions.append(Shop.platform.notin_(disabled_platforms))
    snapshot_filter = Offer.snapshot_id == current.id if current is not None else false()
    # Tags are JSON arrays. Group the repeated platform/tag combinations in
    # one scan, using text because PostgreSQL JSON lacks an equality operator.
    platform_tags = db.execute(
        select(public_source_platform_column(Shop.platform, Shop.source_url), cast(Offer.tags, Text))
        .select_from(Offer)
        .join(Shop, Offer.shop_id == Shop.id)
        .join(Product, Offer.product_id == Product.id)
        .where(*offer_conditions)
        .where(snapshot_filter)
        .distinct()
    )
    source_platform_ids = set()
    tag_values = set()
    for platform, encoded in platform_tags:
        if platform:
            source_platform_ids.add(source_platform_group(platform))
        tag_values.update(json.loads(encoded or "[]") or [])
    tags = sorted(tag_values)

    settings_map = {
        row.key: row.value
        for row in db.execute(
            select(SystemSetting.key, SystemSetting.value).where(SystemSetting.key.in_(_META_SETTING_KEYS))
        )
    }

    def _setting_bool(key: str, *, default: bool) -> bool:
        val = settings_map.get(key)
        if val is None or not str(val).strip():
            return default
        return str(val).strip().lower() in ("true", "1", "yes", "on")

    def _get_setting_val(key: str, default: str = "") -> str:
        val = settings_map.get(key)
        return val if val is not None else default

    def _public_link_or_empty(value: str, *, allow_internal: bool = False) -> str:
        cleaned = value.strip()
        if allow_internal and cleaned.startswith("/") and not cleaned.startswith("//") and "\\" not in cleaned:
            return cleaned
        return public_https_url_or_empty(cleaned)

    advertise_enabled = _setting_bool("advertise_enabled", default=False)
    notice_enabled = _setting_bool("site_notice_enabled", default=True)
    site_notice = SiteNoticeOut(
        enabled=notice_enabled,
        badge=_get_setting_val("site_notice_badge", "最新动态"),
        title=_get_setting_val("site_notice_title", "已支持 16688 平台商户比价与 Agent 开放快照"),
        content=_get_setting_val("site_notice_content", "我们新增了 16688 渠道 AI 商品实时抓取，并上线了面向 AI Agent 与开发者的全站静态只读 Feed。"),
        link_text=_get_setting_val("site_notice_link_text", "查看开发文档"),
        link_url=_public_link_or_empty(
            _get_setting_val("site_notice_link_url", "/developers"),
            allow_internal=True,
        ),
    )

    comm_enabled = _setting_bool("community_enabled", default=True)
    community_notice = CommunityNoticeOut(
        enabled=comm_enabled,
        title=_get_setting_val("community_title", "加入 AI 比价交流群"),
        desc=_get_setting_val("community_desc", "第一时间获取各大卡网最新特价、库存补货、封号避坑与 API 渠道动态。"),
        qq_group=_get_setting_val("community_qq_group", "938741334"),
        qq_url=_public_link_or_empty(_get_setting_val("community_qq_url", "")),
        btn_text=_get_setting_val("community_btn_text", "一键加入 QQ 群"),
    )

    bot_enabled = _setting_bool("bot_enabled", default=True)
    ad_slots_enabled = _setting_bool(AD_SLOTS_ENABLED_KEY, default=True)
    packet = alipay_packet_config(settings_map.get("alipay_packet"))
    relay_hub_enabled = _setting_bool(RELAY_HUB_ENABLED_KEY, default=True)

    result = MetaResponse(
        platforms=brands,
        brands=brands,
        source_platforms=[
            {"id": platform_id, "label": label}
            for platform_id, label in SOURCE_PLATFORM_GROUP_LABELS.items()
            if platform_id in source_platform_ids
        ],
        product_types=product_types,
        tags=tags,
        advertise_enabled=advertise_enabled,
        ad_slots_enabled=ad_slots_enabled,
        alipay_packet_enabled=ad_slots_enabled and packet.enabled,
        relay_hub_enabled=relay_hub_enabled,
        relay_station_count=count_enabled_relay_stations(db) if relay_hub_enabled else 0,
        bot_enabled=bot_enabled,
        site_notice=site_notice,
        community_notice=community_notice,
    )
    put_cached_meta(db, cache_key, result, generation=cache_generation)
    return result


@router.get("/corrections", response_model=PublicCorrectionPage)
def public_corrections(
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=30, ge=1, le=100),
    db: Session = Depends(get_db),
) -> PublicCorrectionPage:
    base = select(Report).where(
        Report.status == "resolved",
        Report.kind != "shop_request",
        Report.public_summary != "",
    )
    total = db.scalar(select(func.count()).select_from(base.subquery())) or 0
    rows = list(db.scalars(base.order_by(Report.resolved_at.desc(), Report.id.desc()).offset(offset).limit(limit)))
    return PublicCorrectionPage(
        items=[{
            "id": row.id,
            "offer_id": row.offer_id,
            "kind": row.kind,
            "public_summary": row.public_summary,
            "merchant_response": row.merchant_response,
            "resolved_at": row.resolved_at,
            "created_at": row.created_at,
        } for row in rows],
        total=total,
    )


@router.get("/reports/weekly", response_model=WeeklyReportListOut)
def weekly_reports(db: Session = Depends(get_db)) -> WeeklyReportListOut:
    return list_weekly_reports(db)


@router.get("/reports/weekly/{week}", response_model=WeeklyReportOut)
def weekly_report(
    week: str = Path(pattern=WEEK_PATTERN, max_length=8),
    db: Session = Depends(get_db),
) -> WeeklyReportOut:
    parsed = parse_week(week)
    report = get_weekly_report(db, parsed) if parsed is not None else None
    if report is None:
        raise HTTPException(status_code=404, detail="report not found")
    return report


def _watch_targets(value: str) -> list[tuple[str, Decimal | None]]:
    targets: list[tuple[str, Decimal | None]] = []
    for raw in value.split(","):
        raw = raw.strip()
        if not raw:
            continue
        slug, _, raw_price = raw.partition(":")
        if not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,159}", slug):
            continue
        threshold = None
        if raw_price:
            try:
                threshold = Decimal(raw_price).quantize(Decimal("0.01"))
            except Exception:
                continue
            if not threshold.is_finite() or threshold <= 0:
                continue
        targets.append((canonical_product_slug(slug), threshold))
        if len(targets) >= 20:
            break
    return targets


@router.get("/watch.atom", response_class=Response)
def watch_feed(
    targets: str = Query(
        default="",
        max_length=1000,
        description="逗号分隔的关注目标，格式为 product-slug[:目标价]，例如 chatgpt-plus:16",
    ),
    db: Session = Depends(_catalog_db),
) -> Response:
    parsed = _watch_targets(targets)
    if not parsed:
        raise HTTPException(status_code=422, detail="至少提供一个有效关注目标，请使用 targets=product-slug[:目标价]")
    now = datetime.now(timezone.utc)
    entries: list[str] = []
    latest: datetime | None = None
    slugs = tuple(dict.fromkeys(slug for slug, _ in parsed))
    cards = {card.slug: card for card in list_product_cards(db, product_slugs=slugs)}
    for slug, threshold in parsed:
        card = cards.get(slug)
        if card is None:
            continue
        updated = card.last_updated_at or now
        updated = updated if updated.tzinfo is not None else updated.replace(tzinfo=timezone.utc)
        latest = updated if latest is None else max(latest, updated)
        price = card.lowest_price
        hit = card.in_stock_count > 0 and (threshold is None or (price is not None and price <= threshold))
        state = "达到提醒条件" if hit else "持续关注"
        price_text = f"{card.price_currency} {price:.2f}" if price is not None else "暂无可信价格"
        threshold_text = f"，目标价 {card.price_currency} {threshold:.2f}" if threshold is not None else ""
        content = f"{card.display_name}：{price_text}，{card.in_stock_count} 条有货，{card.trusted_offer_count} 条可信报价{threshold_text}。状态：{state}。"
        entry_id = hashlib.sha256(f"{slug}:{card.price_currency}:{price}:{card.in_stock_count}:{threshold}:{card.last_updated_at}".encode()).hexdigest()
        url = f"{str(settings.public_site_url).rstrip('/')}/products/{urllib.parse.quote(slug)}"
        entries.append(
            "<entry>"
            f"<id>urn:ai-price-radar:{entry_id}</id>"
            f"<title>{html.escape(card.display_name)} · {html.escape(state)}</title>"
            f"<link href=\"{html.escape(url)}\"/>"
            f"<updated>{updated.isoformat()}</updated>"
            f"<content type=\"text\">{html.escape(content)}</content>"
            "</entry>"
        )
    if not entries:
        raise HTTPException(status_code=404, detail="关注产品不存在")
    feed_id = hashlib.sha256(targets.encode()).hexdigest()
    watch_url = str(settings.public_site_url).rstrip("/") + "/watchlist"
    body = (
        '<?xml version="1.0" encoding="utf-8"?>'
        '<feed xmlns="http://www.w3.org/2005/Atom">'
        f'<id>urn:ai-price-radar:watch:{feed_id}</id>'
        '<title>AI Price Memory 价格与补货关注</title>'
        f'<updated>{(latest or now).isoformat()}</updated>'
        f'<link href="{html.escape(watch_url)}"/>'
        + "".join(entries)
        + '</feed>'
    )
    return Response(content=body, media_type="application/atom+xml; charset=utf-8", headers={"Cache-Control": "public, max-age=300"})


@router.post("/reports", response_model=ReportOut, status_code=status.HTTP_201_CREATED)
def create_report(payload: ReportCreate, request: Request, db: Session = Depends(get_db)) -> Report:
    from ..services import classification_arbiter, offer_probe
    from ..services.offer_classification import extract_offer_classification_inputs

    _enforce_report_rate_limit(request, db)
    if payload.kind == "shop_request":
        raise HTTPException(status_code=422, detail="use /api/v1/shop-requests for shop applications")
    product_slug = canonical_product_slug(payload.product_slug) if payload.product_slug is not None else None
    if product_slug is not None:
        product_slug = db.scalar(
            select(Product.slug).where(Product.slug == product_slug, Product.is_visible.is_(True))
        )
        if product_slug is None:
            raise HTTPException(status_code=404, detail="product not found")

    public_offer: Offer | None = None
    if payload.offer_id is not None:
        public_offer = db.scalar(
            _base_public_offer_query(db, include_details=True)
            .join(Product, Offer.product_id == Product.id)
            .where(Offer.id == payload.offer_id, Product.is_visible.is_(True))
        )
        if public_offer is None:
            raise HTTPException(status_code=404, detail="offer not found")
        offer_product_slug = db.scalar(select(Product.slug).where(Product.id == public_offer.product_id))
        if product_slug is not None and product_slug != offer_product_slug:
            raise HTTPException(status_code=422, detail="offer does not belong to product")
        product_slug = offer_product_slug

    client_addr = (_client_address(request) or "").strip()
    reporter_hash = (
        _click_ip_hash("offer-report", client_addr)
        if client_addr and client_addr.casefold() != "unknown"
        else ""
    )
    report = Report(
        **payload.model_dump(exclude={"product_slug"}),
        product_slug=product_slug,
        reporter_hash=reporter_hash,
    )
    db.add(report)
    db.flush()

    cache_dirty = False
    if public_offer is not None:
        if payload.kind == "unavailable":
            # Immediately trigger high-priority live probe / hot LDXP rescan.
            offer_probe.enqueue_offer_probe(db, public_offer, priority=1, cooldown_seconds=30)
            window_start = datetime.now(timezone.utc) - timedelta(minutes=30)
            distinct_reporters = int(
                db.scalar(
                    select(func.count(func.distinct(Report.reporter_hash))).where(
                        Report.offer_id == public_offer.id,
                        Report.kind == "unavailable",
                        Report.created_at >= window_start,
                        Report.reporter_hash != "",
                    )
                )
                or 0
            )
            if distinct_reporters >= 2 and public_offer.stock_status == "in_stock":
                public_offer.stock_status = "unknown"
                public_offer.updated_at = datetime.now(timezone.utc)
                cache_dirty = True
        elif payload.kind == "misclassified" and public_offer.raw_product is not None:
            title, category, description, platform = extract_offer_classification_inputs(public_offer)
            content_hash = classification_arbiter.compute_classification_hash(
                title, category, description, public_offer.price, platform,
            )
            classification_arbiter.enqueue_gray_zone_decision(
                db,
                content_hash=content_hash,
                title=title,
                category=category,
                description=description,
                price=public_offer.price,
                source_platform=platform,
                rule_slug=product_slug,
                review_reasons=["user_reported_misclassified"],
                force_requeue=True,
            )

    db.commit()
    if cache_dirty:
        from ..services.catalog import clear_public_read_caches
        clear_public_read_caches()
    db.refresh(report)
    return report


@router.post("/relay-requests", response_model=ShopRequestOut, status_code=201)
def create_relay_request(
    payload: "RelaySubmissionCreate",
    request: Request,
    response: Response,
    current_user: User = Depends(require_current_user),
    db: Session = Depends(get_db),
) -> ShopRequestOut:
    from ..services.relay_monitor import configure_relay

    _enforce_report_rate_limit(request, db)
    if not current_user.email or current_user.email.casefold() != payload.contact.casefold():
        raise HTTPException(status_code=403, detail="contact email must match the verified account email")
    existing = db.scalar(select(RelayStation).where(
        (RelayStation.submission_key == payload.url) | (RelayStation.url == payload.url)
    ).order_by(RelayStation.id))
    created = existing is None
    if existing is None:
        station = RelayStation()
        values = payload.model_dump(exclude={"api_key", "contact", "note", "authorization_confirmed"})
        values.update(
            is_enabled=False, is_sponsored=False, sort_order=100,
            review_status="pending", monitor_enabled=True,
            submitted_by=current_user.id, contact_email=payload.contact,
            submission_note=payload.note, submission_key=payload.url,
        )
        try:
            configure_relay(db, station, values, payload.api_key)
        except RuntimeError:
            raise HTTPException(status_code=503, detail="凭据加密服务未配置，暂时无法接收检测密钥") from None
        db.add(station)
        try:
            db.commit()
        except IntegrityError:
            db.rollback()
            existing = db.scalar(select(RelayStation).where(RelayStation.submission_key == payload.url))
            if existing is None:
                raise
            created = False
    station = station if created else existing
    published = station.review_status == "approved" and station.is_enabled
    if not created:
        response.status_code = 200
    return ShopRequestOut(
        source_type="relay", declared_platform="relay", detected_platform="relay",
        status="submitted" if created else "already_known" if published else "already_pending",
        workflow_status="published" if published else "pending_review",
        detection_message="中转站申请会在后台「广告与中转站」审核；上线后按小时进行真实模型请求检测。",
        request_id=station.id, shop_token="",
    )


@router.post("/shop-requests", response_model=ShopRequestOut)
def create_shop_request(
    payload: ShopRequestCreate,
    request: Request,
    response: Response,
    current_user: User = Depends(require_current_user),
    db: Session = Depends(get_db),
) -> ShopRequestOut:
    _enforce_report_rate_limit(request, db)
    if not current_user.email or current_user.email.casefold() != payload.contact.casefold():
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="contact email must match the verified account email",
        )
    declared_platform = canonical_source_platform(payload.declared_platform or payload.source_type)
    try:
        submission = prepare_source_submission(payload.shop_url)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    detected_platform = "unknown"
    persisted_source_type = "unknown"
    if submission.platform == "kmdian":
        persisted_source_type = "kmdian"
    source_key = submission.source_key
    shop_url = submission.source_url
    token = submission.shop_token
    detection_message = "来源已提交，正在等待隔离检测器确认来源类型和公开契约。"
    if persisted_source_type == "kmdian":
        detection_message = "已识别卡密小店官方链接，等待平台 API 校验并自动同步商品。"
    db.add(
        UserActionLog(
            user_id=current_user.id,
            action_type="shop_request_authorization",
            action_name="确认有权提交公开来源",
            target_id=source_key[:100],
            page="/shops/submit",
            extra_data={
                "consent_version": payload.consent_version,
                "declared_platform": declared_platform,
            },
            created_at=datetime.now(timezone.utc),
        )
    )

    def build_response(
        status_value: str,
        response_status: str,
        *,
        request_id: int | None = None,
    ) -> ShopRequestOut:
        return ShopRequestOut(
            source_type=payload.source_type,
            declared_platform=declared_platform,
            detected_platform=detected_platform,
            detection_message=detection_message,
            workflow_status=workflow_status(status_value),
            status=response_status,
            request_id=request_id,
            shop_token=token,
        )

    known_shop = db.scalar(select(Shop.id).where(
        Shop.is_visible.is_(True),
        (func.lower(Shop.token) == token.lower()) | (func.lower(Shop.source_url) == shop_url.lower())
    ))
    # Platform existence alone does not establish that its quotes are public.
    # Let the authoritative KMDian publisher resolve even repeat submissions.
    if known_shop is not None and persisted_source_type != "kmdian":
        db.commit()
        return build_response("published", "already_known")

    existing = db.scalar(
        select(SourceIntake)
        .where(SourceIntake.source_key == source_key)
        .order_by(SourceIntake.id.desc())
    )
    if persisted_source_type == 'kmdian':
        matches = []
        for candidate in db.scalars(select(SourceIntake).where(SourceIntake.source_url.like('https://%kmdian.com/%')).order_by(SourceIntake.id.desc())):
            canonical = kmdian_identity(candidate.source_url)
            if canonical and canonical.source_key == source_key:
                matches.append(candidate)
        if matches:
            existing = min(matches,key=lambda row:(row.status not in {'rejected','disabled','needs_re_review'},row.source_key!=source_key,row.id))
    if existing is not None:
        db.commit()
        response_status = "already_known" if workflow_status(existing.status) == "published" else "already_pending"
        if persisted_source_type == 'kmdian':
            detected_platform = existing.detected_platform
            if response_status == 'already_known':
                detection_message = "该来源已由卡密小店平台 API 核实并收录，商品会自动同步。"
            elif existing.status == 'no_products':
                detection_message = "平台 API 已核实该来源，目前没有可公开的商品报价，后续同步会自动复查。"
            elif existing.status in {'rejected','disabled','needs_re_review'}:
                detection_message = "该申请已停止自动收录，请在原申请中查看审核结果或联系管理员。"
        return build_response(existing.status, response_status, request_id=existing.id)

    intake_values = {
        "source_type": persisted_source_type,
        "declared_platform": declared_platform,
        "detected_platform": detected_platform,
        "source_key": source_key,
        "source_url": shop_url,
        "shop_name": payload.shop_name.strip(),
        "submitted_by": current_user.id,
        "contact_email": payload.contact.strip(),
        "note": payload.note.strip(),
        "origin": "manual",
        "status": "submitted",
    }
    dialect = db.get_bind().dialect.name
    if dialect == "postgresql":
        from sqlalchemy.dialects.postgresql import insert

        insert_result = db.execute(
            insert(SourceIntake)
            .values(**intake_values)
            .on_conflict_do_nothing(index_elements=["source_type", "source_key"])
        )
        intake = db.scalar(
            select(SourceIntake).where(
                SourceIntake.source_type == persisted_source_type,
                SourceIntake.source_key == source_key,
            )
        )
        if insert_result.rowcount == 0:
            db.commit()
            existing_status = intake.status if intake else "submitted"
            response_status = "already_known" if workflow_status(existing_status) == "published" else "already_pending"
            return build_response(existing_status, response_status, request_id=intake.id if intake else None)
    elif dialect == "sqlite":
        from sqlalchemy.dialects.sqlite import insert

        insert_result = db.execute(
            insert(SourceIntake)
            .values(**intake_values)
            .on_conflict_do_nothing(index_elements=["source_type", "source_key"])
        )
        intake = db.scalar(
            select(SourceIntake).where(
                SourceIntake.source_type == persisted_source_type,
                SourceIntake.source_key == source_key,
            )
        )
        if insert_result.rowcount == 0:
            db.commit()
            existing_status = intake.status if intake else "submitted"
            response_status = "already_known" if workflow_status(existing_status) == "published" else "already_pending"
            return build_response(existing_status, response_status, request_id=intake.id if intake else None)
    else:
        intake = SourceIntake(**intake_values)
        db.add(intake)
        db.flush()
    if intake is None:
        raise HTTPException(status_code=500, detail="failed to create source intake")
    enqueue_submission_notifications(db, intake)
    db.commit()
    db.refresh(intake)
    response.status_code = status.HTTP_201_CREATED
    return build_response("submitted", "submitted", request_id=intake.id)


@router.get("/skills", response_model=CommunitySkillPageOut)
def public_community_skills(
    kind: str = Query(default="", max_length=40),
    tag: str = Query(default="", max_length=50),
    model: str = Query(default="", max_length=50),
    q: str = Query(default="", max_length=100),
    sort: str = Query(default="newest", max_length=20),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    db: Session = Depends(get_db),
) -> CommunitySkillPageOut:
    k = kind if isinstance(kind, str) else ""
    t = tag if isinstance(tag, str) else ""
    m = model if isinstance(model, str) else ""
    query_str = q if isinstance(q, str) else ""
    s = sort if isinstance(sort, str) else "newest"
    p = page if isinstance(page, int) else 1
    ps = page_size if isinstance(page_size, int) else 20
    return list_community_skills(
        db,
        kind=k or None,
        tag=t or None,
        model=m or None,
        search=query_str or None,
        sort=s,
        page=p,
        page_size=ps,
        visible_only=True,
    )



@router.get("/skills/{slug}", response_model=CommunitySkillDetailOut)
def public_community_skill_detail(
    slug: str,
    db: Session = Depends(get_db),
) -> CommunitySkillDetailOut:
    skill = get_community_skill_by_slug(db, slug, visible_only=True, increment_view=False)
    if not skill:
        raise HTTPException(status_code=404, detail="skill not found")
    return skill


@router.post("/skills/{slug}/copy")
def public_community_skill_copy(
    slug: str,
    db: Session = Depends(get_db),
):
    if not record_community_skill_copy(db, slug):
        raise HTTPException(status_code=404, detail="skill not found")
    return {"status": "ok"}


@router.post("/skills/{slug}/view")
def public_community_skill_view(slug: str, db: Session = Depends(get_db)):
    skill = get_community_skill_by_slug(db, slug, visible_only=True, increment_view=True)
    if not skill:
        raise HTTPException(status_code=404, detail="skill not found")
    return {"view_count": skill.view_count, "copy_count": skill.copy_count}


def _click_ip_hash(namespace: str, client_ip: str) -> str:
    return hmac.new(
        settings.session_secret_key.encode("utf-8"),
        f"{namespace}:{client_ip}".encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()[:32]


async def _offer_click_lock(offer_id: int, request: Request) -> AsyncIterator[None]:
    key = ("offer-click", str(offer_id), _click_ip_hash("offer-click", _client_address(request)))
    async with click_locks.hold(key):
        request.scope["_click_lock_acquired"] = True
        yield


async def _shop_click_lock(token: str, request: Request) -> AsyncIterator[None]:
    key = ("shop-click", token, _click_ip_hash("shop-click", _client_address(request)))
    async with click_locks.hold(key):
        request.scope["_click_lock_acquired"] = True
        yield


def _settle_click_user_activity(db: Session, request: Request, current_user: User | None, now: datetime) -> None:
    """Settle online-duration accounting and atomically bump the user click counter."""
    if not current_user:
        return
    token = get_token_from_request(request)
    session = get_session_by_token(db, token) if token else None
    settle_session_activity(db, current_user, session, now=now)
    db.execute(
        update(User)
        .where(User.id == current_user.id)
        .values(button_click_count=User.button_click_count + 1)
    )


_CLICK_CONTEXT_MAX_BODY = 2048
_CLICK_CONTEXT_MAX_QUERY = 100
_CLICK_CONTEXT_MAX_POSITION = 500


def _valid_click_context(query: object, position: object) -> dict[str, object] | None:
    """Validate an optional search-result context; anything malformed is ignored."""
    if isinstance(position, str) and position.isascii() and position.isdigit() and len(position) <= 3:
        position = int(position)
    if (
        not isinstance(query, str) or not query.strip() or len(query) > _CLICK_CONTEXT_MAX_QUERY
        or type(position) is not int or not 1 <= position <= _CLICK_CONTEXT_MAX_POSITION
    ):
        return None
    normalized = normalize_search_key(query)
    return {"q": normalized, "position": position} if normalized else None


async def _offer_click_search_context(request: Request) -> dict[str, object] | None:
    """Read ``{"q", "position"}`` from the JSON body or the query string.

    The click itself is always recorded; an invalid or missing context only
    means the click carries no search attribution.
    """
    params = request.query_params
    if "q" in params or "position" in params:
        return _valid_click_context(params.get("q"), params.get("position"))
    body = await request.body()
    if not body or len(body) > _CLICK_CONTEXT_MAX_BODY:
        return None
    try:
        payload = json.loads(body)
    except (ValueError, UnicodeDecodeError):
        return None
    if not isinstance(payload, dict):
        return None
    return _valid_click_context(payload.get("q"), payload.get("position"))


# Route-level dependencies run before parameter dependencies, including auth.
# Keep this lock first: waiting requests must not hold a DB connection. Default
# request scope also closes the DB dependency before releasing the click lock.
@_click_router.post(
    "/offers/{offer_id}/click",
    response_model=OfferClickResponse,
    dependencies=[Depends(_offer_click_lock)],
)
def record_offer_click(
    offer_id: int,
    request: Request,
    # Read the optional body before auth/DB dependencies hold a connection.
    search_context: dict[str, object] | None = Depends(_offer_click_search_context),
    current_user: User | None = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> OfferClickResponse:
    offer = db.scalar(
        _base_public_offer_query(db, include_details=False, join_raw_product=False)
        .join(Product, Offer.product_id == Product.id)
        .options(contains_eager(Offer.product))
        .where(Offer.id == offer_id, Product.is_visible.is_(True))
    )
    if not offer:
        raise HTTPException(status_code=404, detail="offer not found")

    client_ip = _client_address(request)
    ip_hash = _click_ip_hash("offer-click", client_ip)
    user_agent = (request.headers.get("user-agent") or "")[:500]
    now = datetime.now(timezone.utc)

    # The route dependency already owns this offer/IP lock. Compute the sliding
    # window here, after any lock wait and authentication have finished.
    debounce_cutoff = now - timedelta(seconds=60)
    existing_click = db.scalar(
        select(OfferClick.id).where(
            OfferClick.offer_id == offer.id,
            OfferClick.ip_hash == ip_hash,
            OfferClick.created_at >= debounce_cutoff,
        ).limit(1)
    )

    if existing_click:
        return OfferClickResponse(
            success=True,
            recorded=False,
            click_count=int(offer.click_count or 0),
        )

    product_slug = offer.product.slug if offer.product else None
    user_id = current_user.id if current_user else None
    click = OfferClick(
        offer_id=offer.id,
        shop_id=offer.shop_id,
        user_id=user_id,
        product_slug=product_slug,
        ip_hash=ip_hash,
        user_agent=user_agent,
    )
    db.add(click)
    # Return the increment from this transaction; a post-commit refresh borrows
    # another connection and can observe a later request's count instead.
    click_count = db.execute(
        update(Offer)
        .where(Offer.id == offer.id)
        .values(click_count=Offer.click_count + 1)
        .returning(Offer.click_count)
        .execution_options(synchronize_session=False)
    ).scalar_one()

    _settle_click_user_activity(db, request, current_user, now)

    extra_data: dict[str, object] = {"shop_id": offer.shop_id, "price": str(offer.price) if offer.price else None}
    if search_context is not None:
        # Query-level popularity aggregates these per (product, item group);
        # ip_hash lets it count one visitor once per group and day.
        extra_data.update(
            search_context,
            product_id=offer.product_id,
            fingerprint=offer.item_fingerprint or f"offer-{offer.id}",
            ip_hash=ip_hash,
        )
    db.add(
        UserActionLog(
            user_id=user_id,
            action_type="offer_click",
            action_name="去购买 (商品直达)",
            target_id=str(offer.id),
            page=f"/products/{product_slug}" if product_slug else "/",
            ip_address=client_ip,
            user_agent=user_agent,
            extra_data=extra_data,
            created_at=now,
        )
    )

    db.commit()
    clear_click_read_caches()

    return OfferClickResponse(
        success=True,
        recorded=True,
        click_count=int(click_count),
    )


@_click_router.post(
    "/shops/{token}/click",
    response_model=OfferClickResponse,
    dependencies=[Depends(_shop_click_lock)],
)
def record_shop_click(
    token: str,
    request: Request,
    current_user: User | None = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> OfferClickResponse:
    shop = db.scalar(select(Shop).where(Shop.token == token, Shop.is_visible.is_(True)))
    if not shop:
        raise HTTPException(status_code=404, detail="shop not found")
    public_offer_id = db.scalar(
        _base_public_offer_query(db, include_details=False, join_raw_product=False)
        .where(Offer.shop_id == shop.id)
        .limit(1)
    )
    if public_offer_id is None:
        raise HTTPException(status_code=404, detail="shop not found")

    client_ip = _client_address(request)
    ip_hash = _click_ip_hash("shop-click", client_ip)
    user_agent = (request.headers.get("user-agent") or "")[:500]
    now = datetime.now(timezone.utc)

    # The route dependency owns this shop/IP key before auth or DB checkout.
    debounce_cutoff = now - timedelta(seconds=60)
    existing_click = db.scalar(
        select(OfferClick.id).where(
            OfferClick.shop_id == shop.id,
            OfferClick.offer_id.is_(None),
            OfferClick.ip_hash == ip_hash,
            OfferClick.created_at >= debounce_cutoff,
        ).limit(1)
    )

    if existing_click:
        return OfferClickResponse(success=True, recorded=False, click_count=0)

    user_id = current_user.id if current_user else None
    click = OfferClick(
        offer_id=None,
        shop_id=shop.id,
        user_id=user_id,
        product_slug=None,
        ip_hash=ip_hash,
        user_agent=user_agent,
    )
    db.add(click)

    _settle_click_user_activity(db, request, current_user, now)

    db.add(
        UserActionLog(
            user_id=user_id,
            action_type="shop_click",
            action_name="访问店铺 (商户直达)",
            target_id=shop.token,
            page=f"/shops/{shop.token}",
            ip_address=client_ip,
            user_agent=user_agent,
            extra_data={"shop_name": shop.name},
            created_at=now,
        )
    )

    db.commit()
    clear_click_read_caches()

    return OfferClickResponse(success=True, recorded=True, click_count=0)


# ---------------------------------------------------------------------------
# Ad slots (广告栏位) and relay stations (中转站)
# ---------------------------------------------------------------------------


@router.get("/ads", response_model=AdSlotListOut)
def public_ad_slots(
    placement: str = Query(default="", max_length=40),
    limit: int = Query(default=6, ge=1, le=20),
    sponsor_domain: str = Query(default="", max_length=253),
    db: Session = Depends(get_db),
) -> AdSlotListOut:
    if not setting_enabled(db, AD_SLOTS_ENABLED_KEY, default=True):
        return AdSlotListOut(items=[], enabled=False)
    return AdSlotListOut(
        items=list_live_ad_slots(db, placement=placement.strip(), limit=limit, sponsor_domain=sponsor_domain),
        enabled=True,
    )


@router.post("/ads/{slot_id}/click", response_model=PromoClickResponse)
def record_ad_click(slot_id: int, request: Request, db: Session = Depends(get_db)) -> PromoClickResponse:
    slot = db.get(AdSlot, slot_id)
    if slot is None or slot.placement == "home_banner" or not is_ad_live(slot) or not setting_enabled(db, AD_SLOTS_ENABLED_KEY, default=True):
        raise HTTPException(status_code=404, detail="ad slot not found")
    _enforce_client_rate_limit(
        request,
        db,
        namespace=f"ad-click:{slot_id}",
        max_requests=5,
        window_seconds=60,
        detail="点击过于频繁，请稍后再试",
    )
    db.execute(update(AdSlot).where(AdSlot.id == slot_id).values(click_count=AdSlot.click_count + 1))
    db.commit()
    refreshed = db.get(AdSlot, slot_id)
    return PromoClickResponse(status="ok", click_count=int(refreshed.click_count or 0) if refreshed else 0)


@router.get("/relays", response_model=RelayStationListOut)
def public_relay_stations(db: Session = Depends(get_db), summary: bool = False) -> RelayStationListOut:
    if not setting_enabled(db, RELAY_HUB_ENABLED_KEY, default=True):
        return RelayStationListOut(items=[], total=0, enabled=False)
    items = list_enabled_relay_stations(db, summary=summary)
    return RelayStationListOut(items=items, total=len(items), enabled=True)


@router.get("/relays/{station_id}/models", response_model=RelayModelCatalog)
def public_relay_models(station_id: int, response: Response, db: Session = Depends(get_db)) -> RelayModelCatalog:
    if not 0 < station_id <= 2**63 - 1:
        raise HTTPException(status_code=404, detail="relay station not found")
    station = db.get(RelayStation, station_id)
    if (station is None or not station.is_enabled or station.review_status != "approved"
            or not setting_enabled(db, RELAY_HUB_ENABLED_KEY, default=True)):
        raise HTTPException(status_code=404, detail="relay station not found")
    response.headers["Cache-Control"] = "no-store"
    return RelayModelCatalog.model_validate(station.model_catalog or {})


@router.get("/relays/{station_id}/history", response_model=RelayHistoryOut)
def public_relay_history(station_id: int, db: Session = Depends(get_db)) -> RelayHistoryOut:
    if not 0 < station_id <= 2**63 - 1:
        raise HTTPException(status_code=404, detail="relay station not found")
    station = public_relay_station(db, station_id)
    if station is None or not setting_enabled(db, RELAY_HUB_ENABLED_KEY, default=True):
        raise HTTPException(status_code=404, detail="relay station not found")
    return cached_relay_history(db, station)


@router.get("/relays/{station_id}/icon", response_class=Response)
def public_relay_icon(station_id: int, db: Session = Depends(get_db)) -> Response:
    station = db.get(RelayStation, station_id)
    if (
        station is None or not station.is_enabled or station.review_status != "approved"
        or not setting_enabled(db, RELAY_HUB_ENABLED_KEY, default=True)
    ):
        raise HTTPException(status_code=404, detail="relay station not found")
    website_url = station.url
    previous_icon, fresh = read_icon_cache(website_url, station.icon_cache or {})
    # Release the DB connection before any bounded external wait/fetch.
    db.close()
    icon = previous_icon
    if not fresh:
        try:
            fetched = get_relay_icon(website_url)
        except RelayIconBusy:
            if previous_icon is None:
                return Response(status_code=503, headers={"Cache-Control": "no-store", "Retry-After": "2"})
            fetched = None
        if fetched is not None:
            icon = fetched
            db.execute(update(RelayStation).where(
                RelayStation.id == station_id, RelayStation.url == website_url,
                RelayStation.is_enabled.is_(True), RelayStation.review_status == "approved",
            ).values(icon_cache=make_icon_cache(website_url, icon), updated_at=RelayStation.updated_at))
            db.commit()
    if icon is None:
        return Response(status_code=404, headers={"Cache-Control": "no-store"})
    return Response(content=icon.body, media_type=icon.media_type, headers={
        "Cache-Control": "public, max-age=86400, stale-while-revalidate=604800, stale-if-error=2592000",
        "X-Content-Type-Options": "nosniff",
        "Content-Security-Policy": "default-src 'none'; sandbox",
        "Cross-Origin-Resource-Policy": "same-origin",
    })


def _pelican_artwork_response(db: Session, station: RelayStation, artwork_id: int) -> Response:
    from ..services.relay_pelican import get_visible_pelican_artwork

    artwork = get_visible_pelican_artwork(db, station, artwork_id)
    if artwork is None:
        raise HTTPException(status_code=404, detail="pelican artwork not found")
    checked_at = artwork.checked_at if artwork.checked_at.tzinfo else artwork.checked_at.replace(tzinfo=timezone.utc)
    payload = RelayPelicanArtworkOut(
        id=artwork.id,
        station_id=artwork.station_id,
        checked_at=checked_at,
        latency_ms=artwork.latency_ms,
        first_token_ms=artwork.first_token_ms,
        probe_model=artwork.probe_model or station.probe_model,
        prompt=artwork.prompt or "",
        response_html=artwork.response_html or "",
    )
    return Response(
        content=payload.model_dump_json(),
        media_type="application/json",
        headers={
            "Cache-Control": "no-store",
            "X-Content-Type-Options": "nosniff",
            "Content-Security-Policy": "default-src 'none'; sandbox",
            "Cross-Origin-Resource-Policy": "same-origin",
        },
    )


@router.get("/relays/{station_id}/pelican/{artwork_id}", response_model=RelayPelicanArtworkOut)
def public_relay_pelican_artwork(station_id: int, artwork_id: int, db: Session = Depends(get_db)) -> Response:
    if not (0 < station_id <= 2**63 - 1 and 0 < artwork_id <= 2**63 - 1):
        raise HTTPException(status_code=404, detail="pelican artwork not found")
    station = db.get(RelayStation, station_id)
    if (
        station is None or not station.is_enabled or station.review_status != "approved"
        or not setting_enabled(db, RELAY_HUB_ENABLED_KEY, default=True)
    ):
        raise HTTPException(status_code=404, detail="relay station not found")
    return _pelican_artwork_response(db, station, artwork_id)


@router.post("/relays/{station_id}/click", response_model=PromoClickResponse)
def record_relay_click(station_id: int, request: Request, db: Session = Depends(get_db)) -> PromoClickResponse:
    station = db.get(RelayStation, station_id)
    if station is None or not station.is_enabled or not setting_enabled(db, RELAY_HUB_ENABLED_KEY, default=True):
        raise HTTPException(status_code=404, detail="relay station not found")
    _enforce_client_rate_limit(
        request,
        db,
        namespace=f"relay-click:{station_id}",
        max_requests=5,
        window_seconds=60,
        detail="点击过于频繁，请稍后再试",
    )
    db.execute(update(RelayStation).where(RelayStation.id == station_id).values(click_count=RelayStation.click_count + 1))
    db.commit()
    refreshed = db.get(RelayStation, station_id)
    return PromoClickResponse(status="ok", click_count=int(refreshed.click_count or 0) if refreshed else 0)


router.include_router(_click_router)
