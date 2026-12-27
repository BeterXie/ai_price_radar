from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
import sys

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "apps" / "api"))

from app.database import Base
from app.models import CatalogSnapshot, Offer, Product, RawProduct, Shop, SourceIntake
from scripts.repair_ai_low_price_intakes import GOODS_URL, NAME, SHOP_URL, TARGETS, repair


@pytest.fixture
def db():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        now = datetime.now(timezone.utc)
        session.add_all([
            Product(id=1, slug="gemini-account", platform="google", display_name="Gemini"),
            Product(id=101, slug="verification-google", platform="google", display_name="Google / Gemini 验证"),
            CatalogSnapshot(id=1, published_at=now),
        ])
        for intake_id, shop_id, platform, key, token, raw_id, raw_key, offer_id in TARGETS:
            url = key if platform == "16688" else "https://wzyp.cn/shop/aoqrl3yd"
            session.add_all([
                SourceIntake(id=intake_id, source_type=platform, source_key=key, source_url=url,
                             shop_name="旧店名", status="no_products", contact_email="", approved_at=now),
                Shop(id=shop_id, token=token, name="旧店名", platform=platform, source_url=url, status="success"),
                RawProduct(id=raw_id, shop_id=shop_id, source_product_key=raw_key,
                           original_name="谷歌/反重力全能扫码", source_url="https://www.16688.store/goods/G11111916"),
                Offer(id=offer_id, shop_id=shop_id, raw_product_id=raw_id, product_id=1,
                      approved=False, price=Decimal("19.90"), stock_status="in_stock", stock_count=40,
                      snapshot_id=1, observed_at=now, tags=["自动发货"]),
            ])
        session.add_all([
            RawProduct(id=175284, shop_id=1803, source_product_key="16688:G24670373", original_name="引流商品"),
            Offer(id=175283, shop_id=1803, raw_product_id=175284, price=Decimal("0.02"),
                  approved=False, hidden_reason="引流/非真商品", tags=["manual_unapproved"]),
        ])
        session.commit()
        yield session
    engine.dispose()


def test_preview_does_not_change_records(db):
    result = repair(db)
    assert result["apply"] is False
    assert not db.get(Offer, 175284).approved
    assert db.get(Shop, 1803).name == "旧店名"


def test_scoped_repair_is_repeatable_and_preserves_observation_and_hidden_offer(db, tmp_path):
    before = db.get(Offer, 175284)
    observed, price, stock = before.observed_at, before.price, before.stock_count
    for index in range(2):
        backup = tmp_path / f"before-{index}.json"
        result = repair(db, apply=True, backup_path=backup)
        assert backup.is_file()
        assert result["public_counts"] == {1034: 1, 1035: 1}
        for _, shop_id, _, _, _, _, _, offer_id in TARGETS:
            assert db.get(Shop, shop_id).custom_name == NAME
            offer = db.get(Offer, offer_id)
            assert offer.approved and offer.product_id == 101
            assert offer.classification_confidence == 100
            assert offer.tags.count("manual_override") == 1
        assert db.get(Shop, 1803).source_url == SHOP_URL
        assert db.get(SourceIntake, 1035).source_url == SHOP_URL
        assert db.get(SourceIntake, 1035).source_key.endswith(".store/shop/S903282")
        corrected = db.get(Offer, 175284)
        assert corrected.source_url == db.get(RawProduct, 175285).source_url == GOODS_URL
        assert (corrected.observed_at, corrected.price, corrected.stock_count) == (observed, price, stock)
        assert not db.get(Offer, 175283).approved
        assert db.get(Offer, 175283).hidden_reason == "引流/非真商品"


@pytest.mark.parametrize("change", ["identity", "hidden", "stale"])
@pytest.mark.parametrize("apply", [False, True])
def test_changed_or_nonpublic_records_abort_without_partial_commit(db, tmp_path, change, apply):
    if change == "identity":
        db.get(Shop, 1803).token = "16688-other"
    elif change == "hidden":
        db.get(Offer, 175284).hidden_reason = "管理员已屏蔽"
    else:
        db.get(Offer, 175284).observed_at = datetime.now(timezone.utc) - timedelta(days=400)
    db.commit()
    with pytest.raises(ValueError):
        repair(db, apply=apply, backup_path=tmp_path / "before.json")
    db.rollback()
    assert not db.get(Offer, 175260).approved
    assert db.get(Shop, 1802).name == "旧店名"
