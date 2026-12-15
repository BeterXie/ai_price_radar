from datetime import datetime, timezone
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.core.config import get_settings
from app.database import Base, get_db
from app.main import app
from app.models import CatalogSnapshot, Offer, OfferHistory, Product, RawProduct, Shop
from app.services.catalog import get_current_snapshot


@pytest.fixture
def catalog_client(monkeypatch):
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    monkeypatch.setattr(get_settings(), "admin_api_key", "admin-test")
    with Session(engine) as db:
        snapshot = CatalogSnapshot(source="test", published_at=datetime.now(timezone.utc))
        product = Product(slug="review-product", platform="OpenAI", display_name="Review product")
        shop = Shop(token="review-shop", name="Review shop", source_url="https://example.com")
        db.add_all([snapshot, product, shop])
        db.flush()
        raw = RawProduct(shop_id=shop.id, source_product_key="first", original_name="Keep offer", raw_json={"description": "Public description"})
        db.add(raw)
        db.flush()
        offer = Offer(
            raw_product_id=raw.id, shop_id=shop.id, product_id=product.id, snapshot_id=snapshot.id,
            price=Decimal("10"), stock_status="in_stock", delivery_type="finished_account",
            is_comparable=True, item_fingerprint="same", source_url=shop.source_url,
        )
        db.add(offer)
        db.flush()
        db.add(OfferHistory(offer_id=offer.id, price=offer.price, stock_status="in_stock"))
        db.commit()
        ids = snapshot.id, product.id, shop.id, offer.id

    def override_db():
        with Session(engine) as db:
            yield db

    app.dependency_overrides[get_db] = override_db
    try:
        yield TestClient(app), engine, ids
    finally:
        app.dependency_overrides.pop(get_db, None)
        engine.dispose()


def test_unpublished_snapshot_never_exposes_offers(catalog_client):
    client, engine, (snapshot_id, _, _, offer_id) = catalog_client
    with Session(engine) as db:
        db.get(CatalogSnapshot, snapshot_id).published_at = None
        db.commit()
    assert client.get("/api/v1/products").json()["items"] == []
    assert client.get("/api/v1/catalog/groups").json()["items"] == []
    assert client.get("/api/v1/shops").json() == []
    assert client.get("/api/v1/shops/cards").json()["total"] == 0
    assert client.get("/api/v1/meta").json()["source_platforms"] == []
    assert client.get(f"/api/v1/offers/{offer_id}/description").status_code == 404
    assert client.get("/api/v1/products/review-product/history").json()["trend"] == []


