from __future__ import annotations

import json
from decimal import Decimal
from pathlib import Path

import pytest
from sqlalchemy import event

from common import (
    Base,
    CatalogSnapshot,
    Offer,
    RawProduct,
    Shop,
    ensure_products,
    session_for,
    utcnow,
)
from export_snapshot import export_public_snapshot
from app.services.snapshot_catalog import SnapshotUnavailable, read_public_snapshot


@pytest.fixture
def db(tmp_path: Path):
    db_path = tmp_path / "test.db"
    session = session_for(f"sqlite:///{db_path}")
    Base.metadata.create_all(session.get_bind())
    try:
        yield session
    finally:
        session.close()


def test_snapshot_reader_accepts_frozen_utf8_bytes_and_rejects_mismatches(tmp_path, monkeypatch):
    path = tmp_path / "7.json"
    payload = {"snapshot_id": "7", "products": [{"slug": "月付🚀", "price": 99.01}]}
    path.write_bytes(json.dumps(payload, ensure_ascii=False).encode())
    with monkeypatch.context() as patch:
        patch.setattr(Path, "read_text", lambda *args, **kwargs: pytest.fail("whole-file Unicode copy"))
        assert read_public_snapshot(path) == payload
    path.write_bytes(b'{"snapshot_id":"8","products":[]}')
    with pytest.raises(SnapshotUnavailable):
        read_public_snapshot(path)
    path.write_bytes(b'{"snapshot_id":"7","products":[')
    with pytest.raises(ValueError):
        read_public_snapshot(path)


def test_snapshot_export_omits_raw_merchant_payloads(db, tmp_path):
    product = ensure_products(db)["chatgpt-plus"]
    shop = Shop(token="small", name="Shop", source_url="https://example.com")
    snapshot = CatalogSnapshot(source="test", published_at=utcnow())
    db.add_all([shop, snapshot])
    db.flush()
    raw = RawProduct(shop_id=shop.id, source_product_key="1", original_name="报价 🚀",
                     raw_json={"description": "商家描述" * 8000})
    db.add(raw)
    db.flush()
    db.add(Offer(raw_product_id=raw.id, product_id=product.id, shop_id=shop.id,
                 snapshot_id=snapshot.id, price=Decimal("5.01"), observed_at=utcnow()))
    db.commit()
    identity = snapshot.id
    db.expunge_all()
    statements = []
    def capture(conn, cursor, statement, params, context, many):
        if "raw_products" in statement.lower():
            statements.append(statement.lower())
    event.listen(db.get_bind(), "before_cursor_execute", capture)
    try:
        export_public_snapshot(db, snapshot_id=identity, output_dir=tmp_path)
    finally:
        event.remove(db.get_bind(), "before_cursor_execute", capture)
    assert statements and all("raw_json" not in q and "description_text" not in q for q in statements)
    output = read_public_snapshot(tmp_path / "v1" / "snapshots" / f"{identity}.json")
    assert output["offer_count"] == 1


def test_export_sorts_sub_yuan_quotes_and_preserves_yunmao_identity(db, tmp_path):
    product = ensure_products(db)["chatgpt-plus"]
    shop = Shop(token="catfk:SAME", name="Yunmao", source_url="https://catfk.com/shop/SAME", platform="ldxp")
    snapshot = CatalogSnapshot(source="test", published_at=utcnow())
    db.add_all([shop, snapshot])
    db.flush()
    for index, price in enumerate(["2.00", "0.50", "0.22", "0.00"]):
        raw = RawProduct(shop_id=shop.id, source_product_key=str(index), original_name=f"ChatGPT account {index}")
        db.add(raw)
        db.flush()
        db.add(Offer(
            raw_product_id=raw.id, product_id=product.id, shop_id=shop.id,
            price=Decimal(price), currency="CNY", stock_status="in_stock",
            delivery_type="finished_account", is_comparable=True,
            snapshot_id=snapshot.id, observed_at=utcnow(),
        ))
    db.commit()
    export_public_snapshot(db, snapshot_id=snapshot.id, output_dir=tmp_path)
    data = json.loads((tmp_path / "v1" / "snapshots" / f"{snapshot.id}.json").read_text(encoding="utf-8"))
    exported = next(row for row in data["products"] if row["slug"] == product.slug)
    for key in ("offers", "top_5_offers"):
        assert [offer["price"] for offer in exported[key]] == [0.22, 0.50, 2.00]
        assert {offer["source_platform"] for offer in exported[key]} == {"yunmao"}


