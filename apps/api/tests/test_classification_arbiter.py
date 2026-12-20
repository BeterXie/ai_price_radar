from __future__ import annotations

from decimal import Decimal
import json

from pydantic import SecretStr
import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from app.database import Base
from app.models import ClassificationDecision, Offer, Product, RawProduct, Shop
from app.routers.admin import (
    get_classification_ai_settings,
    list_classification_decisions,
    reclassify,
    resolve_classification_decision,
    retry_classification_decision,
    update_classification_ai_settings,
    update_offer,
)
from app.schemas import AdminOfferUpdate, BotAISettingsUpdate, ClassificationAISettingsUpdate, ClassificationDecisionResolve
from app.services import bot_ai_settings, classification_ai_settings, classification_arbiter
from app.services.classification_arbiter import (
    ArbiterProviderError,
    LLMVerdict,
    compute_classification_hash,
    process_pending_decisions_batch,
    validate_verdict_semantics,
)
from fastapi import Response


@pytest.fixture
def db_session(monkeypatch):
    monkeypatch.setenv("CREDENTIAL_ENCRYPTION_KEY", "MDEyMzQ1Njc4OWFiY2RlZjAxMjM0NTY3ODlhYmNkZWY=")
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        yield db
    engine.dispose()


def test_content_hash_collapses_restock_timestamps_and_separates_price_bands():
    h1 = compute_classification_hash("7.25 19:30 新货 普拉斯成品号", "ChatGPT", "<p>月卡独享</p>", "18.00", "ldxp")
    h2 = compute_classification_hash("7.26 10:00 新货 普拉斯成品号", "ChatGPT", "<div>月卡独享</div>", "22.50", "ldxp")
    h3 = compute_classification_hash("7.26 10:00 新货 普拉斯成品号", "ChatGPT", "<div>月卡独享</div>", "120.00", "ldxp")
    assert h1 == h2
    assert h1 != h3


def test_classification_ai_settings_fallback_and_dedicated_override(db_session):
    # Initially neither dedicated nor bot_ai configured -> disabled.
    initial = get_classification_ai_settings(Response(), db_session)
    assert initial.enabled is True
    assert initial.use_bot_ai_fallback is True
    assert initial.effective_source == "disabled"

    # Configure bot_ai_settings -> classification_ai automatically falls back to bot_ai!
    bot_cfg = bot_ai_settings.prepare_config(
        BotAISettingsUpdate(
            enabled=True,
            base_url="https://api.openai.com/v1",
            model="gpt-4o-mini",
            api_key=SecretStr("sk-bot-secret-123"),
        ),
        bot_ai_settings.read_stored_config(db_session),
    )
    bot_ai_settings.save_config(db_session, bot_cfg)

    after_bot = get_classification_ai_settings(Response(), db_session)
    assert after_bot.bot_ai_fallback_available is True
    assert after_bot.effective_source == "bot_ai"
    assert after_bot.effective_model == "gpt-4o-mini"
    runtime, source = classification_ai_settings.resolve_runtime_config(db_session)
    assert source == "bot_ai"
    assert runtime is not None and runtime.api_key.get_secret_value() == "sk-bot-secret-123"

    # Configure dedicated classification_ai -> overrides bot_ai.
    updated = update_classification_ai_settings(
        ClassificationAISettingsUpdate(
            enabled=True,
            use_bot_ai_fallback=True,
            base_url="https://dedicated.example/v1",
            model="deepseek-chat",
            api_key=SecretStr("sk-dedicated-999"),
            daily_limit=150,
            min_auto_approve_confidence=88,
        ),
        Response(),
        db_session,
    )
    assert updated.effective_source == "dedicated"
    assert updated.effective_model == "deepseek-chat"
    assert updated.api_key_configured is True
    runtime2, source2 = classification_ai_settings.resolve_runtime_config(db_session)
    assert source2 == "dedicated"
    assert runtime2 is not None and runtime2.api_key.get_secret_value() == "sk-dedicated-999"

    # Changing base_url without new key or clear_api_key must fail (anti-exfiltration).
    with pytest.raises(ValueError, match="更换接口地址"):
        classification_ai_settings.prepare_config(
            ClassificationAISettingsUpdate(
                enabled=True,
                base_url="https://other.example/v1",
                model="deepseek-chat",
            ),
            classification_ai_settings.read_stored_config(db_session),
            bot_ai_available=True,
        )

    # Disabling classification_ai stops arbitration even when bot_ai is available.
    disabled = update_classification_ai_settings(
        ClassificationAISettingsUpdate(
            enabled=False,
            use_bot_ai_fallback=True,
            base_url="https://dedicated.example/v1",
            model="deepseek-chat",
        ),
        Response(),
        db_session,
    )
    assert disabled.effective_source == "disabled"
    assert classification_ai_settings.resolve_runtime_config(db_session) == (None, "disabled")