@pytest.mark.parametrize("endpoint", [
    "catalog/groups", "products", "products/review-product", "products/review-product/groups",
    "products/review-product/offers", "meta", "snapshot", "shops/cards", "shops/review-shop",
    "offers/activity", "products/review-product/history",
])
def test_source_switch_after_publication_uses_new_offers(catalog_client, endpoint):
    client, engine, (old_id, _, shop_id, offer_id) = catalog_client
    with Session(engine) as db:
        shop = db.get(Shop, shop_id)
        shop.platform = "16688"
        shop.source_url = "https://www.16688.store/shop/S123"
        db.commit()
        assert get_current_snapshot(db).id == old_id

    filters = {"comparable": "true", "in_stock": "true"}
    path = "/api/v1/catalog/groups"
    assert client.get(path, params=filters).json()["total"] == 1
    if endpoint.endswith("/history"):
        assert sum(day["observation_count"] for day in client.get("/api/v1/" + endpoint).json()["trend"]) == 1
    # A separate importer reassigns existing offers, leaving the old snapshot
    # published but empty while the process pointer is still warm.
    with Session(engine) as db:
        new = CatalogSnapshot(source="kmdian", published_at=datetime.now(timezone.utc))
        db.add(new)
        db.flush()
        new_id = new.id
        db.get(Offer, offer_id).snapshot_id = new_id
        db.add(OfferHistory(offer_id=offer_id, price=Decimal("11"), stock_status="in_stock"))
        db.commit()
        assert get_current_snapshot(db).id == old_id

    params = {**filters, "source_platform": "16688"}
    if endpoint == "offers/activity":
        params = {"offer_id": offer_id}
    elif endpoint.endswith("/history"):
        params = {}
    response = client.get("/api/v1/" + endpoint, params=params)
    assert response.status_code == 200
    data = response.json()
    if endpoint == "meta":
        assert [source["id"] for source in data["source_platforms"]] == ["16688"]
    elif endpoint == "snapshot":
        assert data["id"] == new_id
    elif endpoint == "shops/cards":
        assert [shop["token"] for shop in data["items"]] == ["review-shop"]
    elif endpoint == "shops/review-shop":
        assert data["offer_count"] == 1
    elif endpoint == "offers/activity":
        assert [row["offer_id"] for row in data["items"]] == [offer_id]
    elif endpoint.endswith("/history"):
        assert sum(day["observation_count"] for day in data["trend"]) == 2
    elif endpoint.endswith("/offers"):
        assert [row["id"] for row in data["items"]] == [offer_id]
    else:
        assert data["snapshot_id"] == new_id
        assert len(data.get("items", data.get("offer_groups"))) == 1
    if endpoint == "catalog/groups":
        assert data["items"][0]["representative"]["source_platform"] == "16688"
        assert client.get(path, params={**params, "snapshot": old_id}).json()["items"] == []
        assert client.get(path, params={**params, "source_platform": "ldxp"}).json()["items"] == []
        assert client.get(path, params={**params, "max_price": 1}).json()["items"] == []


@pytest.mark.parametrize("resource", ["description", "shops"])
def test_quote_details_follow_publication_before_pointer_cache_expires(catalog_client, resource):
    client, engine, (snapshot_id, _, _, offer_id) = catalog_client
    with Session(engine) as db:
        assert get_current_snapshot(db).id == snapshot_id
        newer = CatalogSnapshot(source="refresh", published_at=datetime.now(timezone.utc))
        db.add(newer)
        db.flush()
        db.get(Offer, offer_id).snapshot_id = newer.id
        db.commit()
        # The importer publishes in a separate process: API workers retain the
        # previous pointer for its TTL even though offers have already moved.
        assert get_current_snapshot(db).id == snapshot_id

    if resource == "description":
        response = client.get(f"/api/v1/offers/{offer_id}/description")
        assert response.status_code == 200
        assert response.json()["original_description"] == "Public description"
    else:
        path = "/api/v1/products/review-product/groups/same"
        old = client.get(path, params={"snapshot": snapshot_id})
        assert old.status_code == 200 and old.json()["items"] == []
        response = client.get(path)
        assert response.status_code == 200
        assert [offer["id"] for offer in response.json()["items"]] == [offer_id]
        # A latest lookup must retain filters and explicit snapshot boundaries.
        assert client.get(path, params={"exclude": "Keep"}).json()["items"] == []
        assert client.get(path, params={"snapshot": 999999}).status_code == 404


@pytest.mark.parametrize("hidden_scope", ["product", "offer", "platform"])
def test_hidden_content_is_not_exposed_by_description_or_history(catalog_client, hidden_scope, monkeypatch):
    client, engine, (_, product_id, shop_id, offer_id) = catalog_client
    with Session(engine) as db:
        if hidden_scope == "product":
            db.get(Product, product_id).is_visible = False
        elif hidden_scope == "offer":
            db.get(Offer, offer_id).hidden_reason = "Admin restriction"
        else:
            monkeypatch.setattr("app.services.source_platform.DISABLED_SOURCE_PLATFORMS", {"dujiao_next"})
            db.get(Shop, shop_id).platform = "dujiao_next"
        db.commit()
    assert client.get(f"/api/v1/offers/{offer_id}/description").status_code == 404
    history = client.get("/api/v1/products/review-product/history")
    assert history.status_code == 404 if hidden_scope == "product" else history.json()["trend"] == []