@pytest.mark.parametrize("source_platform", ["ldxp", "dujiao_next"])
def test_export_public_snapshot(db, tmp_path: Path, source_platform):
    products = ensure_products(db)
    plus_product = products["chatgpt-plus"]
    plus_product.search_keywords = ["OpenAI", "subscription"]

    shop = Shop(
        token="test-shop-1",
        name="测试小铺",
        source_url="https://example.com/shop",
        platform=source_platform,
        is_visible=True,
        status="success",
    )
    db.add(shop)
    db.commit()

    raw_prod = RawProduct(
        shop_id=shop.id,
        source_product_key="item-1",
        original_name="ChatGPT Plus 独享成品号",
        source_url="https://example.com/item/1",
    )
    db.add(raw_prod)
    db.commit()

    snapshot = CatalogSnapshot(source="test", offer_count=1, published_at=utcnow())
    db.add(snapshot)
    db.commit()

    offer = Offer(
        raw_product_id=raw_prod.id,
        product_id=plus_product.id,
        shop_id=shop.id,
        price=Decimal("120.00"),
        currency="CNY",
        stock_status="in_stock",
        stock_count=5,
        click_count=17,
        delivery_type="finished_account",
        is_comparable=True,
        service_period="one_month",
        warranty="first_login",
        snapshot_id=snapshot.id,
        active=True,
        approved=True,
    )
    db.add(offer)
    db.commit()

    output_dir = tmp_path / "data"
    result = export_public_snapshot(db, snapshot_id=snapshot.id, output_dir=output_dir)

    assert result["schema_version"] == "price-radar.v1"
    assert result["snapshot_id"] == str(snapshot.id)
    assert result["stale"] is False

    latest_file = output_dir / "latest.json"
    assert latest_file.is_file()
    latest_data = json.loads(latest_file.read_text(encoding="utf-8"))
    assert latest_data["snapshot_id"] == str(snapshot.id)

    snapshot_file = output_dir / "v1" / "snapshots" / f"{snapshot.id}.json"
    assert snapshot_file.is_file()
    snapshot_data = json.loads(snapshot_file.read_text(encoding="utf-8"))
    assert snapshot_data["product_count"] > 0

    plus_snap = next(p for p in snapshot_data["products"] if p["slug"] == "chatgpt-plus")
    assert plus_snap["min_price"] == 120.0
    assert plus_snap["offer_count"] == 1
    assert plus_snap["in_stock_count"] == 1
    assert len(plus_snap["top_5_offers"]) == 1
    assert plus_snap["top_5_offers"][0]["shop_token"] == "test-shop-1"
    assert plus_snap["top_5_offers"][0]["price"] == 120.0
    assert snapshot_data["search_schema_version"] == 1
    assert snapshot_data["stale_offer_hours"] == 72
    assert plus_snap["offers"][0]["account_access"] == "exclusive"
    assert "plus" in plus_snap["search_aliases"]
    assert "OpenAI" not in plus_snap["search_aliases"]
    assert plus_snap["search_keywords"] == ["OpenAI", "subscription"]
    assert plus_snap["offers"][0]["observed_at"]
    assert plus_snap["offers"][0]["click_count"] == 17

    catalog_file = output_dir / "v1" / "catalogs" / f"{snapshot.id}.json"
    catalog = json.loads(catalog_file.read_text(encoding="utf-8"))
    assert latest_data["catalog_url"].endswith(f"/catalogs/{snapshot.id}.json")
    assert catalog["snapshot_id"] == snapshot.id
    assert catalog["snapshot_at"] == snapshot_data["published_at"]
    assert catalog["total"] == snapshot_data["product_count"]
    assert catalog["offer_count"] == snapshot_data["offer_count"]
    plus_card = next(p for p in catalog["items"] if p["slug"] == "chatgpt-plus")
    assert plus_card["lowest_price"] == plus_snap["lowest_price"]
    assert plus_card["related_lowest_price"] == plus_snap["related_lowest_price"]
    assert not any("offers" in p or "top_5_offers" in p for p in catalog["items"])
    assert catalog_file.stat().st_size < 256 * 1024

    # Re-exporting a published version must derive a missing summary from the
    # original immutable file, even if the database has changed in the meantime.
    catalog_file.unlink()
    offer.price = Decimal("999.00")
    db.commit()
    queries = []
    def record_sql(conn, cursor, statement, params, context, many):
        queries.append(statement.lower())
    engine = db.get_bind()
    event.listen(engine, "before_cursor_execute", record_sql)
    try:
        retry = export_public_snapshot(db, snapshot_id=snapshot.id, output_dir=output_dir)
    finally:
        event.remove(engine, "before_cursor_execute", record_sql)
    assert retry["product_count"] == len(snapshot_data["products"])
    assert not any("raw_products" in query or "from offers" in query for query in queries)
    assert json.loads(catalog_file.read_text(encoding="utf-8")) == catalog


