from datetime import datetime, timedelta, timezone
from decimal import Decimal

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.database import Base, get_db
from app.main import app
from app.models import CatalogSnapshot, Offer, Product, RawProduct, Shop


def _offer(db: Session, *, snapshot: CatalogSnapshot, product: Product, shop: Shop, key: str) -> None:
    now = datetime.now(timezone.utc)
    raw = RawProduct(
        shop_id=shop.id,
        source_product_key=key,
        original_name=product.display_name,
        first_seen_at=now,
        last_seen_at=now,
    )
    db.add(raw)
    db.flush()
    db.add(Offer(
        raw_product_id=raw.id,
        product_id=product.id,
        shop_id=shop.id,
        price=Decimal("20"),
        stock_status="in_stock",
        is_comparable=True,
        item_fingerprint=key,
        snapshot_id=snapshot.id,
        source_url=shop.source_url,
        observed_at=now,
    ))


def test_source_filter_matches_public_identity_and_uses_plain_connector_column():
    from sqlalchemy import select
    from sqlalchemy.dialects import postgresql
    from app.services.source_platform import (
        public_source_platform_column, source_platform_condition, source_platform_filter_values,
    )

    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        for i, (connector, url) in enumerate((
            ("ldxp", "https://wzyp.cn/shop/1"), ("ldxp", " HTTPS://CATFK.COM/shop/test "),
            ("ldxp", "https://catfk.com.example/shop/1"), ("yunmao", "https://catfk.com/shop/2"),
            ("16688", "https://catfk.com/shop/3"), ("kmdian", "https://example.com"),
            ("woocommerce", "https://example.com"), ("merchant_json", "https://example.com"),
        )):
            db.add(Shop(token=f"sample-{i}", name="Sample", platform=connector, source_url=url))
        db.flush()
        identity = public_source_platform_column(Shop.platform, Shop.source_url)
        for key in ("16688", "kmdian", "ldxp", "yunmao", "independent", "merchant-feed", "unknown"):
            expected = select(Shop.id).where(identity.in_(source_platform_filter_values(key)))
            actual = select(Shop.id).where(source_platform_condition(Shop.platform, Shop.source_url, key))
            assert set(db.scalars(actual)) == set(db.scalars(expected))
            sql = str(actual.compile(dialect=postgresql.dialect()))
            assert "CASE" not in sql
            if key not in {"ldxp", "yunmao"}:
                assert "shops.source_url" not in sql
    engine.dispose()


def test_sitemap_tracks_visibility_and_snapshot_without_loading_prices(monkeypatch):
    from sqlalchemy import event, update
    from app.routers.public import catalog_sitemap
    from app.services.catalog import begin_catalog_read, clear_public_read_caches

    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    now = datetime.now(timezone.utc)
    with Session(engine) as db:
        begin_catalog_read(db)
        assert catalog_sitemap(db).items == []
        db.rollback()
        snapshot = CatalogSnapshot(source="one", published_at=now)
        product = Product(slug="site", platform="A", display_name="A")
        shop = Shop(token="store", name="Store", source_url="https://example.com", platform="kmdian")
        db.add_all([snapshot, product, shop])
        db.flush()
        for key in ("public", "non_comparable", "unapproved", "free", "expired", "hidden"):
            _offer(db, snapshot=snapshot, product=product, shop=shop, key=key)
        db.flush()
        public, non_comparable, unapproved, free, expired, hidden = db.query(Offer).order_by(Offer.id).all()
        non_comparable.is_comparable = False
        unapproved.approved = False
        free.price = Decimal("0")
        expired.observed_at = now - timedelta(days=40)
        hidden.hidden_reason = "hidden"
        db.commit()
        begin_catalog_read(db)
        statements = []
        event.listen(db.connection(), "before_cursor_execute", lambda _, __, sql, *args: statements.append(sql))
        first = catalog_sitemap(db)
        assert first.items[0].sources["kmdian"].offer_count == 2
        assert first.items[0].comparable_offer_count == 1
        assert first.shop_tokens == ["store"]
        assert catalog_sitemap(db) == first
        assert len(statements) == 1 and "raw_products" not in statements[0]
        with monkeypatch.context() as clock:
            clock.setattr("app.routers.public._fresh_cutoff", lambda: now + timedelta(minutes=1))
            assert catalog_sitemap(db).shop_tokens == []
        second = CatalogSnapshot(source="two", published_at=now)
        db.add(second)
        db.flush()
        db.execute(update(Offer).values(snapshot_id=second.id, active=False))
        db.commit()
        begin_catalog_read(db)
        assert catalog_sitemap(db).items == []
        assert catalog_sitemap(db).shop_tokens == []
        assert catalog_sitemap(db).snapshot_id != first.snapshot_id
        public.active = True
        db.commit()
        clear_public_read_caches()
        begin_catalog_read(db)
        assert len(catalog_sitemap(db).items) == 1
    engine.dispose()


