from decimal import Decimal
import json

from fastapi.testclient import TestClient
import httpx
from pydantic import SecretStr
import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.core.config import get_settings
from app.database import Base, get_db
from app.main import app
from app.models import Offer, Product, RawProduct, ReportRateLimit, Shop
from app.services.jev_review import ReviewUnavailable, _terms, review_listing


@pytest.mark.parametrize("exclusion", ["不含", "并非", "不带", "未开通", "未订阅", "不包含"])
def test_jev_preserves_negative_plan_terms(exclusion):
    assert _terms(f"ChatGPT {exclusion} Plus 成品账号") == ["chatgpt", exclusion, "plus", "成品账号"]


def test_jev_distinguishes_required_upgrades_from_already_subscribed_accounts():
    assert _terms("需自行升级 Plus") == ["需", "自行升级", "plus"]
    assert _terms("无需自行升级 Plus") == ["无需", "自行升级", "plus"]


@pytest.fixture
def fixture_offer(monkeypatch):
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    monkeypatch.setattr(get_settings(), "admin_api_key", "review-admin-test")
    monkeypatch.setattr(get_settings(), "llmp_jev_api_key", SecretStr("review-model-test"))
    with Session(engine) as db:
        shop = Shop(token="LOCAL", name="Private name", source_url="https://example.org/private", platform="ldxp")
        plus = Product(slug="chatgpt-plus", platform="OpenAI", display_name="Plus")
        free = Product(slug="chatgpt-account", platform="OpenAI", display_name="Free")
        db.add_all([shop, plus, free])
        db.flush()
        raw = RawProduct(
            source_product_key="sample", shop_id=shop.id,
            original_name="Plus独享成品号 账密 未接马 person@example.org 13812345678",
            original_category="Plus成品号 联系管理员", raw_json={"description": "保密说明"},
        )
        db.add(raw)
        db.flush()
        offer = Offer(shop_id=shop.id, raw_product_id=raw.id, product_id=free.id, approved=False,
                      stock_count=55, price=Decimal("4.60"), tags=["manual_override"])
        db.add(offer)
        db.commit()
        offer_id = offer.id
        db.rollback()
        app.dependency_overrides[get_db] = lambda: db
        try:
            yield db, offer_id, TestClient(app), {"X-Admin-Key": "review-admin-test"}
        finally:
            app.dependency_overrides.pop(get_db, None)
    engine.dispose()


def test_admin_review_never_overwrites_manual_decisions_or_sends_raw_data(fixture_offer, monkeypatch):
    db, offer_id, client, headers = fixture_offer
    path = f"/api/v1/admin/offers/{offer_id}/classification-review"
    assert client.post(path).status_code == 401
    assert client.post("/api/v1/admin/offers/999/classification-review", headers=headers).status_code == 404

    def respond(_self, request):
        assert not db.in_transaction()
        assert request.url == "https://llmp.org/v1/systemone"
        assert request.headers["authorization"] == "Bearer review-model-test"
        body = json.loads(request.content)
        assert body["model"] == "jev-latest"
        assert json.loads(body["state"]) == {"title_terms": ["plus", "独享", "成品号", "账密", "未接马"],
                                              "category_terms": ["plus", "成品号"]}
        assert "Subscribed ChatGPT Plus" in body["questions"]["plan"]["criteria"]["p0"]
        return httpx.Response(200, json={"answers": {"plan": {"choice": "p0", "confidence": 0.93}}})

    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", respond)
    result = client.post(path, headers=headers)
    assert result.status_code == 200
    assert result.headers["cache-control"] == "no-store"
    assert result.json() == dict(offer_id=offer_id, rule_slug="chatgpt-plus", current_slug="chatgpt-account",
                                 suggestion="chatgpt-plus", confidence=0.93, needs_review=True)
    saved = db.get(Offer, offer_id)
    assert saved.product.slug == "chatgpt-account"
    assert saved.price == Decimal("4.60") and saved.stock_count == 55
    assert not saved.approved and saved.tags == ["manual_override"]
    # Limit accounting commits independently, before the remote request.
    assert db.scalars(select(ReportRateLimit.request_count)).one() == 2


def test_unavailable_jev_is_optional_and_does_not_expose_errors(fixture_offer, monkeypatch):
    db, offer_id, client, headers = fixture_offer
    path = f"/api/v1/admin/offers/{offer_id}/classification-review"
    calls = []

    def redirect(_self, request):
        calls.append(str(request.url))
        return httpx.Response(307, headers={"location": "https://example.org/private"}, text="private body")

    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", redirect)
    response = client.post(path, headers=headers)
    assert response.status_code == 503 and "private" not in response.text
    monkeypatch.setattr(get_settings(), "llmp_jev_api_key", SecretStr(""))
    assert client.post(path, headers=headers).status_code == 503
    assert calls == ["https://llmp.org/v1/systemone"]


@pytest.mark.parametrize(("choice", "confidence", "valid"), [
    ("p0", 1.1, False), ("p0", -0.3, False), ("p0", "1", False), ("p0", True, False),
    ("p9", 0.9, False), ("other", 0.99, True), ("p0", 0.4, True), ("p0", 0.9, True),
])
def test_review_rejects_invalid_output_and_flags_uncertainty(monkeypatch, choice, confidence, valid):
    def respond(_self, request):
        return httpx.Response(200, json={"answers": {"plan": {"choice": choice, "confidence": confidence}}})

    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", respond)
    args = dict(title="ChatGPT Plus", category="", rule_slug="chatgpt-plus", current_slug="chatgpt-plus",
                products={"chatgpt-plus": ("OpenAI", "Plus")}, key=SecretStr("test"))
    if not valid:
        with pytest.raises(ReviewUnavailable):
            review_listing(**args)
    else:
        review = review_listing(**args)
        assert review["needs_review"] == (choice == "other" or confidence < 0.85)
        assert review["suggestion"] == (None if choice == "other" else "chatgpt-plus")
