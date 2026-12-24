from __future__ import annotations

import sqlite3
from datetime import datetime, timezone
from decimal import Decimal

from common import Base, CatalogSnapshot, Offer, Product, RawProduct, Shop
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from connectors import ldxp
from publish_catalog import PreparedSource, SourceSpec, _prune_stale_offers, _publish_prepared_sources


def _make_ldxp_sqlite(path, candidates_rows, matches_rows):
    conn = sqlite3.connect(path)
    conn.executescript(
        """
        CREATE TABLE candidates (
            token TEXT PRIMARY KEY,
            status TEXT,
            source_score INTEGER,
            last_success_at TEXT,
            consecutive_failures INTEGER,
            scanned_at TEXT
        );
        CREATE TABLE matches (
            token TEXT,
            shop_name TEXT,
            shop_url TEXT,
            api_host TEXT,
            product_key TEXT,
            product_name TEXT,
            matched_keywords TEXT,
            listed_price REAL,
            real_price REAL,
            stock_count INTEGER,
            product_status TEXT,
            category_name TEXT,
            product_url TEXT,
            auto_delivery TEXT,
            goods_type TEXT,
            raw_json TEXT,
            collected_at TEXT
        );
        """
    )
    conn.executemany("INSERT INTO candidates VALUES (?, ?, ?, ?, ?, ?)", candidates_rows)
    conn.executemany(
        "INSERT INTO matches VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        matches_rows,
    )
    conn.commit()
    conn.close()


def _seed_db(session: Session):
    snap = CatalogSnapshot(
        source="initial",
        offer_count=4,
        published_at=datetime.now(timezone.utc),
    )
    session.add(snap)
    product = Product(
        slug="muse-account",
        platform="MUSE",
        display_name="MUSE 账号",
        product_type="account",
        is_visible=True,
    )
    session.add(product)
    shop_partial = Shop(token="EOD0C39V", name="奶娃", platform="ldxp", source_url="https://wzyp.cn/shop/EOD0C39V", status="active", is_visible=True)
    shop_ok = Shop(token="OKSHOP", name="正常店", platform="ldxp", source_url="https://wzyp.cn/shop/OKSHOP", status="active", is_visible=True)
    session.add_all([shop_partial, shop_ok])
    session.flush()

    now = datetime.now(timezone.utc)
    offers = []
    for shop, key, title, price in [
        (shop_partial, "m1", "Muse AI 绝版310亿成品号", Decimal("11.20")),
        (shop_partial, "m2", "MUSE 10亿 成品号", Decimal("0.24")),
        (shop_ok, "ok1", "Muse 成品号 1", Decimal("5.00")),
        (shop_ok, "ok2", "Muse 成品号 2", Decimal("6.00")),
    ]:
        raw = RawProduct(
            shop_id=shop.id,
            source_product_key=key,
            original_name=title,
            original_category="Muse",
            source_url=f"https://wzyp.cn/item/{key}",
            raw_json={},
            first_seen_at=now,
            last_seen_at=now,
        )
        session.add(raw)
        session.flush()
        offer = Offer(
            snapshot_id=snap.id,
            shop_id=shop.id,
            product_id=product.id,
            raw_product_id=raw.id,
            price=price,
            currency="CNY",
            stock_count=10,
            stock_status="in_stock",
            auto_delivery=True,
            active=True,
            approved=True,
            source_url=f"https://wzyp.cn/item/{key}",
            observed_at=now,
        )
        session.add(offer)
        offers.append(offer)
    session.commit()
    return snap, shop_partial, shop_ok, offers


def test_authoritative_ldxp_prune_never_wipes_partial_success_shop_offers(tmp_path):
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)

    with Session(engine) as session:
        snap, shop_partial, shop_ok, offers = _seed_db(session)
        partial_m1, partial_m2, ok_1, ok_2 = offers

        # Suppose only ok_1 and partial_m1 appeared in valid_offer_ids (e.g., partial_success
        # returned only 1 of 2 items for EOD0C39V, while OKSHOP completed authoritatively with 1 item).
        pruned = _prune_stale_offers(
            session,
            snapshot_id=snap.id,
            valid_offer_ids={partial_m1.id, ok_1.id},
            scanned_shop_tokens={"OKSHOP"},
            authoritative_shop_tokens_only=True,
            authoritative_platform="ldxp",
        )
        session.commit()

        assert pruned == 1
        session.expire_all()
        # OKSHOP's delisted item ok_2 IS pruned.
        assert session.get(Offer, ok_2.id).snapshot_id is None
        assert session.get(Offer, ok_2.id).stock_status == "unavailable"
        # EOD0C39V (partial_success, excluded from authoritative scanned_shop_tokens) keeps m2 intact!
        assert session.get(Offer, partial_m2.id).snapshot_id == snap.id
        assert session.get(Offer, partial_m2.id).stock_status == "in_stock"