def test_yunmao_is_separate_from_ldxp_in_quotes_shops_and_filters():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        snapshot = CatalogSnapshot(source="test", published_at=datetime.now(timezone.utc))
        product = Product(slug="muse-account", platform="MUSE", display_name="MUSE 账号")
        official = Shop(token="SAME", name="Official", source_url="https://wzyp.cn/shop/SAME", platform="ldxp")
        yunmao = Shop(token="catfk:SAME", name="Yunmao", source_url="https://catfk.com/shop/SAME", platform="ldxp")
        db.add_all([snapshot, product, official, yunmao])
        db.flush()
        _offer(db, snapshot=snapshot, product=product, shop=official, key="official")
        _offer(db, snapshot=snapshot, product=product, shop=yunmao, key="yunmao")
        db.commit()

    def override_db():
        with Session(engine) as db:
            yield db

    app.dependency_overrides[get_db] = override_db
    try:
        client = TestClient(app)
        assert client.get("/api/v1/meta").json()["source_platforms"] == [
            {"id": "ldxp", "label": "链动小铺"}, {"id": "yunmao", "label": "云猫寄售"},
        ]
        sitemap = client.get("/api/v1/catalog/sitemap").json()
        assert len(sitemap["items"]) == 1
        assert {k: v["offer_count"] for k, v in sitemap["items"][0]["sources"].items()} == {"ldxp": 1, "yunmao": 1}
        for source, token, label in [("ldxp", "SAME", "链动小铺"), ("yunmao", "catfk:SAME", "云猫寄售")]:
            params = {"source_platform": source}
            groups = client.get("/api/v1/catalog/groups", params=params)
            assert groups.status_code == 200
            assert groups.json()["offer_total"] == 1
            representative = groups.json()["items"][0]["representative"]
            assert representative["shop_token"] == token
            assert representative["source_platform"] == source
            assert representative["source_platform_label"] == label

            offers_response = client.get("/api/v1/products/muse-account/offers", params=params)
            assert offers_response.status_code == 200
            offers = offers_response.json()
            assert len(offers["items"]) == 1
            assert offers["items"][0]["source_platform"] == source
            detail = client.get("/api/v1/products/muse-account", params=params).json()
            assert detail["offer_count"] == 1
            assert detail["offer_groups"][0]["representative"]["source_platform"] == source

            shops = client.get("/api/v1/shops/cards", params=params).json()
            assert shops["total"] == 1
            assert shops["items"][0]["token"] == token
            assert shops["items"][0]["source_platform_label"] == label
            shop = client.get(f"/api/v1/shops/{token}").json()
            assert shop["platform"] == shop["source_platform"] == source
            assert shop["source_platform_label"] == label
        assert client.get("/api/v1/shops/cards", params={"source_platform": "independent"}).json()["total"] == 0
    finally:
        app.dependency_overrides.pop(get_db, None)


