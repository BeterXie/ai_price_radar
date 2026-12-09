from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.database import Base, get_db
from app.main import app
from app.models import (
    CatalogSnapshot,
    Offer,
    OfferHistory,
    Product,
    RawProduct,
    RelayProbeResult,
    RelayStation,
    Report,
    Shop,
)
from app.services.relay_benchmark import BENCHMARK_VERSION
from app.services.weekly_reports import (
    ReportWeek,
    get_weekly_report,
    list_weekly_reports,
    parse_week,
    week_containing,
)

UTC = timezone.utc
# Wednesday 2026-12-09 14:00 CST: ISO week 2026-W50 is in progress.
NOW = datetime(2026, 12, 9, 6, 0, tzinfo=UTC)
REPORT = ReportWeek(2026, 49)
PREVIOUS = ReportWeek(2026, 48)


def _sunday(week: ReportWeek, hours_before_end: int = 6) -> datetime:
    """A moment on the final CST day of the week."""
    return week.ends_at - timedelta(hours=hours_before_end)


class Catalog:
    def __init__(self, db: Session, published_at: datetime):
        self.db = db
        self.snapshot = CatalogSnapshot(source="test", published_at=published_at)
        self.unpublished = CatalogSnapshot(source="pending", published_at=None)
        db.add_all([self.snapshot, self.unpublished])
        db.flush()
        self._keys = 0

    def product(self, slug: str, name: str, *, visible: bool = True) -> Product:
        product = Product(slug=slug, platform=name.split()[0], display_name=name, is_visible=visible)
        self.db.add(product)
        self.db.flush()
        return product

    def shop(self, token: str, *, visible: bool = True, first_seen_at: datetime | None = None,
             last_success_at: datetime | None = None) -> Shop:
        shop = Shop(
            token=token, name=f"店铺 {token}", source_url=f"https://example.com/{token}", platform="ldxp",
            is_visible=visible, first_seen_at=first_seen_at or datetime(2026, 1, 1, tzinfo=UTC),
            last_success_at=last_success_at,
        )
        self.db.add(shop)
        self.db.flush()
        return shop

    def offer(self, shop: Shop, product: Product, history: list[tuple], *, published: bool = True,
              approved: bool = True, comparable: bool = True) -> Offer:
        self._keys += 1
        raw = RawProduct(shop_id=shop.id, source_product_key=f"k{self._keys}", original_name=product.display_name)
        self.db.add(raw)
        self.db.flush()
        last = history[-1] if history else (Decimal("10"), "in_stock", NOW, "CNY")
        offer = Offer(
            raw_product_id=raw.id, product_id=product.id, shop_id=shop.id, price=last[0],
            stock_status=last[1], delivery_type="finished_account", is_comparable=comparable,
            approved=approved, snapshot_id=(self.snapshot if published else self.unpublished).id,
            source_url=shop.source_url, observed_at=last[2],
        )
        self.db.add(offer)
        self.db.flush()
        for price, stock, observed_at, *currency in history:
            self.db.add(OfferHistory(
                offer_id=offer.id, price=price, stock_status=stock, observed_at=observed_at,
                currency=currency[0] if currency else "CNY",
            ))
        return offer