def test_authoritative_ldxp_prune_with_empty_scanned_tokens_prunes_nothing():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)

    with Session(engine) as session:
        snap, _shop_partial, _shop_ok, offers = _seed_db(session)
        pruned = _prune_stale_offers(
            session,
            snapshot_id=snap.id,
            valid_offer_ids={offers[0].id},
            scanned_shop_tokens=set(),
            authoritative_shop_tokens_only=True,
            authoritative_platform="ldxp",
        )
        assert pruned == 0
        active_count = len(session.scalars(select(Offer.id).where(Offer.snapshot_id == snap.id)).all())
        assert active_count == 4


def test_ldxp_has_candidate_states_and_excludes_partial_success(tmp_path):
    db_path = tmp_path / "ldxp.db"
    now = "2026-12-24T15:00:00+00:00"
    _make_ldxp_sqlite(
        db_path,
        candidates_rows=[
            ("EOD0C39V", "partial_success", 100, now, 1, now),
            ("OKSHOP", "success", 100, now, 0, now),
            ("CLOSEDSHOP", "closed", 50, now, 0, now),
        ],
        matches_rows=[],
    )
    assert ldxp.has_candidate_states(db_path) is True
    scanned, closed = ldxp.load_scanned_shop_states(db_path)
    assert scanned == {"OKSHOP", "CLOSEDSHOP"}
    assert closed == {"CLOSEDSHOP"}
    assert "EOD0C39V" not in scanned


def test_publish_prepared_sources_preserves_partial_success_ldxp_shop(tmp_path):
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)

    with Session(engine) as session:
        snap, shop_partial, shop_ok, offers = _seed_db(session)
        partial_m1, partial_m2, ok_1, ok_2 = offers

        db_path = tmp_path / "ldxp_crawler.db"
        now = "2026-12-24T15:13:26+00:00"
        _make_ldxp_sqlite(
            db_path,
            candidates_rows=[
                ("EOD0C39V", "partial_success", 100, now, 1, now),
                ("OKSHOP", "success", 100, now, 0, now),
            ],
            matches_rows=[
                # EOD0C39V has only 1 partial match (m1) while m2 is missing from partial scan
                ("EOD0C39V", "奶娃", "https://wzyp.cn/shop/EOD0C39V", "wzyp.cn", "m1",
                 "Muse AI 绝版310亿成品号", '["muse"]', 11.20, 11.20, 94, "有货", "Muse",
                 "https://wzyp.cn/item/m1", "是", "card", "{}", now),
                # OKSHOP completed cleanly with only ok1 (ok2 was genuinely delisted)
                ("OKSHOP", "正常店", "https://wzyp.cn/shop/OKSHOP", "wzyp.cn", "ok1",
                 "Muse 成品号 1", '["muse"]', 5.00, 5.00, 10, "有货", "Muse",
                 "https://wzyp.cn/item/ok1", "是", "card", "{}", now),
            ],
        )

        # Simulate a remote collector bundle with authoritative scanned_tokens (excluding EOD0C39V)
        jsonl_path = tmp_path / "ldxp.jsonl"
        import json
        rows = list(ldxp.load_records(db_path))
        jsonl_path.write_text(
            "\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n",
            encoding="utf-8",
        )
        spec = SourceSpec(connector="ldxp", source="ldxp")
        prepared = PreparedSource(
            spec,
            jsonl_path,
            scanned_shop_tokens={"OKSHOP"},
            scanned_shop_tokens_authoritative=True,
            closed_shop_tokens=set(),
        )
        result = _publish_prepared_sources(
            session,
            [prepared],
            [],
            expected_snapshot_id=snap.id,
            expected_intakes=set(),
            source_label="ldxp",
            carry_forward_current=True,
            dry_run=False,
            started_at=datetime.now(timezone.utc),
        )
        session.expire_all()

        # ok_2 from authoritative OKSHOP IS pruned
        assert session.get(Offer, ok_2.id).snapshot_id is None
        assert session.get(Offer, ok_2.id).stock_status == "unavailable"
        # partial_m2 from partial_success EOD0C39V is CARRIED FORWARD and NOT wiped!
        assert session.get(Offer, partial_m2.id).snapshot_id == result.snapshot_id
        assert session.get(Offer, partial_m2.id).stock_status == "in_stock"
