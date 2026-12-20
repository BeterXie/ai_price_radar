from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.database import Base
from app.models import Offer, Product, RawProduct, Shop
from app.routers.admin import reclassify
import pytest


def test_reclassify_moves_email_out_of_an_invalid_ai_subscription():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        product = Product(
            slug="chatgpt-plus",
            platform="ChatGPT",
            display_name="ChatGPT Plus",
        )
        shop = Shop(token="TEST", name="Test", source_url="https://example.invalid/shop")
        db.add_all([product, shop])
        db.flush()
        raw = RawProduct(
            shop_id=shop.id,
            source_product_key="gmail",
            original_name="Google Gmail 老号",
            original_category="谷歌账号",
        )
        db.add(raw)
        db.flush()
        offer = Offer(raw_product_id=raw.id, product_id=product.id, shop_id=shop.id)
        db.add(offer)
        db.commit()

        result = reclassify(db)

        db.refresh(offer)
        assert db.get(Product, offer.product_id).slug == "email-gmail"
        assert offer.delivery_type == "finished_account"
        assert result == {"ok": True, "changed": 1, "delivery_changed": 1, "scanned": 1, "manual_skipped": 0, "unclassified": 0}


@pytest.mark.parametrize("source", ["ldxp", "16688"])
def test_historical_plan_repair_is_previewable_and_preserves_manual_decisions(source, monkeypatch):
    from pathlib import Path
    from sqlalchemy import select
    from app.services.account_plans import ensure_account_plans

    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[3]))
    from scripts.reclassify_account_offers import preview

    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        ensure_account_plans(db)
        old_pro = db.scalar(select(Product).where(Product.slug == "chatgpt-pro-20x"))
        shop = Shop(token="REPAIR", name="Test", platform=source, source_url="https://example.com")
        db.add(shop)
        db.flush()
        cases = [
            ("Business / Team 标准席位续费码", "不是5Xteam", "chatgpt-business", []),
            ("Perplexity Max 自助充值月卡", "200刀/月（支持Claude模型）", None, []),
            ("ChatGPT Pro 200刀月卡", "", "chatgpt-pro-200", []),
            ("Muse成品号+10亿token", "支持GPT", "muse-account", []),
            ("JEV 成品账号", "", "jev-account", []),
            ("JEV 成品账号", "", "chatgpt-pro-200", ["manual_override"]),
        ]
        offers = []
        for index, (title, description, expected, tags) in enumerate(cases):
            raw = RawProduct(shop_id=shop.id, source_product_key=str(index), original_name=title, raw_json={"description": description})
            db.add(raw)
            db.flush()
            offer = Offer(raw_product_id=raw.id, shop_id=shop.id, product_id=None if index == 4 else old_pro.id, active=True, approved=index != 4, tags=tags)
            db.add(offer)
            offers.append(offer)
        db.commit()
        before = [(offer.product_id, offer.approved, offer.item_fingerprint) for offer in offers]
        report = preview(db)
        assert report["changed"] == 5
        assert report["manual_skipped"] == 1
        assert before == [(offer.product_id, offer.approved, offer.item_fingerprint) for offer in offers]
        assert not db.dirty
        result = reclassify(db)
        # The old Pro identity is merged before reclassification; the already
        # correct Pro 200 SKU therefore needs no additional classification edit.
        assert result["changed"] == 4
        for offer, (_, _, expected, _) in zip(offers, cases):
            db.refresh(offer)
            target = db.get(Product, offer.product_id) if offer.product_id else None
            assert (target.slug if target else None) == expected
        assert offers[4].approved
        assert reclassify(db)["changed"] == 0
    engine.dispose()


