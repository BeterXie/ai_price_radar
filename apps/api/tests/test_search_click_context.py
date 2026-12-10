"""Search attribution on offer clicks and the query popularity aggregation."""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.database import Base, get_db
from app.main import app
from app.models import CatalogSnapshot, Offer, OfferClick, Product, RawProduct, Shop, UserActionLog
from app.services.search_popularity import aggregate_click_rows, click_weight, popularity_bucket


@pytest.fixture
def click_env():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine)
    now = datetime.now(timezone.utc)
    with factory() as db:
        snapshot = CatalogSnapshot(source="test", published_at=now)
        shop = Shop(token="click-shop", name="点击店铺", source_url="https://click.example", platform="16688")
        product = Product(slug="gemini-pro", platform="Gemini", display_name="Google AI Pro")
        db.add_all([snapshot, shop, product])
        db.flush()
        offer_ids = []
        for index in range(2):
            raw = RawProduct(shop_id=shop.id, source_product_key=f"k{index}", original_name=f"Google AI Pro {index}")
            db.add(raw)
            db.flush()
            offer = Offer(
                raw_product_id=raw.id, shop_id=shop.id, product_id=product.id, snapshot_id=snapshot.id,
                price=Decimal("99"), currency="CNY", stock_status="in_stock", active=True, approved=True,
                observed_at=now, is_comparable=True, delivery_type="finished_account",
                item_fingerprint="fp-gemini" if index == 0 else "", source_url=f"https://click.example/{index}",
            )
            db.add(offer)
            db.flush()
            offer_ids.append(offer.id)
        db.commit()
        product_id = product.id

    def override_db():
        with factory() as db:
            yield db

    app.dependency_overrides[get_db] = override_db
    try:
        yield factory, TestClient(app), offer_ids, product_id
    finally:
        app.dependency_overrides.clear()
        engine.dispose()


def _logs(factory) -> list[UserActionLog]:
    with factory() as db:
        return list(db.scalars(select(UserActionLog).where(UserActionLog.action_type == "offer_click").order_by(UserActionLog.id)))


def test_click_with_search_context_stores_normalized_query_and_group(click_env):
    factory, client, offer_ids, product_id = click_env
    response = client.post(f"/api/v1/offers/{offer_ids[0]}/click", content=json.dumps({"q": "  Ｇｅｍｉｎｉ   PRO ", "position": 3}))
    assert response.status_code == 200 and response.json()["recorded"] is True
    extra = _logs(factory)[0].extra_data
    assert extra["q"] == "gemini pro"
    assert extra["position"] == 3
    assert extra["product_id"] == product_id
    assert extra["fingerprint"] == "fp-gemini"
    assert isinstance(extra["ip_hash"], str) and extra["ip_hash"]
    assert extra["shop_id"] and Decimal(extra["price"]) == Decimal("99")


def test_click_context_via_query_params_and_fallback_fingerprint(click_env):
    factory, client, offer_ids, _ = click_env
    response = client.post(f"/api/v1/offers/{offer_ids[1]}/click", params={"q": "gemini", "position": "12"})
    assert response.json()["recorded"] is True
    extra = _logs(factory)[0].extra_data
    assert (extra["q"], extra["position"], extra["fingerprint"]) == ("gemini", 12, f"offer-{offer_ids[1]}")


@pytest.mark.parametrize("body", [
    {"q": "gemini", "position": 0},
    {"q": "gemini", "position": 501},
    {"q": "gemini", "position": True},
    {"q": "gemini", "position": 2.5},
    {"q": "gemini", "position": "abc"},
    {"q": "x" * 101, "position": 1},
    {"q": "   ", "position": 1},
    {"q": 123, "position": 1},
    {"position": 1},
    ["gemini", 1],
    "not json",
])
def test_malformed_context_is_ignored_but_click_is_recorded(click_env, body):
    factory, client, offer_ids, _ = click_env
    content = body if isinstance(body, str) else json.dumps(body)
    response = client.post(f"/api/v1/offers/{offer_ids[0]}/click", content=content)
    assert response.status_code == 200
    assert response.json()["recorded"] is True
    extra = _logs(factory)[0].extra_data
    assert "q" not in extra and "position" not in extra
    assert set(extra) == {"shop_id", "price"}