def test_export_contains_every_public_quote_and_filters_hidden_stale_rows(db, tmp_path, monkeypatch):
    from datetime import timedelta
    products = ensure_products(db)
    shop = Shop(token="all-quotes", name="报价店", source_url="https://example.com")
    snapshot = CatalogSnapshot(source="test", published_at=utcnow())
    db.add_all([shop, snapshot])
    db.flush()
    for index in range(12):
        raw = RawProduct(shop_id=shop.id, source_product_key=str(index), original_name=f"Plus 月付 {'独享' if index == 6 else '成品号'}")
        db.add(raw)
        db.flush()
        db.add(Offer(
            raw_product_id=raw.id, product_id=products["chatgpt-plus"].id, shop_id=shop.id,
            snapshot_id=snapshot.id, price=Decimal(100 + index), stock_status="in_stock",
            delivery_type="finished_account", service_period="one_month", is_comparable=True,
            active=index != 7, approved=index != 8, hidden_reason="hidden" if index == 9 else "",
            observed_at=utcnow() - timedelta(hours=80 if index == 10 else 0),
        ))
    products["claude-pro"].is_visible = False
    db.commit()
    export_public_snapshot(db, output_dir=tmp_path)
    data = json.loads((tmp_path / "v1" / "snapshots" / f"{snapshot.id}.json").read_text(encoding="utf-8"))
    plus = next(p for p in data["products"] if p["slug"] == "chatgpt-plus")
    assert len(plus["offers"]) == plus["offer_count"] == 8
    assert len(plus["top_5_offers"]) == 5
    assert any(o["price"] == 106 and o["account_access"] == "exclusive" for o in plus["offers"])
    assert all(o["account_access"] == "unknown" for o in plus["offers"] if o["price"] != 106)
    assert not any(p["slug"] == "claude-pro" for p in data["products"])
    assert data["offer_count"] == sum(len(p["offers"]) for p in data["products"])
    # Exercise the actual published file through the bot, with the database closed.
    db.close()
    monkeypatch.setenv("PUBLIC_DATA_DIR", str(tmp_path))
    from extensions.bots.chat_commands import handle_chat_command
    reply = handle_chat_command("plus 独享 月付 110元以内", sender_id="snapshot-e2e")
    assert "¥106.00" in reply and "¥100.00" not in reply


def test_historical_export_never_rewrites_latest_pointer(db, tmp_path: Path):
    older = CatalogSnapshot(source="older", offer_count=0, published_at=utcnow())
    newer = CatalogSnapshot(source="newer", offer_count=0, published_at=utcnow())
    db.add_all([older, newer])
    db.commit()

    output_dir = tmp_path / "data"
    export_public_snapshot(db, snapshot_id=newer.id, output_dir=output_dir)
    before = (output_dir / "latest.json").read_text(encoding="utf-8")

    export_public_snapshot(
        db,
        snapshot_id=older.id,
        output_dir=output_dir,
        allow_historical=True,
    )

    assert (output_dir / "latest.json").read_text(encoding="utf-8") == before
    assert (output_dir / "v1" / "snapshots" / f"{older.id}.json").is_file()