def test_published_delivery_repair_preserves_manual_hidden_and_previous_snapshot_offers(monkeypatch):
    from datetime import timedelta
    from pathlib import Path
    from app.models import CatalogSnapshot, utcnow

    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[3]))
    from scripts.reclassify_account_offers import preview

    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        now = utcnow()
        previous = CatalogSnapshot(source="test", published_at=now - timedelta(hours=1))
        current = CatalogSnapshot(source="test", published_at=now)
        product = Product(slug="chatgpt-plus", platform="OpenAI", display_name="ChatGPT Plus")
        shop = Shop(token="DELIVERY", name="Test", platform="ldxp", source_url="https://example.invalid")
        db.add_all([previous, current, product, shop])
        db.flush()
        cases = [
            ("ChatGPT Plus 成品号，质保订阅30天", current.id, True, []),
            ("ChatGPT Plus 成品号", current.id, True, ["manual_override"]),
            ("ChatGPT Plus 成品号", previous.id, True, []),
            ("ChatGPT Plus 成品号", current.id, False, []),
            ("ChatGPT Plus 订阅一个月", current.id, True, []),
        ]
        offers = []
        for index, (title, snapshot_id, approved, tags) in enumerate(cases):
            raw = RawProduct(shop_id=shop.id, source_product_key=str(index), original_name=title)
            db.add(raw)
            db.flush()
            offer = Offer(raw_product_id=raw.id, product_id=product.id, shop_id=shop.id, snapshot_id=snapshot_id,
                          approved=approved, active=True, tags=tags, observed_at=now,
                          delivery_type="subscription_recharge", is_comparable=True, item_fingerprint="old-group")
            db.add(offer)
            offers.append(offer)
        db.commit()
        report = preview(db, published_only=True)
        assert (report["scanned"], report["manual_skipped"], report["delivery_changed"]) == (3, 1, 2)
        assert not db.dirty
        assert all(offer.delivery_type == "subscription_recharge" for offer in offers)

        repaired = reclassify(db, published_only=True)
        assert (repaired["scanned"], repaired["manual_skipped"], repaired["delivery_changed"]) == (3, 1, 2)
        for offer in offers:
            db.refresh(offer)
        assert offers[0].delivery_type == "finished_account"
        assert offers[0].item_fingerprint != "old-group"
        assert offers[4].delivery_type == "unknown"
        assert not offers[4].is_comparable
        for index in (1, 2, 3):
            assert offers[index].delivery_type == "subscription_recharge"
            assert offers[index].item_fingerprint == "old-group"
        assert not offers[3].approved
        assert preview(db, published_only=True)["delivery_changed"] == 0
        assert reclassify(db, published_only=True)["delivery_changed"] == 0
    engine.dispose()


def test_reclassify_uses_16688_detail_fields():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        product = Product(
            slug="chatgpt-plus",
            platform="OpenAI",
            display_name="ChatGPT Plus",
        )
        shop = Shop(token="16688-S1", name="16688", source_url="https://www.16688.store/shop/S1", platform="16688")
        db.add_all([product, shop])
        db.flush()
        raw = RawProduct(
            shop_id=shop.id,
            source_product_key="G1",
            original_name="官方充值 Plus CDK",
            original_category="AI与效率",
            raw_json={
                "description": "商品内容：GP.T Plus 1个月",
                "instruction": "官方订阅充值",
                "sourceCategory": {"name": "AI与效率"},
            },
        )
        db.add(raw)
        db.flush()
        offer = Offer(raw_product_id=raw.id, product_id=None, shop_id=shop.id)
        db.add(offer)
        db.commit()

        result = reclassify(db)

        db.refresh(offer)
        assert offer.product_id == product.id
        assert offer.approved is True
        assert result == {"ok": True, "changed": 1, "delivery_changed": 1, "scanned": 1, "manual_skipped": 0, "unclassified": 0}


def test_reclassify_does_not_restore_a_manually_hidden_16688_offer():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        product = Product(
            slug="chatgpt-plus",
            platform="OpenAI",
            display_name="ChatGPT Plus",
        )
        shop = Shop(
            token="16688-S2",
            name="16688",
            source_url="https://www.16688.store/shop/S2",
            platform="16688",
        )
        db.add_all([product, shop])
        db.flush()
        raw = RawProduct(
            shop_id=shop.id,
            source_product_key="G2",
            original_name="官方充值 Plus CDK",
            original_category="AI与效率",
            raw_json={"description": "GP.T Plus 1个月"},
        )
        db.add(raw)
        db.flush()
        offer = Offer(
            raw_product_id=raw.id,
            product_id=None,
            shop_id=shop.id,
            approved=False,
            active=False,
            hidden_reason="manual moderation",
        )
        db.add(offer)
        db.commit()

        reclassify(db)

        db.refresh(offer)
        assert offer.product_id == product.id
        assert offer.approved is False
        assert offer.active is False
        assert offer.hidden_reason == "manual moderation"