def _seed_market(db: Session, report: ReportWeek, now: datetime) -> None:
    previous = report.shift(-1)
    catalog = Catalog(db, published_at=now)
    plus = catalog.product("chatgpt-plus", "ChatGPT Plus")
    claude = catalog.product("claude-pro", "Claude Pro")
    gemini = catalog.product("gemini-pro", "Gemini Pro")
    hidden_product = catalog.product("hidden-product", "Hidden Product", visible=False)

    main = catalog.shop("main")
    # Drop: 100 -> 80 (-20%).
    catalog.offer(main, plus, [
        (Decimal("100.00"), "in_stock", _sunday(previous)),
        (Decimal("80.00"), "in_stock", _sunday(report)),
        (Decimal("80.00"), "in_stock", _sunday(report, 2)),
    ])
    # Mid-week cheaper observation is not a week-end price.
    catalog.offer(main, plus, [(Decimal("40.00"), "in_stock", report.starts_at + timedelta(days=2))])
    # Rise: 50 -> 60 (+20%).
    catalog.offer(main, claude, [
        (Decimal("50.00"), "in_stock", _sunday(previous)),
        (Decimal("60.00"), "in_stock", _sunday(report)),
    ])
    # Stock-only change keeps the price; the out-of-stock quote is ignored.
    catalog.offer(main, gemini, [
        (Decimal("30.00"), "in_stock", _sunday(previous)),
        (Decimal("30.00"), "in_stock", _sunday(report)),
    ])
    catalog.offer(main, gemini, [(Decimal("10.00"), "out_of_stock", _sunday(report))])
    # Not comparable, unapproved, unpublished and invisible-product quotes never set prices.
    catalog.offer(main, plus, [(Decimal("70.00"), "in_stock", _sunday(report))], comparable=False)
    catalog.offer(main, plus, [(Decimal("70.00"), "in_stock", _sunday(report))], approved=False)
    catalog.offer(main, plus, [(Decimal("70.00"), "in_stock", _sunday(report))], published=False)
    catalog.offer(main, hidden_product, [(Decimal("70.00"), "in_stock", _sunday(report))])
    # Currency separation: a USD quote must not become the CNY lowest price.
    catalog.offer(main, plus, [(Decimal("75.00"), "in_stock", _sunday(report), "USD")])
    # Hidden shop is excluded from prices and shop lists.
    hidden = catalog.shop("hidden", visible=False, first_seen_at=report.starts_at + timedelta(days=1))
    catalog.offer(hidden, plus, [(Decimal("70.00"), "in_stock", _sunday(report))])

    fresh = catalog.shop("fresh", first_seen_at=report.starts_at + timedelta(days=3))
    catalog.offer(fresh, claude, [(Decimal("61.00"), "in_stock", _sunday(report))])
    pending = catalog.shop("pending", first_seen_at=report.starts_at + timedelta(days=3))
    catalog.offer(pending, claude, [(Decimal("61.00"), "in_stock", _sunday(report))], published=False)
    catalog.shop("empty", first_seen_at=report.starts_at + timedelta(days=3))

    stopped = catalog.shop("stopped", last_success_at=report.starts_at + timedelta(hours=1))
    catalog.offer(stopped, gemini, [(Decimal("31.00"), "in_stock", report.starts_at + timedelta(hours=1))])
    recent = catalog.shop("recent", last_success_at=min(now - timedelta(days=2), _sunday(report)))
    catalog.offer(recent, gemini, [(Decimal("32.00"), "in_stock", previous.starts_at)])

    db.add_all([
        Report(kind="correction", message="a", status="resolved", resolved_at=report.starts_at + timedelta(days=1)),
        Report(kind="unavailable", message="b", status="resolved", resolved_at=_sunday(report)),
        Report(kind="shop_request", message="c", status="resolved", resolved_at=_sunday(report)),
        Report(kind="correction", message="d", status="resolved", resolved_at=previous.starts_at),
        Report(kind="correction", message="e", status="open"),
    ])
    db.commit()


def _add_relay_probes(db: Session, week: ReportWeek) -> None:
    station = RelayStation(name="公开中转", url="https://relay.example.com", is_enabled=True, review_status="approved")
    disabled = RelayStation(name="已停用", url="https://off.example.com", is_enabled=False, review_status="approved")
    db.add_all([station, disabled])
    db.flush()
    moment = week.starts_at + timedelta(days=1)
    rows = [
        ("healthy", "passed"), ("healthy", "passed"), ("healthy", "failed"),
        ("timeout", None), ("credential_error", None),
    ]
    for index, (status, candy) in enumerate(rows):
        db.add(RelayProbeResult(
            station_id=station.id, revision=1, checked_at=moment + timedelta(hours=index), status=status,
            latency_ms=100, benchmark_version=BENCHMARK_VERSION, candy_verdict=candy,
        ))
    db.add(RelayProbeResult(station_id=disabled.id, revision=1, checked_at=moment, status="healthy", latency_ms=1))
    db.commit()


@pytest.fixture
def db():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        yield session
    engine.dispose()


def test_week_parsing_uses_iso_weeks_on_shanghai_days():
    week = parse_week("2026-W49")
    assert week == ReportWeek(2026, 49)
    # Monday 2026-11-30 00:00 CST.
    assert week.starts_at == datetime(2026, 11, 29, 16, 0, tzinfo=UTC)
    assert week.ends_at - week.starts_at == timedelta(days=7)
    assert week.shift(-1) == ReportWeek(2026, 48)
    assert ReportWeek(2026, 1).shift(-1) == ReportWeek(2025, 52)
    # Sunday 23:30 CST is still the same week; Monday 00:30 CST is the next one.
    assert week_containing(datetime(2026, 12, 6, 15, 30, tzinfo=UTC)) == week
    assert week_containing(datetime(2026, 12, 6, 16, 30, tzinfo=UTC)) == ReportWeek(2026, 50)
    for invalid in ("2026-W00", "2025-W53", "2026-W5", "26-W01", "2026W01", "", "2026-W01 "):
        assert parse_week(invalid) is None
    assert parse_week("2026-W53") == ReportWeek(2026, 53)


