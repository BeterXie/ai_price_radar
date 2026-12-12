"""Automatically generated weekly market reports (AI 订阅价格周报).

Every number is computed from existing tables. Weeks follow ISO numbering on
Asia/Shanghai calendar days (Monday 00:00 CST). Week-end prices reuse the
product history aggregation (``_comparable_price_histogram`` and
``_trusted_lowest_and_median``) over the final CST day of each week, so a
report compares two bounded one-day windows instead of scanning whole weeks
of offer_history.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal

from sqlalchemy import case, func, or_, select
from sqlalchemy.orm import Session

from ..models import CatalogSnapshot, Offer, OfferHistory, Product, RelayProbeResult, RelayStation, Report, Shop
from ..schemas import (
    WeeklyReportListOut,
    WeeklyReportOut,
    WeeklyReportPriceChange,
    WeeklyReportRelay,
    WeeklyReportShop,
    WeeklyReportShopBlock,
    WeeklyReportSummary,
)
from .catalog import (
    PRICE_CURRENCY,
    _comparable_price_histogram,
    _public_history_conditions,
    _trusted_lowest_and_median,
    get_cached_weekly_report,
    put_cached_weekly_report,
)
from .promo import RELAY_HUB_ENABLED_KEY, setting_enabled
from .relay_benchmark import CACHE_BENCHMARK_VERSIONS
from .relay_monitor import DIAGNOSTIC_STATUSES
from .source_platform import get_disabled_source_platforms

CST = timezone(timedelta(hours=8))
WEEK_PATTERN = r"^\d{4}-W\d{2}$"
_WEEK_RE = re.compile(r"(\d{4})-W(\d{2})")
MAX_LISTED_WEEKS = 12
PRODUCT_LIMIT = 24
MOVER_LIMIT = 5
SHOP_LIST_LIMIT = 10
RELAY_LIMIT = 50
RELAY_RETENTION = timedelta(days=30)
STOPPED_SHOP_AFTER = timedelta(days=7)
WEEK_END_WINDOW = timedelta(days=1)


@dataclass(frozen=True, slots=True)
class ReportWeek:
    year: int
    number: int

    @property
    def id(self) -> str:
        return f"{self.year}-W{self.number:02d}"

    @property
    def starts_at(self) -> datetime:
        monday = date.fromisocalendar(self.year, self.number, 1)
        return datetime.combine(monday, time(), CST).astimezone(timezone.utc)

    @property
    def ends_at(self) -> datetime:
        return self.starts_at + timedelta(days=7)

    def shift(self, weeks: int) -> ReportWeek:
        return week_containing(self.starts_at + timedelta(weeks=weeks))


MIN_REPORT_YEAR = 2000
MAX_REPORT_YEAR = 2100


def parse_week(value: str) -> ReportWeek | None:
    match = _WEEK_RE.fullmatch(value or "")
    if match is None:
        return None
    year, number = int(match[1]), int(match[2])
    if not (MIN_REPORT_YEAR <= year <= MAX_REPORT_YEAR):
        return None
    try:
        date.fromisocalendar(year, number, 1)
    except ValueError:
        return None
    week = ReportWeek(year, number)
    try:
        _ = week.starts_at
        _ = week.ends_at
    except OverflowError:
        return None
    return week


def week_containing(moment: datetime) -> ReportWeek:
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    year, number, _ = moment.astimezone(CST).date().isocalendar()
    return ReportWeek(year, number)


def _as_utc(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)


def _cached(db: Session, key: tuple, compute):
    """Cache values (including None) under the long-lived weekly report cache."""
    cached, generation = get_cached_weekly_report(db, key)
    if cached is not None:
        return cached[0]
    value = compute()
    put_cached_weekly_report(db, key, (value,), generation=generation)
    return value


def _earliest_history(db: Session) -> datetime | None:
    # MIN over the indexed observed_at column is an index endpoint read.
    return _cached(db, ("earliest",), lambda: _as_utc(db.scalar(select(func.min(OfferHistory.observed_at)))))


@dataclass(frozen=True, slots=True)
class _WindowPrice:
    trusted_lowest: Decimal
    observation_count: int


def _week_end_prices(db: Session, week: ReportWeek, disabled: frozenset[str]) -> dict[int, _WindowPrice]:
    """Trusted lowest CNY in-stock comparable price per visible product on the week's last CST day."""

    def compute() -> dict[int, _WindowPrice]:
        end = week.ends_at
        histogram = _comparable_price_histogram(
            db,
            Offer.product_id,
            [
                *_public_history_conditions(currency=PRICE_CURRENCY),
                Product.is_visible.is_(True),
                OfferHistory.observed_at >= end - WEEK_END_WINDOW,
                OfferHistory.observed_at < end,
            ],
            join_product=True,
        )
        prices: dict[int, _WindowPrice] = {}
        for product_id, delivery_prices in histogram.items():
            trusted_lowest, _median = _trusted_lowest_and_median(delivery_prices)
            if trusted_lowest is not None:
                count = sum(count for pairs in delivery_prices.values() for _price, count in pairs)
                prices[int(product_id)] = _WindowPrice(trusted_lowest, count)
        return prices

    return _cached(db, ("week-end-prices", week.id, disabled), compute)


