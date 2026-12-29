from __future__ import annotations

from datetime import datetime, timedelta, timezone
from decimal import Decimal

from fastapi.testclient import TestClient
import pytest
from sqlalchemy import create_engine, event, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.config import get_settings
from app.database import Base, get_db
from app.main import app
from app.models import (
    CatalogSnapshot,
    ClassificationDecision,
    Offer,
    OfferClick,
    OfferHistory,
    OfferProbeRequest,
    Product,
    RawProduct,
    Shop,
)
from app.services import offer_probe
from app.services.catalog import clear_public_read_caches


@pytest.fixture
def env(monkeypatch):
    monkeypatch.setenv("DETECTOR_WORKER_KEY", "test-detector-worker-key-32-bytes-minimum")
    monkeypatch.setenv("ADMIN_API_KEY", "test-admin-key-32-bytes-minimum-123456")
    get_settings.cache_clear()
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine)

    def override_db():
        with factory() as db:
            yield db

    app.dependency_overrides[get_db] = override_db
    clear_public_read_caches()
    now = datetime.now(timezone.utc)
    with factory() as db:
        snap = CatalogSnapshot(source="test", published_at=now)
        prod = Product(slug="chatgpt-plus", platform="OpenAI", display_name="ChatGPT Plus")
        shop_16688 = Shop(token="16688-S100", name="16688店", source_url="https://www.16688.com.cn/shop/S100", platform="16688")
        shop_ldxp = Shop(token="LDXP_HOT_1", name="LDXP店", source_url="https://pay.ldxp.cn/shop/LDXP_HOT_1", platform="ldxp")
        db.add_all([snap, prod, shop_16688, shop_ldxp])
        db.flush()

        raw_16688 = RawProduct(
            shop_id=shop_16688.id,
            source_product_key="16688:G888",
            original_name="ChatGPT Plus 独享成品号",
            original_category="GPT",
            source_url="https://www.16688.com.cn/goods/G888",
        )
        raw_ldxp = RawProduct(
            shop_id=shop_ldxp.id,
            source_product_key="L999",
            original_name="ChatGPT Plus 月卡成品",
            original_category="GPT",
            source_url="https://pay.ldxp.cn/item/L999",
        )
        db.add_all([raw_16688, raw_ldxp])
        db.flush()

        o_16688 = Offer(
            raw_product_id=raw_16688.id,
            product_id=prod.id,
            shop_id=shop_16688.id,
            snapshot_id=snap.id,
            price=Decimal("58.00"),
            currency="CNY",
            stock_count=3,
            stock_status="in_stock",
            active=True,
            approved=True,
            observed_at=now - timedelta(minutes=25),
            source_url="https://www.16688.com.cn/goods/G888",
        )
        o_ldxp = Offer(
            raw_product_id=raw_ldxp.id,
            product_id=prod.id,
            shop_id=shop_ldxp.id,
            snapshot_id=snap.id,
            price=Decimal("48.00"),
            currency="CNY",
            stock_count=2,
            stock_status="in_stock",
            active=True,
            approved=True,
            observed_at=now - timedelta(minutes=25),
            source_url="https://pay.ldxp.cn/item/L999",
        )
        db.add_all([o_16688, o_ldxp])
        db.commit()
        ids = {"16688": o_16688.id, "ldxp": o_ldxp.id}

    try:
        yield factory, TestClient(app), ids
    finally:
        app.dependency_overrides.clear()
        get_settings.cache_clear()
        engine.dispose()


def test_hot_probe_selection_does_not_fetch_merchant_payloads(env):
    factory, _client, ids = env
    with factory() as db:
        offer = db.get(Offer, ids["16688"])
        offer.raw_product.raw_json = {"description": "large merchant payload " * 5000}
        db.commit()
    statements = []
    def capture(_conn, _cursor, statement, _params, _context, _many):
        statements.append(statement)
    with factory() as db:
        engine = db.get_bind()
        event.listen(engine, "before_cursor_execute", capture)
        try:
            assert offer_probe.enqueue_hot_16688_probes(db) == 1
        finally:
            event.remove(engine, "before_cursor_execute", capture)
        assert db.scalar(select(OfferProbeRequest.target_key)) == "G888"
    assert not any("raw_json" in sql or "description_text" in sql for sql in statements)


