from decimal import Decimal
from fastapi import Response
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.database import Base
from app.models import Offer, Product, RawProduct, Shop
from app.routers.admin import offers


def query_offers(db: Session, **overrides):
    params = {
        "scope": "current",
        "sort": "frontend",
        "limit": 100,
        "offset": 0,
        "response": Response(),
        "db": db,
        **overrides,
    }
    return offers(**params)


def test_admin_offers_includes_stock_count_and_filters_stock_status():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        product = Product(
            slug="chatgpt-plus",
            platform="OpenAI",
            display_name="ChatGPT Plus",
        )
        shop = Shop(token="TEST-SHOP", name="Test Shop", source_url="https://example.com", platform="ldxp")
        db.add_all([product, shop])
        db.flush()

        raw1 = RawProduct(
            shop_id=shop.id,
            source_product_key="k1",
            original_name="GPT Plus In Stock",
            original_category="Plus",
        )
        raw2 = RawProduct(
            shop_id=shop.id,
            source_product_key="k2",
            original_name="GPT Plus Out Of Stock",
            original_category="Plus",
        )
        db.add_all([raw1, raw2])
        db.flush()

        offer1 = Offer(
            raw_product_id=raw1.id,
            product_id=product.id,
            shop_id=shop.id,
            price=Decimal("88.00"),
            currency="CNY",
            stock_count=42,
            stock_status="in_stock",
            approved=True,
            active=True,
        )
        offer2 = Offer(
            raw_product_id=raw2.id,
            product_id=product.id,
            shop_id=shop.id,
            price=Decimal("85.00"),
            currency="CNY",
            stock_count=0,
            stock_status="out_of_stock",
            approved=True,
            active=True,
        )
        db.add_all([offer1, offer2])
        db.commit()

        # Query all
        res_all = query_offers(db)
        assert len(res_all) == 2
        o1 = next(x for x in res_all if x["id"] == offer1.id)
        assert o1["stock_count"] == 42
        assert o1["stock_status"] == "in_stock"

        o2 = next(x for x in res_all if x["id"] == offer2.id)
        assert o2["stock_count"] == 0
        assert o2["stock_status"] == "out_of_stock"

        # Filter in_stock
        res_in_stock = query_offers(db, stock_status="in_stock")
        assert len(res_in_stock) == 1
        assert res_in_stock[0]["id"] == offer1.id
        assert res_in_stock[0]["stock_count"] == 42

        # Filter out_of_stock
        res_out = query_offers(db, stock_status="out_of_stock")
        assert len(res_out) == 1
        assert res_out[0]["id"] == offer2.id
        assert res_out[0]["stock_count"] == 0


def test_admin_offers_scope_and_id_search():
    from datetime import datetime, timezone
    from app.models import CatalogSnapshot

    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        snap1 = CatalogSnapshot(
            published_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
            offer_count=1,
        )
        snap2 = CatalogSnapshot(
            published_at=datetime(2026, 2, 1, tzinfo=timezone.utc),
            offer_count=1,
        )
        db.add_all([snap1, snap2])
        db.flush()

        product = Product(slug="chatgpt-plus", platform="OpenAI", display_name="ChatGPT Plus")
        shop = Shop(token="TEST-SHOP-SNAP", name="Shop Snap", source_url="https://example2.com", platform="ldxp")
        db.add_all([product, shop])
        db.flush()

        raw1 = RawProduct(shop_id=shop.id, source_product_key="old-a", original_name="Old Snap Product")
        raw2 = RawProduct(shop_id=shop.id, source_product_key="new-b", original_name="Current Snap Product")
        db.add_all([raw1, raw2])
        db.flush()

        # Historical offer
        offer1 = Offer(
            raw_product_id=raw1.id,
            product_id=product.id,
            shop_id=shop.id,
            snapshot_id=snap1.id,
            price=Decimal("50.00"),
            currency="CNY",
            stock_count=10,
            stock_status="in_stock",
            approved=True,
            active=True,
        )
        # Current offer
        offer2 = Offer(
            raw_product_id=raw2.id,
            product_id=product.id,
            shop_id=shop.id,
            snapshot_id=snap2.id,
            price=Decimal("60.00"),
            currency="CNY",
            stock_count=5,
            stock_status="in_stock",
            approved=True,
            active=True,
        )
        db.add_all([offer1, offer2])
        db.commit()

        # Default scope="current" should only return offer2
        res_current = query_offers(db, scope="current")
        assert len(res_current) == 1
        assert res_current[0]["id"] == offer2.id

        # scope="all" returns both
        res_all = query_offers(db, scope="all")
        assert len(res_all) == 2

        # Explicit search with "#<id>" finds historical offer1 even when scope="current"
        res_id_search = query_offers(db, q=f"#{offer1.id}", scope="current")
        assert len(res_id_search) == 1
        assert res_id_search[0]["id"] == offer1.id

        # Plain digit search also matches offer id
        res_digit_search = query_offers(db, q=str(offer2.id))
        assert len(res_digit_search) == 1
        assert res_digit_search[0]["id"] == offer2.id


def test_reclassify_preserves_manual_override_by_default_and_updates_when_requested():
    from datetime import datetime, timezone
    from app.routers.admin import reclassify

    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    now = datetime.now(timezone.utc)
    with Session(engine) as db:
        wrong_product = Product(slug="chatgpt-pro-100", platform="OpenAI", display_name="ChatGPT Pro 100")
        right_product = Product(slug="chatgpt-pro-200", platform="OpenAI", display_name="ChatGPT Pro 200")
        shop = Shop(token="reclassify-shop", name="Reclassify Shop", source_url="https://example.com", platform="ldxp")
        db.add_all([wrong_product, right_product, shop])
        db.flush()
        raw = RawProduct(
            shop_id=shop.id,
            source_product_key="pro-200",
            original_name="GPT Pro 200刀自助卡密20x（质保订阅）",
            original_category="ChatGPT业务",
            first_seen_at=now,
            last_seen_at=now,
        )
        db.add(raw)
        db.flush()
        offer = Offer(
            raw_product_id=raw.id,
            product_id=wrong_product.id,
            shop_id=shop.id,
            price=Decimal("1300.00"),
            currency="CNY",
            stock_status="in_stock",
            tags=["manual_override"],
            classification_confidence=100,
            observed_at=now,
        )
        db.add(offer)
        db.commit()

        skipped = reclassify(db, published_only=False, include_manual=False)
        assert skipped["manual_skipped"] == 1
        assert skipped["changed"] == 0
        db.refresh(offer)
        assert offer.product_id == wrong_product.id

        applied = reclassify(db, published_only=False, include_manual=True)
        assert applied["manual_skipped"] == 0
        assert applied["changed"] == 1
        db.refresh(offer)
        assert offer.product_id == right_product.id
        assert "manual_override" not in (offer.tags or [])