def test_catalog_api_separates_brand_and_current_snapshot_source_platforms():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    now = datetime.now(timezone.utc)
    with Session(engine) as db:
        current = CatalogSnapshot(source="combined", published_at=now)
        old = CatalogSnapshot(source="old", published_at=now - timedelta(days=1))
        openai = Product(slug="chatgpt-plus", platform="OpenAI", display_name="ChatGPT Plus")
        claude = Product(slug="claude-pro", platform="Claude", display_name="Claude Pro")
        ldxp = Shop(token="ldxp-shop", name="LDXP", source_url="https://pay.ldxp.cn/shop/example", platform="ldxp")
        dujiao = Shop(token="dujiao-shop", name="Dujiao", source_url="https://shop.example.com", platform="dujiao_next")
        woo = Shop(token="woo-shop", name="Woo", source_url="https://woo.example.com", platform="woocommerce")
        structured = Shop(token="structured-shop", name="Structured", source_url="https://structured.example.com", platform="schema_org")
        old_feed = Shop(token="feed-shop", name="Feed", source_url="https://feed.example.com/catalog.json", platform="merchant_json")
        hidden_only = Shop(token="hidden-only-shop", name="Hidden only", source_url="https://hidden.example.com", platform="16688")
        hidden_product = Product(
            slug="hidden-only-product",
            platform="OpenAI",
            display_name="Hidden only product",
            is_visible=False,
        )
        db.add_all([old, current, openai, claude, hidden_product, ldxp, dujiao, woo, structured, old_feed, hidden_only])
        db.flush()
        _offer(db, snapshot=current, product=openai, shop=ldxp, key="openai-ldxp")
        _offer(db, snapshot=current, product=openai, shop=dujiao, key="openai-dujiao")
        _offer(db, snapshot=current, product=claude, shop=dujiao, key="claude-dujiao")
        _offer(db, snapshot=current, product=claude, shop=woo, key="claude-woo")
        _offer(db, snapshot=current, product=openai, shop=woo, key="openai-woo")
        _offer(db, snapshot=current, product=openai, shop=structured, key="openai-structured")
        _offer(db, snapshot=old, product=openai, shop=old_feed, key="old-feed")
        _offer(db, snapshot=current, product=hidden_product, shop=hidden_only, key="hidden-only")
        db.commit()

    def override_db():
        with Session(engine) as db:
            yield db

    app.dependency_overrides[get_db] = override_db
    try:
        client = TestClient(app)
        sitemap = client.get("/api/v1/catalog/sitemap").json()
        assert sitemap["snapshot_id"] == client.get("/api/v1/snapshot").json()["id"]
        assert {item["slug"]: {s: row["offer_count"] for s, row in item["sources"].items()}
                for item in sitemap["items"]} == {
            "chatgpt-plus": {"ldxp": 1, "independent": 3},
            "claude-pro": {"independent": 2},
        }
        # Dujiao keeps its connector identity and is public again.
        legacy = client.get("/api/v1/products", params={"platform": "OpenAI", "source_platform": "dujiao_next"})
        assert legacy.status_code == 200
        assert legacy.json()["offer_count"] == 1
        assert len(legacy.json()["items"]) == 1

        woo = client.get("/api/v1/products", params={"platform": "OpenAI", "source_platform": "woocommerce"})
        assert woo.status_code == 200
        assert woo.json()["offer_count"] == 1

        combined = client.get(
            "/api/v1/catalog/groups",
            params={"brand": "OpenAI", "product": "chatgpt-plus", "source_platform": "ldxp"},
        )
        assert combined.status_code == 200
        assert combined.json()["offer_total"] == 1
        representative = combined.json()["items"][0]["representative"]
        assert representative["source_platform"] == "ldxp"
        assert representative["source_platform_label"] == "链动小铺"
        assert representative["source_kind"] == "public_page"

        meta = client.get("/api/v1/meta").json()
        assert meta["platforms"] == meta["brands"] == ["Claude", "OpenAI"]
        assert meta["source_platforms"] == [
            {"id": "ldxp", "label": "链动小铺"},
            {"id": "independent", "label": "独立站点"},
        ]

        # The legacy endpoint remains a flat token list.
        legacy_shop_tokens = client.get("/api/v1/shops")
        assert legacy_shop_tokens.status_code == 200
        assert legacy_shop_tokens.json() == sorted(["dujiao-shop", "ldxp-shop", "structured-shop", "woo-shop"])

        # The directory endpoint returns paginated shop cards.
        shops_res = client.get("/api/v1/shops/cards")
        assert shops_res.status_code == 200
        shops_data = shops_res.json()
        assert shops_data["total"] == 4  # Old-snapshot feeds and hidden products are excluded.
        tokens = [s["token"] for s in shops_data["items"]]
        assert "dujiao-shop" in tokens
        assert "feed-shop" not in tokens

        dujiao_detail = client.get("/api/v1/shops/dujiao-shop")
        assert dujiao_detail.status_code == 200

        # Active shop detail exposes stable standard-product links
        woo_detail = client.get("/api/v1/shops/woo-shop")
        assert woo_detail.status_code == 200
        assert {
            (product["slug"], product["display_name"], product["offer_count"], product["in_stock_count"])
            for product in woo_detail.json()["products"]
        } == {
            ("chatgpt-plus", "ChatGPT Plus", 1, 1),
            ("claude-pro", "Claude Pro", 1, 1),
        }

        dujiao_shops = client.get("/api/v1/shops/cards", params={"source_platform": "dujiao_next"}).json()
        assert dujiao_shops["total"] == 1
        assert dujiao_shops["items"][0]["token"] == "dujiao-shop"

        aliased_filter = client.get("/api/v1/shops/cards", params={"source_platform": "dujiao-next"}).json()
        assert aliased_filter["total"] == 1

        paged = client.get("/api/v1/shops/cards", params={"offset": 1, "limit": 2, "sort": "name"})
        assert paged.status_code == 200
        assert paged.json()["total"] == 4
        assert len(paged.json()["items"]) == 2
        assert [item["token"] for item in paged.json()["items"]] == ["ldxp-shop", "structured-shop"]

        meta_without_hidden_only_source = client.get("/api/v1/meta").json()
        assert {item["id"] for item in meta_without_hidden_only_source["source_platforms"]} == {
            "ldxp",
            "independent",
        }

        # Test tokens-only legacy endpoint
        tokens_res = client.get("/api/v1/shops/tokens")
        assert tokens_res.status_code == 200
        assert tokens_res.json() == sorted(["dujiao-shop", "ldxp-shop", "structured-shop", "woo-shop"])
    finally:
        app.dependency_overrides.clear()