def test_shop_prices_only_compare_the_same_product(catalog_client):
    client, engine, (snapshot_id, _, shop_id, _) = catalog_client
    with Session(engine) as db:
        for index in range(2):
            product = Product(slug=f"expensive-{index}", platform="OpenAI", display_name=f"Expensive {index}")
            db.add(product)
            db.flush()
            raw = RawProduct(shop_id=shop_id, source_product_key=str(index), original_name=product.display_name)
            db.add(raw)
            db.flush()
            db.add(Offer(
                raw_product_id=raw.id, shop_id=shop_id, product_id=product.id, snapshot_id=snapshot_id,
                price=Decimal("100"), stock_status="in_stock", delivery_type="finished_account", is_comparable=True,
            ))
        db.commit()
    offers = client.get("/api/v1/shops/review-shop").json()["offers"]
    assert len(offers) == 3
    assert all(offer["is_trusted_price"] for offer in offers)


def test_expanded_groups_keep_exclusions_and_empty_fingerprint_identity(catalog_client):
    client, engine, (snapshot_id, product_id, shop_id, offer_id) = catalog_client
    with Session(engine) as db:
        raw = RawProduct(shop_id=shop_id, source_product_key="excluded", original_name="Excluded offer")
        db.add(raw)
        db.flush()
        db.add(Offer(raw_product_id=raw.id, shop_id=shop_id, product_id=product_id, snapshot_id=snapshot_id, item_fingerprint="same"))
        db.commit()
    response = client.get("/api/v1/products/review-product/groups/same", params={"exclude": "Excluded"})
    assert [offer["id"] for offer in response.json()["items"]] == [offer_id]
    with Session(engine) as db:
        db.get(Offer, offer_id).item_fingerprint = ""
        db.commit()
    fallback = client.get(f"/api/v1/products/review-product/groups/offer-{offer_id}")
    assert [offer["id"] for offer in fallback.json()["items"]] == [offer_id]


def test_nonfinite_watch_target_is_rejected(catalog_client):
    client, _, _ = catalog_client
    assert client.get("/api/v1/watch.atom", params={"targets": "review-product:NaN"}).status_code == 422


def test_offer_patch_rejects_null_flags_but_allows_clearing_reason(catalog_client):
    client, engine, (_, _, _, offer_id) = catalog_client
    for flag in ("active", "approved"):
        response = client.patch(f"/api/v1/admin/offers/{offer_id}", headers={"X-Admin-Key": "admin-test"}, json={flag: None})
        assert response.status_code == 422
    response = client.patch(f"/api/v1/admin/offers/{offer_id}", headers={"X-Admin-Key": "admin-test"}, json={"hidden_reason": None})
    assert response.status_code == 200
    with Session(engine) as db:
        assert db.get(Offer, offer_id).hidden_reason == ""


def test_blank_hidden_reason_remains_public(catalog_client):
    client, engine, (_, _, _, offer_id) = catalog_client
    with Session(engine) as db:
        db.get(Offer, offer_id).hidden_reason = "   "
        db.commit()
    assert client.get("/api/v1/products").json()["offer_count"] == 1


def test_reports_store_verified_product_context_and_reject_hidden_offers(catalog_client):
    client, engine, (_, _, _, offer_id) = catalog_client
    message = "这是一条包含可核验上下文的价格纠错信息"

    by_product = client.post(
        "/api/v1/reports",
        json={"product_slug": "review-product", "kind": "correction", "message": message},
    )
    assert by_product.status_code == 201
    assert by_product.json()["product_slug"] == "review-product"

    by_offer = client.post(
        "/api/v1/reports",
        json={"offer_id": offer_id, "kind": "correction", "message": message},
    )
    assert by_offer.status_code == 201
    assert by_offer.json()["product_slug"] == "review-product"

    with Session(engine) as db:
        db.get(Offer, offer_id).hidden_reason = "private"
        db.commit()

    hidden_offer = client.post(
        "/api/v1/reports",
        json={"offer_id": offer_id, "kind": "correction", "message": message},
    )
    assert hidden_offer.status_code == 404