def test_internal_offer_probe_auth_claim_and_live_writeback(env):
    factory, client, ids = env
    headers = {"X-Detector-Worker-Key": "test-detector-worker-key-32-bytes-minimum"}

    # Negative auth check: bad/missing key rejected.
    assert client.post("/api/v1/internal/offer-probes/claim", json={"platform": "16688"}).status_code == 401
    assert client.post(
        "/api/v1/internal/offer-probes/claim",
        json={"platform": "16688"},
        headers={"X-Detector-Worker-Key": "wrong-key"},
    ).status_code == 401

    # Enqueue via hot scheduler -> picks up stale low-stock 16688 offer.
    with factory() as db:
        assert offer_probe.enqueue_hot_16688_probes(db) == 1
        # Dedupe: calling again immediately enqueues 0.
        assert offer_probe.enqueue_hot_16688_probes(db) == 0

    claimed = client.post("/api/v1/internal/offer-probes/claim", json={"platform": "16688", "limit": 5}, headers=headers)
    assert claimed.status_code == 200
    items = claimed.json()
    assert len(items) == 1
    assert items[0]["offer_id"] == ids["16688"]
    assert items[0]["target_key"] == "G888"

    # Detector reports live out-of-stock + price change.
    probe_id = items[0]["probe_id"]
    reported = client.post(
        f"/api/v1/internal/offer-probes/{probe_id}/result",
        json={"status": "done", "stock_status": "out_of_stock", "stock_count": 0, "price": "62.00"},
        headers=headers,
    )
    assert reported.status_code == 200
    assert reported.json()["offer_updated"] is True

    with factory() as db:
        offer = db.get(Offer, ids["16688"])
        assert offer.stock_status == "out_of_stock"
        assert offer.stock_count == 0
        assert offer.price == Decimal("62.00")
        assert db.scalar(select(OfferHistory).where(OfferHistory.offer_id == offer.id)) is not None

    # Duplicate/stale result submission for an already-completed probe must be ignored and never overwrite live state.
    dup = client.post(
        f"/api/v1/internal/offer-probes/{probe_id}/result",
        json={"status": "done", "stock_status": "in_stock", "stock_count": 99, "price": "10.00"},
        headers=headers,
    )
    assert dup.status_code == 200
    assert dup.json()["ok"] is False
    assert dup.json()["stale"] is True
    assert dup.json()["offer_updated"] is False
    with factory() as db:
        offer = db.get(Offer, ids["16688"])
        assert offer.stock_status == "out_of_stock"
        assert offer.price == Decimal("62.00")

    # Public /verify endpoint must NOT exist (prevents unauthenticated click-flood DoS).
    public_verify = client.post(f"/api/v1/offers/{ids['16688']}/verify")
    assert public_verify.status_code in (404, 405)


def test_admin_only_probe_endpoint_and_global_queue_cap(env):
    factory, client, ids = env
    # Unauthenticated caller rejected.
    assert client.post(f"/api/v1/admin/offers/{ids['ldxp']}/probe").status_code in (401, 403)

    # Admin caller can queue priority=1 LDXP hot refresh.
    admin_headers = {"X-Admin-Key": "test-admin-key-32-bytes-minimum-123456"}
    resp = client.post(f"/api/v1/admin/offers/{ids['ldxp']}/probe", headers=admin_headers)
    assert resp.status_code == 200
    body = resp.json()
    assert body["ok"] is True
    assert body["platform"] == "ldxp"
    assert body["queued"] is True

    with factory() as db:
        tokens = offer_probe.select_hot_ldxp_shop_tokens(db, max_shops=5)
        assert tokens == ["LDXP_HOT_1"]
        requested = db.scalar(select(OfferProbeRequest.created_at).where(OfferProbeRequest.platform == "ldxp"))
        assert offer_probe.mark_ldxp_probes_done(db, {tokens[0]: requested - timedelta(seconds=1)}) == 0
        assert offer_probe.mark_ldxp_probes_done(db, {tokens[0]: requested}) == 1
        db.commit()
        probe = db.scalar(select(OfferProbeRequest).where(OfferProbeRequest.platform == "ldxp"))
        assert probe.status == "done"

        # Global queue cap prevents unbounded pending probes even under burst demand.
        offer_16688 = db.get(Offer, ids["16688"])
        blocked, created = offer_probe.enqueue_offer_probe(
            db, offer_16688, priority=1, cooldown_seconds=0, max_pending_priority1=0,
        )
        assert blocked is None and created is False
        blocked_total, created_total = offer_probe.enqueue_offer_probe(
            db, offer_16688, priority=2, cooldown_seconds=0, max_pending_total=0,
        )
        assert blocked_total is None and created_total is False