def test_independent_group_includes_all_store_connectors_across_catalog_and_shop_filters():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    independent = {"dujiao_next", "acg_faka", "schema_org", "woocommerce", "merchant_json", "other"}
    with Session(engine) as db:
        snapshot = CatalogSnapshot(source="combined", published_at=datetime.now(timezone.utc))
        product = Product(slug="chatgpt-plus", platform="OpenAI", display_name="ChatGPT Plus")
        db.add_all([snapshot, product])
        db.flush()
        for platform in sorted(independent | {"ldxp", "16688", "kmdian"}):
            shop = Shop(token=platform, name=platform, source_url=f"https://{platform.replace('_', '-')}.example", platform=platform)
            db.add(shop)
            db.flush()
            _offer(db, snapshot=snapshot, product=product, shop=shop, key=platform)
        db.commit()

    def override_db():
        with Session(engine) as db:
            yield db

    app.dependency_overrides[get_db] = override_db
    try:
        client = TestClient(app)
        params = {"source_platform": "independent", "brand": "OpenAI"}
        products = client.get("/api/v1/products", params=params).json()
        assert products["offer_count"] == len(independent)
        groups = client.get("/api/v1/catalog/groups", params=params).json()
        assert groups["offer_total"] == len(independent)
        detail = client.get("/api/v1/products/chatgpt-plus", params=params).json()
        assert detail["offer_count"] == len(independent)
        shops = client.get("/api/v1/shops/cards", params=params).json()
        assert {shop["source_platform"] for shop in shops["items"]} == independent
        assert client.get("/api/v1/meta").json()["source_platforms"] == [
            {"id": "ldxp", "label": "链动小铺"},
            {"id": "16688", "label": "16688"},
            {"id": "kmdian", "label": "卡密小店"},
            {"id": "independent", "label": "独立站点"},
        ]
        kmdian_params = {"source_platform": "kmdian", "brand": "OpenAI"}
        assert client.get("/api/v1/products", params=kmdian_params).json()["offer_count"] == 1
        assert client.get("/api/v1/products/chatgpt-plus", params=kmdian_params).json()["offer_count"] == 1
        groups = client.get("/api/v1/catalog/groups", params=kmdian_params).json()
        assert groups["offer_total"] == 1
        representative = groups["items"][0]["representative"]
        assert representative["source_platform"] == "kmdian"
        assert representative["source_platform_label"] == "卡密小店"
        assert representative["source_kind"] == "platform_api"
        shops = client.get("/api/v1/shops/cards", params=kmdian_params).json()
        assert shops["total"] == 1
        assert shops["items"][0]["source_platform"] == "kmdian"
    finally:
        app.dependency_overrides.clear()