def test_weekly_report_compares_week_end_prices(db):
    _seed_market(db, REPORT, NOW)
    report = get_weekly_report(db, REPORT, now=NOW)
    assert report is not None
    assert report.week == "2026-W49"
    assert report.price_currency == "CNY"
    by_slug = {row.slug: row for row in report.products}
    assert set(by_slug) == {"chatgpt-plus", "claude-pro", "gemini-pro"}

    plus = by_slug["chatgpt-plus"]
    assert plus.trusted_lowest_price == Decimal("80.00")
    assert plus.previous_trusted_lowest_price == Decimal("100.00")
    assert plus.change_percent == -20.0
    assert plus.observation_count == 2
    claude = by_slug["claude-pro"]
    assert (claude.trusted_lowest_price, claude.change_percent) == (Decimal("60.00"), 20.0)
    gemini = by_slug["gemini-pro"]
    assert (gemini.trusted_lowest_price, gemini.change_percent) == (Decimal("30.00"), 0.0)

    assert [row.slug for row in report.drops] == ["chatgpt-plus"]
    assert [row.slug for row in report.rises] == ["claude-pro"]
    assert report.headline == "ChatGPT Plus 最低价下降 20%，新增 1 家店铺"

    assert report.new_shops.count == 1
    assert [(shop.token, shop.name) for shop in report.new_shops.items] == [("fresh", "店铺 fresh")]
    assert report.stopped_shops.count == 1
    assert [shop.token for shop in report.stopped_shops.items] == ["stopped"]
    assert report.corrections_resolved == 2
    assert report.relays is None
    assert report.previous_week == "2026-W48"
    assert report.next_week is None


def test_weekly_report_relay_block_and_retention(db):
    _seed_market(db, REPORT, NOW)
    _add_relay_probes(db, REPORT)
    report = get_weekly_report(db, REPORT, now=NOW)
    assert report is not None and report.relays is not None
    assert len(report.relays) == 1
    relay = report.relays[0]
    assert relay.name == "公开中转"
    assert relay.sample_count == 4
    assert relay.success_rate == 75.0
    assert relay.candy_sample_count == 3
    assert relay.candy_pass_rate == pytest.approx(66.67)


def test_weekly_report_omits_relays_outside_retention(db):
    # Probe results are only retained for 30 days: older weeks omit the block.
    _seed_market(db, REPORT, NOW)
    _add_relay_probes(db, REPORT)
    report = get_weekly_report(db, REPORT, now=REPORT.starts_at + timedelta(days=31))
    assert report is not None
    assert report.relays is None


def test_previous_week_without_week_end_data_has_no_comparison(db):
    catalog = Catalog(db, published_at=NOW)
    plus = catalog.product("chatgpt-plus", "ChatGPT Plus")
    shop = catalog.shop("only")
    catalog.offer(shop, plus, [(Decimal("80.00"), "in_stock", _sunday(REPORT))])
    db.commit()

    report = get_weekly_report(db, REPORT, now=NOW)
    assert report is not None
    assert report.products[0].previous_trusted_lowest_price is None
    assert report.products[0].change_percent is None
    assert report.drops == [] and report.rises == []
    assert report.previous_week is None
    assert report.headline == "收录 1 个标准产品周度报价"
    assert get_weekly_report(db, PREVIOUS, now=NOW) is None


def test_incomplete_future_and_empty_weeks_have_no_report(db):
    _seed_market(db, REPORT, NOW)
    assert get_weekly_report(db, week_containing(NOW), now=NOW) is None
    assert get_weekly_report(db, ReportWeek(2027, 10), now=NOW) is None
    assert get_weekly_report(db, ReportWeek(2026, 40), now=NOW) is None
    listed = list_weekly_reports(db, now=NOW)
    assert [item.week for item in listed.items] == ["2026-W49", "2026-W48"]
    assert listed.items[0].headline.startswith("ChatGPT Plus 最低价下降 20%")


def test_list_is_empty_without_history(db):
    assert list_weekly_reports(db, now=NOW).items == []


@pytest.fixture
def client():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, expire_on_commit=False)

    def override_db():
        with factory() as session:
            yield session

    app.dependency_overrides[get_db] = override_db
    try:
        yield TestClient(app), factory
    finally:
        app.dependency_overrides.clear()
        engine.dispose()


def test_weekly_report_api(client):
    http, factory = client
    now = datetime.now(UTC)
    report_week = week_containing(now).shift(-1)
    with factory() as session:
        _seed_market(session, report_week, now)

    listed = http.get("/api/v1/reports/weekly")
    assert listed.status_code == 200
    weeks = [item["week"] for item in listed.json()["items"]]
    assert weeks[0] == report_week.id

    detail = http.get(f"/api/v1/reports/weekly/{report_week.id}")
    assert detail.status_code == 200
    body = detail.json()
    assert body["drops"][0]["slug"] == "chatgpt-plus"
    assert body["drops"][0]["trusted_lowest_price"] == "80.00"
    assert body["relays"] is None
    assert "contact" not in detail.text and "message" not in detail.text

    current = week_containing(now)
    assert http.get(f"/api/v1/reports/weekly/{current.id}").status_code == 404
    assert http.get(f"/api/v1/reports/weekly/{current.shift(2).id}").status_code == 404
    assert http.get("/api/v1/reports/weekly/2025-W53").status_code == 404
    assert http.get("/api/v1/reports/weekly/0001-W01").status_code == 404
    assert http.get("/api/v1/reports/weekly/9999-W52").status_code == 404
    assert http.get(f"/api/v1/reports/weekly/{report_week.shift(-8).id}").status_code == 404
    for malformed in ("2026-W5", "latest", "2026-W490"):
        assert http.get(f"/api/v1/reports/weekly/{malformed}").status_code == 422
