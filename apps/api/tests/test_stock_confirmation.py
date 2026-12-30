"""Stock confirmation (库存待确认), relevance tiers and query popularity in ranking."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.config import get_settings
from app.database import Base, get_db
from app.main import app
from app.models import CatalogSnapshot, Offer, Product, RawProduct, Shop, UserActionLog
from app.services.catalog import clear_public_read_caches, normalize_search_key
from app.services.search_popularity import clear_search_popularity_cache


class Catalog:
    def __init__(self, factory):
        self.factory = factory
        self.now = datetime.now(timezone.utc)
        with factory() as db:
            snapshot = CatalogSnapshot(source="test", published_at=self.now)
            db.add(snapshot)
            db.commit()
            self.snapshot_id = snapshot.id
        self.offer_ids: dict[str, int] = {}

    def product(self, slug: str, platform: str, name: str) -> None:
        with self.factory() as db:
            db.add(Product(slug=slug, platform=platform, display_name=name))
            db.commit()

    def offer(self, key: str, slug: str, title: str, price: str, *, stock: str = "in_stock", age: timedelta = timedelta(minutes=10),
              shop: str = "shop-a", fingerprint: str | None = None, clicks: int = 0) -> int:
        with self.factory() as db:
            shop_row = db.scalar(select(Shop).where(Shop.token == shop))
            if shop_row is None:
                shop_row = Shop(token=shop, name=f"店铺 {shop}", source_url=f"https://{shop}.example", platform="16688")
                db.add(shop_row)
                db.flush()
            product = db.scalar(select(Product).where(Product.slug == slug))
            raw = RawProduct(shop_id=shop_row.id, source_product_key=key, original_name=title)
            db.add(raw)
            db.flush()
            offer = Offer(
                raw_product_id=raw.id, shop_id=shop_row.id, product_id=product.id, snapshot_id=self.snapshot_id,
                price=Decimal(price), currency="CNY", stock_status=stock, active=True, approved=True,
                observed_at=self.now - age, is_comparable=True, delivery_type="finished_account",
                item_fingerprint=fingerprint or key, source_url=f"https://{shop}.example/{key}", click_count=clicks,
            )
            db.add(offer)
            db.commit()
            self.offer_ids[key] = offer.id
            return offer.id


@pytest.fixture
def catalog():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine)

    def override_db():
        with factory() as db:
            yield db

    app.dependency_overrides[get_db] = override_db
    try:
        yield Catalog(factory), TestClient(app)
    finally:
        app.dependency_overrides.clear()
        engine.dispose()


STALE = timedelta(hours=5)


@pytest.fixture
def stock_catalog(catalog):
    data, client = catalog
    data.product("chatgpt-plus", "OpenAI", "ChatGPT Plus")
    # One item group sold by three shops: a cheap but stale in-stock row, a
    # fresh in-stock row and an even cheaper sold-out row.
    data.offer("stale", "chatgpt-plus", "ChatGPT Plus 月卡", "10", age=STALE, shop="shop-a", fingerprint="g1")
    data.offer("fresh", "chatgpt-plus", "ChatGPT Plus 月卡", "20", shop="shop-b", fingerprint="g1")
    data.offer("sold", "chatgpt-plus", "ChatGPT Plus 月卡", "5", stock="out_of_stock", shop="shop-c", fingerprint="g1")
    data.offer("other", "chatgpt-plus", "ChatGPT Plus 年卡", "30", shop="shop-d", fingerprint="g2")
    return data, client


def test_stale_in_stock_is_excluded_from_lowest_price_and_counts(stock_catalog):
    data, client = stock_catalog
    detail = client.get("/api/v1/products/chatgpt-plus").json()
    assert Decimal(detail["lowest_price"]) == Decimal("20")
    assert Decimal(detail["related_lowest_price"]) == Decimal("20")
    assert detail["in_stock_count"] == 2

    cards = client.get("/api/v1/products").json()
    card = next(item for item in cards["items"] if item["slug"] == "chatgpt-plus")
    assert Decimal(card["lowest_price"]) == Decimal("20")
    assert card["in_stock_count"] == 2

    groups = client.get("/api/v1/catalog/groups").json()
    assert groups["in_stock_count"] == 2
    g1 = next(item for item in groups["items"] if item["fingerprint"] == "g1")
    assert g1["in_stock_count"] == 1
    assert Decimal(g1["lowest_price"]) == Decimal("20")
    assert g1["representative"]["id"] == data.offer_ids["fresh"]
    assert g1["representative"]["stock_state"] == "in_stock"
    assert g1["representative"]["stock_confirmed"] is True
    # The group row carries the representative's own observation time.
    assert g1["representative_observed_at"] == g1["representative"]["observed_at"]

    shops = {row["token"]: row for row in client.get("/api/v1/shops/cards").json()["items"]}
    assert shops["shop-a"]["in_stock_count"] == 0
    assert shops["shop-b"]["in_stock_count"] == 1


def test_expanded_shop_list_orders_confirmed_then_unconfirmed_then_sold_out(stock_catalog):
    data, client = stock_catalog
    items = client.get("/api/v1/products/chatgpt-plus/groups/g1").json()["items"]
    assert [row["id"] for row in items] == [data.offer_ids[key] for key in ("fresh", "stale", "sold")]
    assert [row["stock_state"] for row in items] == ["in_stock", "unconfirmed", "out_of_stock"]
    assert [row["stock_confirmed"] for row in items] == [True, False, False]
    # Backward compatible: the raw shop report is unchanged.
    assert [row["stock_status"] for row in items] == ["in_stock", "in_stock", "out_of_stock"]

    flat = client.get("/api/v1/products/chatgpt-plus/offers").json()["items"]
    assert [row["id"] for row in flat] == [data.offer_ids[key] for key in ("fresh", "other", "stale", "sold")]


@pytest.mark.parametrize(("sort", "order"), [
    ("price_asc", ["stale", "fresh", "sold"]),
    ("price_desc", ["fresh", "stale", "sold"]),
])
def test_explicit_price_sorts_compare_unconfirmed_shops_in_the_same_group(stock_catalog, sort, order):
    data, client = stock_catalog
    params = {"sort": sort}
    product = "/api/v1/products/chatgpt-plus"
    expanded = client.get(f"{product}/groups/g1", params=params).json()["items"]
    assert [row["id"] for row in expanded] == [data.offer_ids[key] for key in order]
    for path in (f"{product}/groups", "/api/v1/catalog/groups"):
        for q in ("", "月卡"):
            items = client.get(path, params={**params, "q": q}).json()["items"]
            group = next(item for item in items if item["fingerprint"] == "g1")
            # Both directions sort groups by their cheapest reported offer.
            assert group["representative"]["id"] == data.offer_ids["stale"]
            assert group["representative"]["stock_state"] == "unconfirmed"
            assert group["in_stock_count"] == 1
            assert Decimal(group["lowest_price"]) == Decimal("20")


def test_in_stock_filter_requires_confirmed_stock(stock_catalog):
    data, client = stock_catalog
    groups = client.get("/api/v1/catalog/groups", params={"in_stock": True}).json()
    g1 = next(item for item in groups["items"] if item["fingerprint"] == "g1")
    assert g1["offer_count"] == 1
    items = client.get("/api/v1/products/chatgpt-plus/groups/g1", params={"in_stock": True}).json()["items"]
    assert [row["id"] for row in items] == [data.offer_ids["fresh"]]
    assert client.get("/api/v1/products/chatgpt-plus", params={"in_stock": True}).json()["offer_count"] == 2


@pytest.mark.parametrize(("sort", "expected"), [
    ("default", ["fresh", "low", "high", "sold"]),
    ("price_asc", ["low", "fresh", "high", "sold"]),
    ("price_desc", ["high", "fresh", "low", "sold"]),
])
def test_price_sort_includes_unconfirmed_quotes_without_confirming_inventory(catalog, sort, expected):
    data, client = catalog
    slug = "chatgpt-plus"
    data.product(slug, "OpenAI", "ChatGPT Plus")
    data.offer("low", slug, "Plus 成品号", "4.95", age=STALE, shop="baiyun")
    data.offer("fresh", slug, "Plus 成品号", "6.60")
    data.offer("high", slug, "Plus 成品号", "9.35", age=STALE)
    data.offer("sold", slug, "Plus 成品号", "1.00", stock="out_of_stock")
    params = {"comparable": True, "sort": sort}
    product = f"/api/v1/products/{slug}"
    detail = client.get(product, params=params).json()
    assert _group_keys(data, detail["offer_groups"]) == expected
    assert detail["in_stock_count"] == 1
    assert Decimal(detail["lowest_price"]) == Decimal("6.60")
    assert detail["offer_groups"][expected.index("low")]["representative"]["stock_state"] == "unconfirmed"
    for path in (f"{product}/groups", "/api/v1/catalog/groups"):
        for q in ("", "成品号"):
            page = client.get(path, params={**params, "q": q, "limit": 2}).json()
            assert _group_keys(data, page["items"]) == expected[:2]
    flat = client.get(f"{product}/offers", params=params).json()["items"]
    assert [row["id"] for row in flat] == [data.offer_ids[key] for key in expected]
    filtered = client.get(product, params={**params, "in_stock": True}).json()
    assert _group_keys(data, filtered["offer_groups"]) == ["fresh"]


def test_stock_confirm_hours_setting_controls_the_threshold(stock_catalog, monkeypatch):
    data, client = stock_catalog
    monkeypatch.setattr(get_settings(), "stock_confirm_hours", 6.0)
    clear_public_read_caches()
    detail = client.get("/api/v1/products/chatgpt-plus").json()
    assert Decimal(detail["lowest_price"]) == Decimal("10")
    assert detail["in_stock_count"] == 3
    items = client.get("/api/v1/products/chatgpt-plus/groups/g1").json()["items"]
    assert items[0]["id"] == data.offer_ids["stale"] and items[0]["stock_state"] == "in_stock"


def test_product_with_only_stale_stock_has_no_main_lowest_price(catalog):
    data, client = catalog
    data.product("claude-pro", "Claude", "Claude Pro")
    data.offer("old-1", "claude-pro", "Claude Pro 月卡", "50", age=STALE)
    data.offer("old-2", "claude-pro", "Claude Pro 月卡 独享", "60", age=timedelta(hours=30))
    detail = client.get("/api/v1/products/claude-pro").json()
    assert detail["lowest_price"] is None
    assert detail["related_lowest_price"] is None
    assert detail["in_stock_count"] == 0
    assert detail["offer_count"] == 2
    assert {group["representative"]["stock_state"] for group in detail["offer_groups"]} == {"unconfirmed"}


@pytest.fixture
def search_catalog(catalog):
    data, client = catalog
    for slug, platform, name in [
        ("gemini-pro", "Gemini", "Google AI Pro"),
        ("email-gmail", "邮箱", "Gmail / Google 邮箱"),
        ("verification-google", "接码 / 验证", "Google / Gemini 验证"),
        ("chatgpt-plus", "OpenAI", "ChatGPT Plus"),
        ("chatgpt-account", "OpenAI", "ChatGPT Free"),
        ("email-icloud", "邮箱", "iCloud 邮箱"),
    ]:
        data.product(slug, platform, name)
    data.offer("gp-title", "gemini-pro", "Google AI Pro 一年 独享", "99")          # tier 0
    data.offer("gp-stale", "gemini-pro", "Google AI Pro 季卡", "50", age=STALE)    # tier 0, 待确认
    data.offer("gp-name", "gemini-pro", "Pro 会员 一年", "80")                      # tier 1
    data.offer("gp-sold", "gemini-pro", "Google AI Pro 月卡", "10", stock="out_of_stock")
    data.offer("gp-verify", "gemini-pro", "Google AI Pro 成品号 带验证", "150")
    data.offer("gmail", "email-gmail", "Gmail 账号 可注册 Gemini", "0.5")            # auxiliary
    data.offer("sms", "verification-google", "Gemini 接码", "1")                     # auxiliary
    data.offer("plus", "chatgpt-plus", "ChatGPT Plus 月卡 独享", "120")
    data.offer("free-no-plus", "chatgpt-account", "ChatGPT 普号 不含plus", "0.4")
    data.offer("free-upgrade", "chatgpt-account", "Free 账号 可升级Plus", "0.6")
    data.offer("free-gift", "chatgpt-account", "ChatGPT Free 送 Plus 体验", "0.7")
    data.offer("icloud", "email-icloud", "iCloud Plus 邮箱", "0.4")
    # Only the shop name mentions plus: a tier-3 hit between titles and descriptions.
    data.offer("shop-plus", "chatgpt-account", "ChatGPT 账号 成品", "50", shop="plus-store")
    return data, client


def _group_keys(data, items):
    names = {offer_id: key for key, offer_id in data.offer_ids.items()}
    return [names[item["representative"]["id"]] for item in items]


def test_brand_query_ranks_standard_product_over_cheap_auxiliary_goods(search_catalog):
    data, client = search_catalog
    items = client.get("/api/v1/catalog/groups", params={"q": "gemini"}).json()["items"]
    # Tier first (fresh before 待确认 within tier 0), auxiliary goods after all
    # mainline offers, sold out last regardless of tier.
    assert _group_keys(data, items) == ["gp-title", "gp-verify", "gp-stale", "gp-name", "sms", "gmail", "gp-sold"]


def test_flat_product_offers_follow_relevance_before_price(search_catalog):
    data, client = search_catalog
    flat = client.get("/api/v1/products/gemini-pro/offers", params={"q": "gemini"}).json()["items"]
    names = {offer_id: key for key, offer_id in data.offer_ids.items()}
    assert [names[row["id"]] for row in flat][:4] == ["gp-title", "gp-verify", "gp-stale", "gp-name"]


def test_negated_or_upsell_title_mentions_do_not_count_as_title_hits(search_catalog):
    data, client = search_catalog
    items = client.get("/api/v1/catalog/groups", params={"q": "plus"}).json()["items"]
    keys = _group_keys(data, items)
    # 不含plus / 可升级Plus / 送 Plus still match textually but rank below even a
    # shop-name-only hit; the auxiliary iCloud mailbox ranks after all of them.
    assert keys == ["plus", "shop-plus", "free-no-plus", "free-upgrade", "free-gift", "icloud"]


def test_auxiliary_words_in_query_disable_auxiliary_demotion(search_catalog):
    data, client = search_catalog
    items = client.get("/api/v1/catalog/groups", params={"q": "gemini 验证"}).json()["items"]
    keys = _group_keys(data, items)
    # The verification product names both terms; without demotion it leads.
    assert keys[0] == "sms"
    assert "gp-verify" in keys


def _log_click(data, key: str, query: str, position: int, *, ip: str, days_ago: float = 1.0) -> None:
    with data.factory() as db:
        offer = db.get(Offer, data.offer_ids[key])
        db.add(UserActionLog(
            action_type="offer_click", target_id=str(offer.id), ip_address=ip,
            created_at=data.now - timedelta(days=days_ago),
            extra_data={"q": normalize_search_key(query), "position": position, "product_id": offer.product_id,
                        "fingerprint": offer.item_fingerprint, "ip_hash": f"hash-{ip}"},
        ))
        db.commit()


@pytest.fixture
def popularity_catalog(catalog):
    data, client = catalog
    data.product("claude-pro", "Claude", "Claude Pro")
    data.product("claude-account", "Claude", "Claude 账号")
    data.offer("cheap", "claude-pro", "Claude Pro 月卡", "100")
    data.offer("popular", "claude-pro", "Claude Pro 月卡 独享", "150")
    data.offer("irrelevant", "claude-account", "账号 详情见描述", "1", clicks=10_000)
    with data.factory() as db:
        raw = db.get(RawProduct, db.get(Offer, data.offer_ids["irrelevant"]).raw_product_id)
        raw.description_text = "可用于 claude pro 登录"
        db.commit()
    return data, client


def test_query_popularity_reorders_within_a_tier_only(popularity_catalog):
    data, client = popularity_catalog
    params = {"q": "claude pro"}
    assert _group_keys(data, client.get("/api/v1/catalog/groups", params=params).json()["items"]) == [
        "cheap", "popular", "irrelevant",
    ]
    for index in range(3):
        _log_click(data, "popular", "Claude  PRO", 4, ip=f"10.0.0.{index}")
    for index in range(40):
        _log_click(data, "irrelevant", "claude pro", 9, ip=f"10.1.0.{index}")
    clear_search_popularity_cache()
    clear_public_read_caches()
    keys = _group_keys(data, client.get("/api/v1/catalog/groups", params=params).json()["items"])
    # 3 clicks at position 4 weigh 6 -> bucket 2 beats the cheaper offer in the
    # same tier; the much more clicked description-only offer stays last.
    assert keys == ["popular", "cheap", "irrelevant"]
    product_groups = client.get("/api/v1/products/claude-pro/groups", params=params).json()["items"]
    assert _group_keys(data, product_groups) == ["popular", "cheap"]
    flat = client.get("/api/v1/products/claude-pro/offers", params=params).json()["items"]
    assert [row["id"] for row in flat] == [data.offer_ids["popular"], data.offer_ids["cheap"]]


def test_popularity_is_query_specific_and_ignored_for_explicit_sorts(popularity_catalog):
    data, client = popularity_catalog
    for index in range(5):
        _log_click(data, "popular", "claude", 9, ip=f"10.2.0.{index}")
    clear_search_popularity_cache()
    clear_public_read_caches()
    # Clicks recorded for "claude" do not affect "claude pro".
    assert _group_keys(data, client.get("/api/v1/catalog/groups", params={"q": "claude pro"}).json()["items"])[:2] == [
        "cheap", "popular",
    ]
    assert _group_keys(data, client.get("/api/v1/catalog/groups", params={"q": "claude", "sort": "price_asc"}).json()["items"])[:2] == [
        "irrelevant", "cheap",
    ]
    # Global click_count (10,000 on the irrelevant offer) never overrides relevance.
    assert _group_keys(data, client.get("/api/v1/catalog/groups", params={"q": "claude"}).json()["items"])[0] == "popular"


def test_clicks_older_than_the_window_do_not_count(popularity_catalog):
    data, client = popularity_catalog
    for index in range(5):
        _log_click(data, "popular", "claude pro", 9, ip=f"10.3.0.{index}", days_ago=15)
    clear_search_popularity_cache()
    clear_public_read_caches()
    assert _group_keys(data, client.get("/api/v1/catalog/groups", params={"q": "claude pro"}).json()["items"])[:2] == [
        "cheap", "popular",
    ]


def test_expired_zero_is_not_a_new_confirmation_or_a_price_candidate(catalog):
    from app.services.stock_state import stock_state

    data, client = catalog
    data.product("chatgpt-plus", "OpenAI", "ChatGPT Plus")
    data.offer("expired", "chatgpt-plus", "Plus", "1", stock="out_of_stock", age=STALE)
    data.offer("fresh", "chatgpt-plus", "Plus", "20")
    params = {"sort": "price_asc"}
    rows = client.get("/api/v1/products/chatgpt-plus/offers", params=params).json()["items"]
    assert [r["stock_state"] for r in rows] == ["in_stock", "unconfirmed"]
    assert rows[1]["stock_status"] == "out_of_stock" and not rows[1]["stock_confirmed"]
    cutoff = data.now - timedelta(hours=3)
    for state in ("out_of_stock", "in_stock"):
        assert stock_state(state, cutoff, cutoff) == state
        assert stock_state(state, cutoff - timedelta(microseconds=1), cutoff) == "unconfirmed"
        assert stock_state(state, None, cutoff) == "unconfirmed"
    assert stock_state("unavailable", None, cutoff) == "unavailable"


def test_snapshot_catalog_treats_stale_in_stock_as_unconfirmed():
    from app.services.snapshot_catalog import QuoteQuery, SnapshotCatalog

    now = datetime(2026, 12, 10, 12, tzinfo=timezone.utc)
    def make_offer(oid: int, price: float, status: str, hours_ago: float):
        return {
            "id": oid,
            "original_name": f"ChatGPT Plus {oid}",
            "shop_token": f"shop-{oid}",
            "shop_name": f"Shop {oid}",
            "price": price,
            "currency": "CNY",
            "stock_status": status,
            "is_comparable": True,
            "is_trusted_price": True,
            "delivery_type": "finished_account",
            "account_access": "exclusive",
            "service_period": "one_month",
            "warranty": "full",
            "item_fingerprint": f"fp-{oid}",
            "observed_at": (now - timedelta(hours=hours_ago)).isoformat(),
        }

    catalog = SnapshotCatalog({
        "search_schema_version": 1,
        "snapshot_id": "1",
        "published_at": now.isoformat(),
        "stale_offer_hours": 72,
        "stock_confirm_hours": 3,
        "offer_count": 3,
        "products": [{
            "slug": "chatgpt-plus",
            "brand": "OpenAI",
            "display_name": "ChatGPT Plus",
            "offer_count": 3,
            "comparable_offer_count": 3,
            "offers": [
                make_offer(1, 10.0, "in_stock", 5.0),     # unconfirmed
                make_offer(2, 20.0, "in_stock", 0.5),     # fresh
                make_offer(3, 5.0, "out_of_stock", 0.5),  # sold out
            ],
        }],
    })
    assert [offer["id"] for _, offer in catalog.search(QuoteQuery(product="chatgpt-plus"), now=now)] == [2]
    assert [offer["id"] for _, offer in catalog.search(QuoteQuery(product="chatgpt-plus", stock="in_stock", related=True), now=now)] == [2]
    assert [offer["id"] for _, offer in catalog.search(QuoteQuery(product="chatgpt-plus", related=True), now=now)] == [2, 1, 3]
    sold = QuoteQuery(product="chatgpt-plus", stock="out_of_stock")
    assert [o["id"] for _, o in catalog.search(sold, now=now)] == [3]
    assert not catalog.search(sold, now=now + timedelta(hours=3))


def test_public_catalog_excludes_unavailable_offers_and_closed_shops(catalog):
    data, client = catalog
    data.product("chatgpt-plus", "OpenAI", "ChatGPT Plus")
    ok_id = data.offer("ok", "chatgpt-plus", "ChatGPT Plus 成品号", "20", shop="open-shop")
    data.offer("unavail", "chatgpt-plus", "ChatGPT Plus 已下架", "10", stock="unavailable", shop="open-shop")
    data.offer("closed-shop-offer", "chatgpt-plus", "ChatGPT Plus 打烊店", "12", stock="in_stock", shop="closed-shop")

    with data.factory() as db:
        closed_shop = db.scalar(select(Shop).where(Shop.token == "closed-shop"))
        closed_shop.status = "closed"
        db.commit()
    clear_public_read_caches()

    offers = client.get("/api/v1/products/chatgpt-plus/offers").json()["items"]
    assert [row["id"] for row in offers] == [ok_id]
    groups = client.get("/api/v1/catalog/groups").json()["items"]
    assert [g["representative"]["id"] for g in groups] == [ok_id]