def test_click_without_body_keeps_existing_payload(click_env):
    factory, client, offer_ids, _ = click_env
    assert client.post(f"/api/v1/offers/{offer_ids[0]}/click").json()["recorded"] is True
    assert set(_logs(factory)[0].extra_data) == {"shop_id", "price"}


def test_debounce_still_applies_to_clicks_with_context(click_env):
    factory, client, offer_ids, _ = click_env
    body = json.dumps({"q": "gemini", "position": 1})
    first = client.post(f"/api/v1/offers/{offer_ids[0]}/click", content=body).json()
    second = client.post(f"/api/v1/offers/{offer_ids[0]}/click", content=json.dumps({"q": "other", "position": 2})).json()
    assert first["recorded"] is True and second["recorded"] is False
    assert second["click_count"] == first["click_count"] == 1
    assert len(_logs(factory)) == 1
    with factory() as db:
        assert db.scalar(select(OfferClick.id).where(OfferClick.offer_id == offer_ids[0])) is not None


NOW = datetime(2026, 12, 10, 12, tzinfo=timezone.utc)


def _row(position, *, q="gemini", ip="ip-1", fp="fp-a", product_id=1, at=NOW, **extra):
    return (at, {"q": q, "position": position, "product_id": product_id, "fingerprint": fp, "ip_hash": ip, **extra}, "")


def test_position_weight_is_sqrt_capped_at_three():
    assert [click_weight(p) for p in (1, 4, 9, 400)] == [1.0, 2.0, 3.0, 3.0]
    totals = aggregate_click_rows([_row(1, ip="a"), _row(4, ip="b"), _row(25, ip="c")])
    assert totals == {"gemini": {(1, "fp-a"): 6.0}}


def test_popularity_bucket_is_log2_of_weighted_clicks():
    assert [popularity_bucket(w) for w in (0, 0.5, 1, 2.9, 3, 7, 15)] == [0, 0, 1, 1, 2, 3, 4]


def test_one_click_per_ip_group_and_day():
    totals = aggregate_click_rows([
        _row(9, ip="a"),
        _row(9, ip="a", at=NOW + timedelta(hours=1)),         # same IP, group and day: ignored
        _row(9, ip="a", fp="fp-b"),                            # another group counts
        _row(9, ip="a", at=NOW + timedelta(days=1)),           # next day counts
        _row(9, ip="b"),                                       # another IP counts
        _row(9, ip="a", q="gemini pro"),                       # another query counts separately
    ])
    assert totals["gemini"] == {(1, "fp-a"): 9.0, (1, "fp-b"): 3.0}
    assert totals["gemini pro"] == {(1, "fp-a"): 3.0}


def test_first_click_of_the_day_wins_for_deduplication():
    totals = aggregate_click_rows([_row(1, ip="a"), _row(9, ip="a", at=NOW + timedelta(minutes=5))])
    assert totals["gemini"][(1, "fp-a")] == 1.0


def test_malformed_logged_rows_are_ignored():
    rows = [
        _row(0), _row(501), _row(True), _row("3"), _row(2, q="x" * 101), _row(2, q=""),
        _row(2, product_id="1"), _row(2, fp=""),
        (NOW, {"q": "gemini"}, ""), (NOW, None, ""), (NOW, "text", ""),
    ]
    assert aggregate_click_rows(rows) == {}


def test_raw_ip_is_used_when_hash_is_missing():
    rows = [
        (NOW, {"q": "gemini", "position": 1, "product_id": 1, "fingerprint": "fp-a"}, "1.1.1.1"),
        (NOW, {"q": "gemini", "position": 1, "product_id": 1, "fingerprint": "fp-a"}, "1.1.1.1"),
        (NOW, {"q": "gemini", "position": 1, "product_id": 1, "fingerprint": "fp-a"}, "2.2.2.2"),
    ]
    assert aggregate_click_rows(rows)["gemini"][(1, "fp-a")] == 2.0