def test_update_offer_manual_reclassify_and_unclassify():
    from app.routers.admin import update_offer
    from app.schemas import AdminOfferUpdate

    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        plus = Product(slug="chatgpt-plus", platform="OpenAI", display_name="ChatGPT Plus")
        pro = Product(slug="chatgpt-pro", platform="OpenAI", display_name="ChatGPT Pro")
        shop = Shop(token="S1", name="Shop1", source_url="https://example.com")
        db.add_all([plus, pro, shop])
        db.flush()
        raw = RawProduct(shop_id=shop.id, source_product_key="P1", original_name="Plus", original_category="Category")
        db.add(raw)
        db.flush()
        offer = Offer(raw_product_id=raw.id, product_id=plus.id, shop_id=shop.id, active=True)
        db.add(offer)
        db.commit()

        # Reclassify to pro
        update_offer(offer.id, AdminOfferUpdate(product_slug="chatgpt-pro"), db)
        db.refresh(offer)
        assert offer.product_id == pro.id

        # Unclassify
        update_offer(offer.id, AdminOfferUpdate(product_slug=""), db)
        db.refresh(offer)
        assert offer.product_id is None
        assert "manual_override" in offer.tags
        assert offer.classification_confidence == 100

        # Full automatic reclassification must preserve the explicit removal.
        reclassify(db)
        db.refresh(offer)
        assert offer.product_id is None


def test_reclassify_single_offer_and_status_filtering():
    from app.routers.admin import offers, reclassify_offer

    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        plus = Product(slug="chatgpt-plus", platform="OpenAI", display_name="ChatGPT Plus")
        shop = Shop(token="TEST", name="TestShop", source_url="https://example.com")
        db.add_all([plus, shop])
        db.flush()
        raw1 = RawProduct(shop_id=shop.id, source_product_key="K1", original_name="ChatGPT Plus 成品", original_category="GPT")
        raw2 = RawProduct(shop_id=shop.id, source_product_key="K2", original_name="Nume API 10$ plus分组", original_category="API")
        db.add_all([raw1, raw2])
        db.flush()
        offer1 = Offer(raw_product_id=raw1.id, product_id=None, shop_id=shop.id, active=True, approved=True)
        offer2 = Offer(raw_product_id=raw2.id, product_id=None, shop_id=shop.id, active=False, hidden_reason="不属于 OpenAI Plus 账号")
        db.add_all([offer1, offer2])
        db.commit()

        # Single offer reclassify
        res = reclassify_offer(offer1.id, db)
        assert res["ok"] is True
        assert res["product_slug"] == "chatgpt-plus"
        db.refresh(offer1)
        assert offer1.product_id == plus.id

        # Status filtering: restricted
        restricted = offers(status="restricted", db=db)
        assert len(restricted) == 1
        assert restricted[0]["id"] == offer2.id
        assert "不属于 OpenAI Plus 账号" in restricted[0]["hidden_reason"]

        # Status filtering: unclassified
        unclassified = offers(status="unclassified", db=db)
        assert len(unclassified) == 1
        assert unclassified[0]["id"] == offer2.id

        # Search filtering by title
        searched = offers(q="Nume", db=db)
        assert len(searched) == 1
        assert searched[0]["id"] == offer2.id

        # Brand filtering
        openai_offers = offers(brand="OpenAI", db=db)
        assert len(openai_offers) == 1
        assert openai_offers[0]["id"] == offer1.id
        assert openai_offers[0]["brand"] == "OpenAI"
        assert openai_offers[0]["product_name"] == "ChatGPT Plus"

        # Total count header & sorting
        from fastapi import Response
        from app.routers.admin import stats
        resp = Response()
        sorted_offers = offers(sort="frontend", response=resp, db=db)
        assert len(sorted_offers) == 2
        assert resp.headers["X-Total-Count"] == "2"

        # Stats returns product_counts & brand_counts
        current_stats = stats(db=db)
        assert current_stats.product_counts.get("chatgpt-plus") == 1
        assert current_stats.brand_counts.get("OpenAI") == 1