def _change_percent(current: Decimal | None, previous: Decimal | None) -> float | None:
    if current is None or previous is None or previous <= 0:
        return None
    return float(((current - previous) / previous * 100).quantize(Decimal("0.1")))


def _published_offer_exists():
    """The shop has an approved, unhidden offer of a visible product in a published snapshot."""
    conditions = [
        Offer.shop_id == Shop.id,
        Offer.approved.is_(True),
        or_(Offer.hidden_reason.is_(None), func.trim(Offer.hidden_reason) == ""),
        or_(Offer.price.is_(None), Offer.price > 0),
        CatalogSnapshot.published_at.is_not(None),
        Product.is_visible.is_(True),
    ]
    return (
        select(Offer.id)
        .join(CatalogSnapshot, Offer.snapshot_id == CatalogSnapshot.id)
        .join(Product, Offer.product_id == Product.id)
        .where(*conditions)
        .exists()
    )


def _shop_block(db: Session, column, start: datetime, end: datetime, disabled: frozenset[str], *extra) -> WeeklyReportShopBlock:
    conditions = [
        Shop.is_visible.is_(True),
        column >= start,
        column < end,
        _published_offer_exists(),
        *extra,
    ]
    if disabled:
        conditions.append(Shop.platform.notin_(disabled))
    count = int(db.scalar(select(func.count(Shop.id)).where(*conditions)) or 0)
    rows = db.execute(
        select(Shop.token, Shop.name, Shop.custom_name)
        .where(*conditions)
        .order_by(column.asc(), Shop.token.asc())
        .limit(SHOP_LIST_LIMIT)
    ).all() if count else []
    return WeeklyReportShopBlock(
        count=count,
        items=[WeeklyReportShop(token=row.token, name=row.custom_name or row.name or row.token) for row in rows],
    )


def _relay_block(db: Session, week: ReportWeek, now: datetime) -> list[WeeklyReportRelay] | None:
    # Probe results are pruned after 30 days; partial weeks would mislead.
    if week.starts_at < now - RELAY_RETENTION or not setting_enabled(db, RELAY_HUB_ENABLED_KEY, default=True):
        return None
    valid = RelayProbeResult.status.notin_(DIAGNOSTIC_STATUSES)
    candy_sample = RelayProbeResult.benchmark_version.in_(CACHE_BENCHMARK_VERSIONS) & RelayProbeResult.candy_verdict.in_(("passed", "failed"))
    rows = db.execute(
        select(
            RelayStation.id,
            RelayStation.name,
            func.sum(case((valid, 1), else_=0)).label("valid_count"),
            func.sum(case((RelayProbeResult.status == "healthy", 1), else_=0)).label("healthy_count"),
            func.sum(case((candy_sample, 1), else_=0)).label("candy_count"),
            func.sum(case((candy_sample & (RelayProbeResult.candy_verdict == "passed"), 1), else_=0)).label("candy_passed"),
        )
        .join(RelayProbeResult, RelayProbeResult.station_id == RelayStation.id)
        .where(
            RelayStation.is_enabled.is_(True),
            RelayStation.review_status == "approved",
            RelayProbeResult.checked_at >= week.starts_at,
            RelayProbeResult.checked_at < week.ends_at,
        )
        .group_by(RelayStation.id, RelayStation.name)
    ).all()
    relays = []
    for row in rows:
        valid_count = int(row.valid_count or 0)
        if not valid_count:
            continue
        candy_count = int(row.candy_count or 0)
        relays.append(WeeklyReportRelay(
            id=row.id,
            name=row.name,
            sample_count=valid_count,
            success_rate=round(int(row.healthy_count or 0) / valid_count * 100, 2),
            candy_sample_count=candy_count,
            candy_pass_rate=round(int(row.candy_passed or 0) / candy_count * 100, 2) if candy_count else None,
        ))
    if not relays:
        return None
    relays.sort(key=lambda item: (-(item.success_rate or 0), item.name, item.id))
    return relays[:RELAY_LIMIT]


def _headline(
    drops: list[WeeklyReportPriceChange],
    rises: list[WeeklyReportPriceChange],
    product_count: int,
    comparable_count: int,
    new_shops: int,
) -> str:
    if drops:
        text = f"{drops[0].display_name} 最低价下降 {abs(drops[0].change_percent or 0):g}%"
    elif rises:
        text = f"{rises[0].display_name} 最低价上涨 {rises[0].change_percent or 0:g}%"
    elif comparable_count > 0:
        text = f"{comparable_count} 个标准产品最低价持平"
    else:
        text = f"收录 {product_count} 个标准产品周度报价"
    return f"{text}，新增 {new_shops} 家店铺" if new_shops else text