def test_one_click_feedback_auto_demotes_only_after_two_distinct_reporters_and_queues_reclassification(env, monkeypatch):
    from app.routers import public as public_router

    factory, client, ids = env
    offer_id = ids["16688"]
    monkeypatch.setattr(public_router, "_client_address", lambda req: req.headers.get("X-Test-IP", "198.51.100.1"))

    # First reporter from IP A: queues priority=1 probe, does NOT demote yet.
    r1 = client.post(
        "/api/v1/reports",
        json={"offer_id": offer_id, "kind": "unavailable", "message": "用户一键反馈：原站已无货，请求优先核验库存"},
        headers={"X-Test-IP": "198.51.100.10"},
    )
    assert r1.status_code == 201
    with factory() as db:
        assert db.get(Offer, offer_id).stock_status == "in_stock"
        assert db.scalar(select(OfferProbeRequest).where(OfferProbeRequest.offer_id == offer_id, OfferProbeRequest.priority == 1)) is not None

    # Second report from SAME IP A: must NOT trigger auto-demotion (anti-abuse check).
    r1_dup = client.post(
        "/api/v1/reports",
        json={"offer_id": offer_id, "kind": "unavailable", "message": "用户一键反馈：再次确认原站无货，请求复核"},
        headers={"X-Test-IP": "198.51.100.10"},
    )
    assert r1_dup.status_code == 201
    with factory() as db:
        assert db.get(Offer, offer_id).stock_status == "in_stock"

    # Report from a SECOND distinct IP B: auto-demotes stock_status to unknown!
    r2 = client.post(
        "/api/v1/reports",
        json={"offer_id": offer_id, "kind": "unavailable", "message": "用户一键反馈：我也看到原站缺货无法购买"},
        headers={"X-Test-IP": "198.51.100.20"},
    )
    assert r2.status_code == 201
    with factory() as db:
        assert db.get(Offer, offer_id).stock_status == "unknown"

    # Misclassified feedback queues a pending ClassificationDecision for async LLM / admin review.
    r_cls = client.post(
        "/api/v1/reports",
        json={"offer_id": ids["ldxp"], "kind": "misclassified", "message": "用户一键反馈：该商品分类不准确，请求重新仲裁"},
        headers={"X-Test-IP": "198.51.100.30"},
    )
    assert r_cls.status_code == 201
    with factory() as db:
        decision = db.scalar(select(ClassificationDecision))
        assert decision is not None
        assert decision.status == "pending"
        assert "user_reported_misclassified" in (decision.review_reasons or [])


def test_recent_click_heat_prioritizes_hot_16688_and_ldxp_refresh(env):
    factory, _client, ids = env
    now = datetime.now(timezone.utc)
    with factory() as db:
        snap = db.scalar(select(CatalogSnapshot))
        prod = db.scalar(select(Product))
        shop_16688 = db.scalar(select(Shop).where(Shop.platform == "16688"))
        # Add a second 16688 offer with recent clicks in the last 2h -> should get priority=1 ahead of unclicked offer.
        raw_hot = RawProduct(
            shop_id=shop_16688.id,
            source_product_key="16688:GHOT",
            original_name="ChatGPT Plus 热门商品",
            original_category="GPT",
            source_url="https://www.16688.com.cn/goods/GHOT",
        )
        shop_ldxp_hot = Shop(token="LDXP_SUPER_HOT", name="超热LDXP", source_url="https://pay.ldxp.cn/shop/LDXP_SUPER_HOT", platform="ldxp")
        db.add_all([raw_hot, shop_ldxp_hot])
        db.flush()
        raw_ldxp_hot = RawProduct(
            shop_id=shop_ldxp_hot.id,
            source_product_key="LHOT",
            original_name="ChatGPT Plus 热门LDXP",
            original_category="GPT",
            source_url="https://pay.ldxp.cn/item/LHOT",
        )
        db.add(raw_ldxp_hot)
        db.flush()
        offer_hot_16688 = Offer(
            raw_product_id=raw_hot.id,
            product_id=prod.id,
            shop_id=shop_16688.id,
            snapshot_id=snap.id,
            price=Decimal("70.00"),
            currency="CNY",
            stock_count=50,
            stock_status="in_stock",
            active=True,
            approved=True,
            observed_at=now - timedelta(minutes=6),  # Stale for 5m click-hot tier, fresher than 8m normal tier!
            source_url="https://www.16688.com.cn/goods/GHOT",
        )
        offer_hot_ldxp = Offer(
            raw_product_id=raw_ldxp_hot.id,
            product_id=prod.id,
            shop_id=shop_ldxp_hot.id,
            snapshot_id=snap.id,
            price=Decimal("60.00"),
            currency="CNY",
            stock_count=50,
            stock_status="in_stock",
            active=True,
            approved=True,
            observed_at=now - timedelta(minutes=20),
            source_url="https://pay.ldxp.cn/item/LHOT",
        )
        db.add_all([offer_hot_16688, offer_hot_ldxp])
        db.flush()
        # Record 3 recent clicks on offer_hot_16688 and 2 on offer_hot_ldxp.
        for i in range(3):
            db.add(OfferClick(offer_id=offer_hot_16688.id, shop_id=shop_16688.id, ip_hash=f"h16688-{i}", created_at=now - timedelta(minutes=10)))
        for i in range(2):
            db.add(OfferClick(offer_id=offer_hot_ldxp.id, shop_id=shop_ldxp_hot.id, ip_hash=f"hldxp-{i}", created_at=now - timedelta(minutes=10)))
        db.commit()

        enqueued = offer_probe.enqueue_hot_16688_probes(db, max_offers=10)
        assert enqueued == 2
        claimed = offer_probe.claim_offer_probes(db, platform="16688", limit=10)
        # Clicked offer (priority=1) must be claimed BEFORE the unclicked low-stock offer (priority=2).
        assert [c.target_key for c in claimed] == ["GHOT", "G888"]
        assert claimed[0].priority == 1
        assert claimed[1].priority == 2

        ldxp_tokens = offer_probe.select_hot_ldxp_shop_tokens(db, max_shops=5)
        # Recently clicked LDXP shop must come FIRST ahead of unclicked low-stock shop.
        assert ldxp_tokens[0] == "LDXP_SUPER_HOT"
        assert "LDXP_HOT_1" in ldxp_tokens