def test_reclassify_auto_approves_low_confidence_upgrade_without_reviving_hidden_or_high_conf_unapproved():
    from app.services.account_plans import ensure_account_plans

    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        ensure_account_plans(db)
        gemini_account = Product(slug="gemini-account", platform="Gemini", display_name="Gemini 账号")
        db.add(gemini_account)
        db.flush()
        gemini_pro = db.query(Product).filter_by(slug="gemini-pro").one()
        shop = Shop(token="dujiao-test", name="Dujiao Shop", source_url="https://shop.example.com", platform="dujiao_next")
        db.add(shop)
        db.flush()

        # 1. Previously low-confidence (68) offer on dujiao_next upgrades to gemini-pro (88) -> auto-approved.
        raw_upgrade = RawProduct(shop_id=shop.id, source_product_key="u1", original_name="Gemini Pro 成品号 · DEFAULT")
        # 2. Previously high-confidence (88) offer manually left unapproved -> stays unapproved.
        raw_manual_unapproved = RawProduct(shop_id=shop.id, source_product_key="u2", original_name="Gemini Pro 成品号 · 月付")
        # 3. Previously low-confidence (68) offer with hidden_reason -> stays unapproved.
        raw_hidden = RawProduct(shop_id=shop.id, source_product_key="u3", original_name="Gemini Pro 成品号 · 隐藏")
        db.add_all([raw_upgrade, raw_manual_unapproved, raw_hidden])
        db.flush()

        o_upgrade = Offer(
            raw_product_id=raw_upgrade.id, product_id=gemini_account.id, shop_id=shop.id,
            classification_confidence=68, approved=False, active=True, hidden_reason="",
        )
        o_manual_unapproved = Offer(
            raw_product_id=raw_manual_unapproved.id, product_id=gemini_pro.id, shop_id=shop.id,
            classification_confidence=88, approved=False, active=True, hidden_reason="",
        )
        o_hidden = Offer(
            raw_product_id=raw_hidden.id, product_id=gemini_account.id, shop_id=shop.id,
            classification_confidence=68, approved=False, active=True, hidden_reason="manual moderation",
        )
        db.add_all([o_upgrade, o_manual_unapproved, o_hidden])
        db.commit()

        reclassify(db)

        for offer in (o_upgrade, o_manual_unapproved, o_hidden):
            db.refresh(offer)
        assert o_upgrade.product_id == gemini_pro.id
        assert o_upgrade.classification_confidence == 88
        assert o_upgrade.approved is True
        assert o_manual_unapproved.approved is False
        assert o_hidden.approved is False

        # 4. Admin withdraws an approved offer (approved=False), then confidence drops to 68
        # and later upgrades back to 88 -> must stay unapproved across reclassify.
        from app.routers.admin import update_offer
        from app.schemas import AdminOfferUpdate

        update_offer(o_upgrade.id, AdminOfferUpdate(approved=False), db)
        db.refresh(o_upgrade)
        assert o_upgrade.approved is False
        assert "manual_unapproved" in (o_upgrade.tags or [])

        o_upgrade.product_id = gemini_account.id
        o_upgrade.classification_confidence = 68
        db.commit()

        reclassify(db)
        db.refresh(o_upgrade)
        assert o_upgrade.product_id == gemini_pro.id
        assert o_upgrade.classification_confidence == 88
        assert o_upgrade.approved is False
        assert "manual_unapproved" in (o_upgrade.tags or [])

        # Re-approving clears the manual_unapproved marker.
        update_offer(o_upgrade.id, AdminOfferUpdate(approved=True), db)
        db.refresh(o_upgrade)
        assert o_upgrade.approved is True
        assert "manual_unapproved" not in (o_upgrade.tags or [])
    engine.dispose()