def _is_reportable(db: Session, week: ReportWeek, now: datetime, disabled: frozenset[str]) -> bool:
    if week.ends_at > now:
        return False
    earliest = _earliest_history(db)
    if earliest is None or week.ends_at <= earliest:
        return False
    return bool(_week_end_prices(db, week, disabled))


def _build_report(db: Session, week: ReportWeek, now: datetime, disabled: frozenset[str]) -> WeeklyReportOut | None:
    if not _is_reportable(db, week, now, disabled):
        return None
    current = _week_end_prices(db, week, disabled)
    previous_week = week.shift(-1)
    previous = _week_end_prices(db, previous_week, disabled) if _earliest_history(db) < previous_week.ends_at else {}

    product_ids = sorted(current, key=lambda pid: (-current[pid].observation_count, pid))[:PRODUCT_LIMIT]
    products = {
        row.id: row
        for row in db.execute(
            select(Product.id, Product.slug, Product.display_name, Product.platform)
            .where(Product.id.in_(product_ids), Product.is_visible.is_(True))
        )
    }
    rows: list[WeeklyReportPriceChange] = []
    for product_id in product_ids:
        product = products.get(product_id)
        if product is None:
            continue
        now_price = current[product_id].trusted_lowest
        before = previous.get(product_id)
        rows.append(WeeklyReportPriceChange(
            slug=product.slug,
            display_name=product.display_name,
            brand=product.platform or "",
            price_currency=PRICE_CURRENCY,
            trusted_lowest_price=now_price,
            previous_trusted_lowest_price=before.trusted_lowest if before else None,
            change_percent=_change_percent(now_price, before.trusted_lowest if before else None),
            observation_count=current[product_id].observation_count,
        ))
    drops = sorted((row for row in rows if (row.change_percent or 0) < 0), key=lambda row: (row.change_percent, row.slug))[:MOVER_LIMIT]
    rises = sorted((row for row in rows if (row.change_percent or 0) > 0), key=lambda row: (-(row.change_percent or 0), row.slug))[:MOVER_LIMIT]

    new_shops = _shop_block(db, Shop.first_seen_at, week.starts_at, week.ends_at, disabled)
    stopped_shops = _shop_block(
        db, Shop.last_success_at, week.starts_at, week.ends_at, disabled,
        Shop.last_success_at <= now - STOPPED_SHOP_AFTER,
    )
    corrections_resolved = int(db.scalar(
        select(func.count(Report.id)).where(
            Report.status == "resolved",
            Report.kind != "shop_request",
            Report.resolved_at >= week.starts_at,
            Report.resolved_at < week.ends_at,
        )
    ) or 0)
    comparable_count = sum(1 for row in rows if row.change_percent is not None)
    next_week = week.shift(1)
    return WeeklyReportOut(
        week=week.id,
        year=week.year,
        week_number=week.number,
        starts_at=week.starts_at,
        ends_at=week.ends_at,
        headline=_headline(drops, rises, len(rows), comparable_count, new_shops.count),
        price_currency=PRICE_CURRENCY,
        products=rows,
        drops=drops,
        rises=rises,
        new_shops=new_shops,
        stopped_shops=stopped_shops,
        relays=_relay_block(db, week, now),
        corrections_resolved=corrections_resolved,
        previous_week=previous_week.id if previous else None,
        next_week=next_week.id if _is_reportable(db, next_week, now, disabled) else None,
        generated_at=now,
    )


def get_weekly_report(db: Session, week: ReportWeek, *, now: datetime | None = None) -> WeeklyReportOut | None:
    moment = _as_utc(now) or datetime.now(timezone.utc)
    if week.ends_at > moment:
        return None
    disabled = frozenset(get_disabled_source_platforms())
    return _cached(db, ("report", week.id, disabled), lambda: _build_report(db, week, moment, disabled))


def list_weekly_reports(db: Session, *, now: datetime | None = None) -> WeeklyReportListOut:
    moment = _as_utc(now) or datetime.now(timezone.utc)
    earliest = _earliest_history(db)
    items: list[WeeklyReportSummary] = []
    week = week_containing(moment).shift(-1)
    for _ in range(MAX_LISTED_WEEKS):
        if earliest is None or week.ends_at <= earliest:
            break
        report = get_weekly_report(db, week, now=moment)
        if report is not None:
            items.append(WeeklyReportSummary(
                week=report.week,
                year=report.year,
                week_number=report.week_number,
                starts_at=report.starts_at,
                ends_at=report.ends_at,
                headline=report.headline,
            ))
        week = week.shift(-1)
    return WeeklyReportListOut(items=items)