def test_arbiter_end_to_end_resolution_and_negative_guards(db_session, monkeypatch):
    # Seed products + bot_ai fallback.
    plus = Product(slug="chatgpt-plus", platform="OpenAI", display_name="ChatGPT Plus")
    account = Product(slug="chatgpt-account", platform="OpenAI", display_name="ChatGPT Free")
    pro200 = Product(slug="chatgpt-pro-200", platform="OpenAI", display_name="ChatGPT Pro 200")
    shop1 = Shop(token="S1", name="Shop 1", source_url="https://s1.example", platform="ldxp")
    shop2 = Shop(token="S2", name="Shop 2", source_url="https://s2.example", platform="ldxp")
    db_session.add_all([plus, account, pro200, shop1, shop2])
    db_session.flush()

    bot_cfg = bot_ai_settings.prepare_config(
        BotAISettingsUpdate(
            enabled=True,
            base_url="https://api.openai.com/v1",
            model="gpt-4o-mini",
            api_key=SecretStr("sk-test-arbiter"),
        ),
        bot_ai_settings.read_stored_config(db_session),
    )
    bot_ai_settings.save_config(db_session, bot_cfg)

    # Two shops selling the same gray-zone product with different restock dates (same content_hash!)
    # plus a locked offer that must never be overwritten.
    raw1 = RawProduct(shop_id=shop1.id, source_product_key="k1", original_name="7.25 19:30 普拉斯成品号", original_category="ChatGPT")
    raw2 = RawProduct(shop_id=shop2.id, source_product_key="k2", original_name="7.26 10:00 普拉斯成品号", original_category="ChatGPT")
    raw_locked = RawProduct(shop_id=shop2.id, source_product_key="k3", original_name="7.26 10:00 普拉斯成品号", original_category="ChatGPT")
    db_session.add_all([raw1, raw2, raw_locked])
    db_session.flush()

    o1 = Offer(raw_product_id=raw1.id, product_id=account.id, shop_id=shop1.id, price=Decimal("18.00"), approved=False, active=True, classification_confidence=68)
    o2 = Offer(raw_product_id=raw2.id, product_id=account.id, shop_id=shop2.id, price=Decimal("22.00"), approved=False, active=True, classification_confidence=68)
    o_locked = Offer(
        raw_product_id=raw_locked.id, product_id=account.id, shop_id=shop2.id,
        price=Decimal("22.00"), approved=True, active=True, classification_confidence=100, tags=["manual_override"],
    )
    db_session.add_all([o1, o2, o_locked])
    db_session.commit()

    # Reclassify enqueues the gray-zone content_hash once (deduped across both shops).
    reclassify(db_session)
    decisions = list(db_session.scalars(select(ClassificationDecision)))
    assert len(decisions) == 1
    assert decisions[0].status == "pending"

    # Mock LLM returning a clean high-confidence verdict.
    monkeypatch.setattr(
        classification_arbiter,
        "call_classification_llm",
        lambda *_args, **_kwargs: LLMVerdict(
            product_slug="chatgpt-plus",
            delivery_type="finished_account",
            confidence=93,
            reason="标题中“普拉斯”为 Plus 谐音成品号",
        ),
    )

    stats = process_pending_decisions_batch(db_session, batch_size=5)
    assert stats["resolved"] == 1
    assert stats["offers_updated"] == 2

    db_session.refresh(o1)
    db_session.refresh(o2)
    db_session.refresh(o_locked)
    assert o1.product_id == plus.id and o1.approved is True and "llm_verified" in (o1.tags or [])
    assert o2.product_id == plus.id and o2.approved is True and "llm_verified" in (o2.tags or [])
    assert o_locked.product_id == account.id and o_locked.classification_confidence == 100

    # Negative guard 1: semantic conflict (paid subscription + verification_service) -> needs_manual!
    ok, msg = validate_verdict_semantics(
        LLMVerdict(product_slug="chatgpt-plus", delivery_type="verification_service", confidence=95, reason="bad"),
        {"chatgpt-plus", "chatgpt-account"},
    )
    assert not ok and "incompatible" in msg

    # Negative guard 2: unknown slug -> needs_manual!
    ok2, msg2 = validate_verdict_semantics(
        LLMVerdict(product_slug="nonexistent-slug", delivery_type="finished_account", confidence=95, reason="bad"),
        {"chatgpt-plus"},
    )
    assert not ok2 and "unknown" in msg2

    # Negative guard 3: provider failures retry up to 3 times then mark failed.
    d_fail = ClassificationDecision(
        content_hash="deadbeef" * 8,
        source_kind="llm",
        status="pending",
        sample_title="疑似冲突商品",
        source_platform="ldxp",
    )
    db_session.add(d_fail)
    db_session.commit()

    def raise_err(*_args, **_kwargs):
        raise ArbiterProviderError("HTTPStatusError")

    monkeypatch.setattr(classification_arbiter, "call_classification_llm", raise_err)
    for expected_attempts in (1, 2, 3):
        d_fail.next_attempt_at = None
        db_session.commit()
        process_pending_decisions_batch(db_session, batch_size=5)
        db_session.refresh(d_fail)
        assert d_fail.attempts == expected_attempts
    assert d_fail.status == "failed"

    # Admin retry resets status to pending; admin resolve promotes to manual_pattern.
    retry_classification_decision(d_fail.id, db_session)
    db_session.refresh(d_fail)
    assert d_fail.status == "pending" and d_fail.attempts == 0

    resolved_resp = resolve_classification_decision(
        d_fail.id,
        ClassificationDecisionResolve(product_slug="chatgpt-plus"),
        db=db_session,
    )
    assert resolved_resp["ok"] is True
    db_session.refresh(d_fail)
    assert d_fail.source_kind == "manual_pattern" and d_fail.status == "resolved"