def test_reclassify_demotes_approved_offers_when_unclassified_or_low_confidence():
    from app.routers.admin import reclassify_offer

    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        plus = Product(slug="chatgpt-plus", platform="OpenAI", display_name="ChatGPT Plus")
        pro200 = Product(slug="chatgpt-pro-200", platform="OpenAI", display_name="ChatGPT Pro 200")
        shop = Shop(token="DEMOTE", name="Demote Shop", source_url="https://example.com", platform="ldxp")
        db.add_all([plus, pro200, shop])
        db.flush()

        # 1. Previously approved non-target title now reclassifies to None -> must demote approved=False.
        raw_non_target = RawProduct(
            shop_id=shop.id, source_product_key="d1",
            original_name="Notion Business 1年", original_category="Cursor",
        )
        # 2. Previously approved Pro 200 at 15 CNY -> hard-blocked (conf=65) -> must demote approved=False.
        raw_low_conf = RawProduct(
            shop_id=shop.id, source_product_key="d2",
            original_name="ChatGPT Pro 200刀 成品号", original_category="GPT",
        )
        # 3. Manually locked offer -> must stay approved and untouched by batch reclassify.
        raw_locked = RawProduct(
            shop_id=shop.id, source_product_key="d3",
            original_name="Notion Business 1年", original_category="Cursor",
        )
        db.add_all([raw_non_target, raw_low_conf, raw_locked])
        db.flush()

        o_non_target = Offer(
            raw_product_id=raw_non_target.id, product_id=plus.id, shop_id=shop.id,
            price=30, approved=True, active=True, classification_confidence=88,
        )
        o_low_conf = Offer(
            raw_product_id=raw_low_conf.id, product_id=pro200.id, shop_id=shop.id,
            price=15, approved=True, active=True, classification_confidence=88,
        )
        o_locked = Offer(
            raw_product_id=raw_locked.id, product_id=plus.id, shop_id=shop.id,
            price=30, approved=True, active=True, classification_confidence=100, tags=["manual_override"],
        )
        db.add_all([o_non_target, o_low_conf, o_locked])
        db.commit()

        reclassify(db)
        for o in (o_non_target, o_low_conf, o_locked):
            db.refresh(o)
        assert o_non_target.product_id is None
        assert o_non_target.approved is False
        assert o_low_conf.classification_confidence < 80
        assert o_low_conf.approved is False
        assert o_locked.product_id == plus.id
        assert o_locked.approved is True

        # Single-offer reclassify also demotes when dropping to None.
        reclassify_offer(o_locked.id, db)
        db.refresh(o_locked)
        assert o_locked.product_id is None
        assert o_locked.approved is False
    engine.dispose()


def test_update_offer_manual_slug_override_recomputes_delivery_comparable_and_fingerprint():
    from app.routers.admin import update_offer
    from app.schemas import AdminOfferUpdate

    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        plus = Product(slug="chatgpt-plus", platform="OpenAI", display_name="ChatGPT Plus")
        sms = Product(slug="chatgpt-access-service", platform="手机接码", display_name="手机接码")
        shop = Shop(token="OV1", name="Override Shop", source_url="https://example.com", platform="ldxp")
        db.add_all([plus, sms, shop])
        db.flush()

        raw = RawProduct(
            shop_id=shop.id,
            source_product_key="ov-1",
            original_name="ChatGPT Plus 独享成品号 月卡 质保30天",
            original_category="GPT",
        )
        db.add(raw)
        db.flush()
        offer = Offer(
            raw_product_id=raw.id,
            product_id=sms.id,
            shop_id=shop.id,
            delivery_type="verification_service",
            is_comparable=True,
            item_fingerprint="stale-sms-fp",
            active=True,
            approved=True,
        )
        db.add(offer)
        db.commit()

        # Override from SMS service to ChatGPT Plus -> delivery_type & fingerprint must update.
        update_offer(offer.id, AdminOfferUpdate(product_slug="chatgpt-plus"), db)
        db.refresh(offer)
        assert offer.product_id == plus.id
        assert offer.delivery_type == "finished_account"
        assert offer.is_comparable is True
        assert offer.item_fingerprint != "stale-sms-fp"
        fp_plus = offer.item_fingerprint

        # Override to empty slug -> unclassified, is_comparable=False, fingerprint updated.
        update_offer(offer.id, AdminOfferUpdate(product_slug=""), db)
        db.refresh(offer)
        assert offer.product_id is None
        assert offer.is_comparable is False
        assert offer.item_fingerprint != fp_plus
    engine.dispose()