def test_summary_failure_cannot_advance_latest_pointer(db, tmp_path, monkeypatch):
    import export_snapshot

    older = CatalogSnapshot(source="old", published_at=utcnow())
    db.add(older)
    db.commit()
    export_public_snapshot(db, output_dir=tmp_path)
    before = (tmp_path / "latest.json").read_bytes()
    newer = CatalogSnapshot(source="new", published_at=utcnow())
    db.add(newer)
    db.commit()

    def fail_summary(*args):
        raise OSError("disk write failed")

    monkeypatch.setattr(export_snapshot, "write_catalog_summary", fail_summary)
    with pytest.raises(OSError, match="disk write failed"):
        export_public_snapshot(db, output_dir=tmp_path)
    assert (tmp_path / "latest.json").read_bytes() == before


def test_zero_price_offers_are_excluded_from_exported_snapshot(db, tmp_path: Path):
    now = utcnow()
    snap = CatalogSnapshot(source="zero-filter", published_at=now)
    product = ensure_products(db)["chatgpt-plus"]
    shop = Shop(token="snap-shop", name="Snap Shop", source_url="https://snap.example")
    db.add_all([snap, shop])
    db.flush()

    for key, price in (("zero", Decimal("0.00")), ("positive", Decimal("88.00"))):
        raw = RawProduct(
            shop_id=shop.id,
            source_product_key=key,
            original_name=f"ChatGPT Plus {key}",
            first_seen_at=now,
            last_seen_at=now,
        )
        db.add(raw)
        db.flush()
        db.add(Offer(
            raw_product_id=raw.id,
            product_id=product.id,
            shop_id=shop.id,
            snapshot_id=snap.id,
            price=price,
            currency="CNY",
            stock_status="in_stock",
            stock_count=5,
            delivery_type="finished_account",
            is_comparable=True,
            active=True,
            approved=True,
            observed_at=now,
        ))
    db.commit()

    export_public_snapshot(db, snapshot_id=snap.id, output_dir=tmp_path)
    exported = json.loads((tmp_path / "v1" / "snapshots" / f"{snap.id}.json").read_text(encoding="utf-8"))
    plus = next(item for item in exported["products"] if item["slug"] == "chatgpt-plus")
    assert [offer["price"] for offer in plus["offers"]] == [88.0]
    assert plus["offer_count"] == 1


def test_stale_in_stock_offers_export_as_unconfirmed_and_skip_counts(db, tmp_path: Path, monkeypatch):
    from datetime import timedelta

    monkeypatch.setenv("STOCK_CONFIRM_HOURS", "3")
    now = utcnow()
    snap = CatalogSnapshot(source="stock-confirm", published_at=now)
    product = ensure_products(db)["chatgpt-plus"]
    shop = Shop(token="confirm-shop", name="Confirm Shop", source_url="https://confirm.example")
    db.add_all([snap, shop])
    db.flush()

    rows = [
        ("stale", Decimal("10.00"), "in_stock", now - timedelta(hours=5)),
        ("fresh", Decimal("20.00"), "in_stock", now - timedelta(minutes=10)),
        ("sold", Decimal("5.00"), "out_of_stock", now - timedelta(minutes=10)),
    ]
    for key, price, status, observed in rows:
        raw = RawProduct(
            shop_id=shop.id,
            source_product_key=key,
            original_name=f"ChatGPT Plus {key}",
            first_seen_at=observed,
            last_seen_at=observed,
        )
        db.add(raw)
        db.flush()
        db.add(Offer(
            raw_product_id=raw.id,
            product_id=product.id,
            shop_id=shop.id,
            snapshot_id=snap.id,
            price=price,
            currency="CNY",
            stock_status=status,
            stock_count=0 if status == "out_of_stock" else 5,
            delivery_type="finished_account",
            is_comparable=True,
            active=True,
            approved=True,
            observed_at=observed,
        ))
    db.commit()

    export_public_snapshot(db, snapshot_id=snap.id, output_dir=tmp_path)
    exported = json.loads((tmp_path / "v1" / "snapshots" / f"{snap.id}.json").read_text(encoding="utf-8"))
    assert exported["stock_confirm_hours"] == 3.0
    plus = next(item for item in exported["products"] if item["slug"] == "chatgpt-plus")
    assert plus["in_stock_count"] == 1
    assert plus["min_price"] == 20.0
    assert [(o["price"], o["stock_status"], o["stock_state"], o["stock_confirmed"]) for o in plus["offers"]] == [
        (20.0, "in_stock", "in_stock", True),
        (10.0, "in_stock", "unconfirmed", False),
        (5.0, "out_of_stock", "out_of_stock", False),
    ]