def test_manual_override_apply_to_similar_propagates_and_persists_across_reclassify(db_session):
    plus = Product(slug="chatgpt-plus", platform="OpenAI", display_name="ChatGPT Plus")
    pro = Product(slug="chatgpt-pro-200", platform="OpenAI", display_name="ChatGPT Pro 200")
    shop1 = Shop(token="M1", name="Shop M1", source_url="https://m1.example", platform="ldxp")
    shop2 = Shop(token="M2", name="Shop M2", source_url="https://m2.example", platform="ldxp")
    db_session.add_all([plus, pro, shop1, shop2])
    db_session.flush()

    raw1 = RawProduct(shop_id=shop1.id, source_product_key="p1", original_name="7.25 神秘高阶AI成品", original_category="AI")
    raw2 = RawProduct(shop_id=shop2.id, source_product_key="p2", original_name="7.26 神秘高阶AI成品", original_category="AI")
    db_session.add_all([raw1, raw2])
    db_session.flush()

    o1 = Offer(raw_product_id=raw1.id, product_id=None, shop_id=shop1.id, price=Decimal("600.00"), approved=False, active=True)
    o2 = Offer(raw_product_id=raw2.id, product_id=None, shop_id=shop2.id, price=Decimal("620.00"), approved=False, active=True)
    db_session.add_all([o1, o2])
    db_session.commit()

    resp = update_offer(o1.id, AdminOfferUpdate(product_slug="chatgpt-pro-200", apply_to_similar=True), db_session)
    assert resp["ok"] is True
    assert resp["propagated"] == 1

    db_session.refresh(o1)
    db_session.refresh(o2)
    assert o1.product_id == pro.id
    assert o2.product_id == pro.id
    assert o2.approved is True
    assert "pattern_override" in (o2.tags or [])

    # Reclassify keeps the cached manual_pattern on newly arrived identical listings too!
    raw3 = RawProduct(shop_id=shop2.id, source_product_key="p3", original_name="7.27 神秘高阶AI成品", original_category="AI")
    db_session.add(raw3)
    db_session.flush()
    o3 = Offer(raw_product_id=raw3.id, product_id=None, shop_id=shop2.id, price=Decimal("610.00"), approved=False, active=True)
    db_session.add(o3)
    db_session.commit()

    reclassify(db_session)
    db_session.refresh(o3)
    assert o3.product_id == pro.id
    assert o3.approved is True
    assert "pattern_override" in (o3.tags or [])

    # List endpoint returns the recorded decision cleanly.
    items = list_classification_decisions(status="resolved", response=Response(), db=db_session)
    assert len(items) == 1
    assert items[0].source_kind == "manual_pattern"

    # Updating the saved manual_pattern later must re-sync ALL pattern_override offers (o1, o2, o3)
    # and clear any stale delivery_type override.
    from app.routers.admin import resolve_classification_decision
    from app.schemas import ClassificationDecisionResolve

    decision_row = db_session.get(ClassificationDecision, items[0].id)
    decision_row.delivery_type = "verification_service"  # simulate stale/invalid delivery override
    db_session.commit()

    resolve_resp = resolve_classification_decision(
        items[0].id,
        ClassificationDecisionResolve(product_slug="chatgpt-plus", reason="修正该同类模式为Plus"),
        db_session,
    )
    assert resolve_resp["ok"] is True
    assert resolve_resp["propagated"] == 3
    for offer in (o1, o2, o3):
        db_session.refresh(offer)
        assert offer.product_id == plus.id
        assert offer.delivery_type != "verification_service"
