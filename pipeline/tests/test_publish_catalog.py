from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import pytest
from sqlalchemy import event, text

from common import CatalogSnapshot, Offer, RawProduct, Shop, begin_snapshot, ensure_products, session_for, upsert_offer, utcnow
from connectors import CONNECTORS
from connectors.base import SourceFetchError, SourceUnavailableError
from publish_catalog import (
    SnapshotExportError,
    SourceImportError,
    SourceSpec,
    UNREVIEWED_DUJIAO_ENV,
    approved_dujiao_sources,
    approved_intake_sources,
    import_source_into_snapshot,
    merge_sources,
    onboard_validated_ldxp_intakes,
    publish_sources,
    validate_dujiao_source_access,
)


def test_export_failure_is_reported_after_database_publish(monkeypatch: pytest.MonkeyPatch):
    install_loader(monkeypatch)
    import export_snapshot

    def fail_export(*_args, **_kwargs):
        raise OSError("export volume unavailable")

    monkeypatch.setattr(export_snapshot, "export_public_snapshot", fail_export)
    db = session_for("sqlite://")
    try:
        with pytest.raises(SnapshotExportError, match="public feed export failed") as exc_info:
            publish_sources(db, [SourceSpec("merchant-json", "a")])
        snapshot = db.get(CatalogSnapshot, exc_info.value.snapshot_id)
        assert snapshot is not None
        assert snapshot.published_at is not None
    finally:
        db.close()


def record(source: str) -> dict:
    return {
        "token": f"shop-{source}",
        "shop_name": f"Shop {source}",
        "shop_url": f"https://{source}.example",
        "source_platform": "merchant_json",
        "product_key": f"product-{source}",
        "product_name": f"ChatGPT Plus {source} 直充一个月",
        "product_url": f"https://{source}.example/product",
        "listed_price": "88.00",
        "currency": "CNY",
        "stock_count": 1,
        "product_status": "in_stock",
    }


def install_loader(monkeypatch: pytest.MonkeyPatch, *, failing_source: str | None = None) -> None:
    def loader(source: str | Path):
        value = str(source)
        if value == failing_source:
            raise ValueError("upstream unavailable")
        yield record(value)

    def loader_16688(source: str | Path):
        value = str(source)
        if value == failing_source:
            raise ValueError("upstream unavailable")
        for i in range(1, 5):
            r = record(f"{value}-{i}")
            r["source_platform"] = "16688"
            yield r

    monkeypatch.setitem(CONNECTORS, "merchant-json", loader)
    monkeypatch.setitem(CONNECTORS, "16688", loader_16688)


def create_review_db(path: Path) -> None:
    with sqlite3.connect(path) as conn:
        conn.execute(
            """
            CREATE TABLE dujiao_candidates (
                origin TEXT PRIMARY KEY,
                api_verified INTEGER NOT NULL,
                status TEXT NOT NULL,
                review_status TEXT NOT NULL
            )
            """
        )
        conn.executemany(
            "INSERT INTO dujiao_candidates(origin, api_verified, status, review_status) VALUES (?, ?, ?, ?)",
            [
                ("https://approved.example", 1, "pending_review", "approved"),
                ("https://future.example", 1, "verified", "approved"),
                ("https://stale.example", 0, "validation_failed", "approved"),
                ("https://rejected.example", 1, "pending_review", "rejected"),
            ],
        )


def create_source_intakes(db) -> None:
    db.execute(text(
        "CREATE TABLE source_intakes ("
        "id INTEGER PRIMARY KEY, source_type TEXT NOT NULL, detected_platform TEXT NOT NULL, "
        "source_url TEXT NOT NULL, status TEXT NOT NULL, product_count INTEGER NOT NULL DEFAULT 0, "
        "approved_at TEXT, finished_at TEXT, updated_at TEXT)"
    ))
    db.commit()


def test_multiple_sources_share_one_published_snapshot(monkeypatch: pytest.MonkeyPatch):
    from app.services import classification_arbiter
    install_loader(monkeypatch)
    loads = []
    def load_decisions(session):
        loads.append(session)
        return {}
    monkeypatch.setattr(classification_arbiter, "load_decision_index", load_decisions)
    db = session_for("sqlite://")
    try:
        result = publish_sources(
            db,
            [SourceSpec("merchant-json", "a"), SourceSpec("merchant-json", "b")],
        )

        offers = db.query(Offer).order_by(Offer.id).all()
        snapshots = db.query(CatalogSnapshot).filter(CatalogSnapshot.published_at.isnot(None)).all()
        assert result.offer_count == 2
        assert loads == [db]
        assert [offer.snapshot_id for offer in offers] == [result.snapshot_id, result.snapshot_id]
        assert [snapshot.id for snapshot in snapshots] == [result.snapshot_id]
    finally:
        db.close()


def test_replay_batches_existing_rows_and_keeps_per_shop_history_and_manual_decisions():
    from common import OfferHistory

    rows = [dict(record(str(i % 2)), product_key=str(i // 2)) for i in range(66)]
    rows.insert(1, dict(rows[0], listed_price="70"))
    rows.append(dict(rows[0], listed_price="80"))
    with session_for("sqlite://") as db:
        products = ensure_products(db)
        first = begin_snapshot(db, "first")
        created = import_source_into_snapshot(db, connector="merchant-json", source="test",
            records=iter(rows), products=products, snapshot_id=first.id)
        assert created.created == 66 and created.changed == 68 and len(created.offer_ids) == 66
        assert created.new_shop_tokens == {"shop-0", "shop-1"}
        one = db.query(Offer).join(RawProduct).join(Shop, Shop.id == RawProduct.shop_id).filter(
            Shop.token == "shop-0", RawProduct.source_product_key == "0").one()
        assert one.price == 80
        assert [x.price for x in db.query(OfferHistory).filter_by(offer_id=one.id).order_by(OfferHistory.id)] == [88, 70, 80]
        one.tags = ["manual_override", "reviewed"]
        one.approved = False
        db.commit()
        next_snapshot = begin_snapshot(db, "second")
        reads = []
        def capture(_conn, _cursor, sql, *_):
            if sql.lstrip().startswith("SELECT"):
                reads.append(sql)
        event.listen(db.get_bind(), "before_cursor_execute", capture)
        try:
            replay = import_source_into_snapshot(db, connector="merchant-json", source="test",
                records=iter(rows), products=products, snapshot_id=next_snapshot.id)
        finally:
            event.remove(db.get_bind(), "before_cursor_execute", capture)
        assert len(reads) <= 10
        assert all("raw_products.raw_json" not in sql for sql in reads)
        assert not replay.created and not replay.new_shop_tokens
        assert replay.changed == 3 and replay.offer_ids == created.offer_ids
        db.refresh(one)
        assert one.price == 80 and one.tags == ["manual_override", "reviewed"] and not one.approved
        assert one.snapshot_id == next_snapshot.id


def test_offer_replay_releases_heavy_rows_before_prefetching_another_batch():
    from publish_catalog import _offer_batches

    with session_for("sqlite://") as db:
        rows = (dict(record(str(i)), raw_json={"payload": "x" * 1_200_000 + "📦"}) for i in range(6))
        batches = _offer_batches(db, rows)
        _, first = next(batches)
        first.shops["holding"] = object()
        assert next(batches)[1] is first
        assert next(batches)[1] is not first and not first.shops
        assert len(list(batches)) == 3


def test_source_failure_keeps_previous_current_snapshot_and_removes_draft(monkeypatch: pytest.MonkeyPatch):
    install_loader(monkeypatch)
    db = session_for("sqlite://")
    try:
        previous = publish_sources(db, [SourceSpec("merchant-json", "a")])
        install_loader(monkeypatch, failing_source="b")

        with pytest.raises(SourceImportError, match="upstream unavailable"):
            publish_sources(
                db,
                [SourceSpec("merchant-json", "a"), SourceSpec("merchant-json", "b")],
            )

        snapshots = db.query(CatalogSnapshot).all()
        offer = db.query(Offer).one()
        assert [(snapshot.id, snapshot.published_at is not None) for snapshot in snapshots] == [(previous.snapshot_id, True)]
        assert offer.snapshot_id == previous.snapshot_id
    finally:
        db.close()


def test_single_source_import_targets_draft_without_publishing(monkeypatch: pytest.MonkeyPatch):
    install_loader(monkeypatch)
    db = session_for("sqlite://")
    try:
        products = ensure_products(db)
        snapshot = begin_snapshot(db, "draft")
        result = import_source_into_snapshot(
            db,
            connector="merchant-json",
            source="a",
            snapshot_id=snapshot.id,
            products=products,
        )

        assert result.total == 1
        assert db.query(Offer).one().snapshot_id == snapshot.id
        assert snapshot.published_at is None
        assert db.query(CatalogSnapshot).filter(CatalogSnapshot.published_at.isnot(None)).count() == 0
    finally:
        db.rollback()
        db.close()


@pytest.mark.parametrize("carry_forward", [False, True])
def test_unavailable_source_rolls_back_partial_writes_and_continues_healthy_sources(monkeypatch, carry_forward):
    install_loader(monkeypatch)
    db = session_for("sqlite://")
    try:
        previous = publish_sources(db, [SourceSpec("merchant-json", "b")])
        original_offer = db.query(Offer).one()
        original_price = original_offer.price
        original_observed_at = original_offer.observed_at
        history_count = db.execute(text("SELECT count(*) FROM offer_history")).scalar_one()
        create_source_intakes(db)
        db.execute(text(
            "INSERT INTO source_intakes(id, source_type, detected_platform, source_url, status, product_count) "
            "VALUES (7, 'merchant_json', 'merchant_json', 'https://b.example', 'published', 1)"
        ))
        db.commit()

        import app.services.notification_hub as hub
        dispatched = []
        monkeypatch.setattr(hub, "create_price_change_event", lambda **_kwargs: object())
        monkeypatch.setattr(hub, "dispatch_price_changes", lambda events, **_kwargs: dispatched.extend(events))

        def loader(source):
            item = record("b" if source == "https://b.example" else str(source))
            if source == "https://b.example":
                item["source_platform"] = "acg_faka"
                item["listed_price"] = "90.00"
                yield item
                yield record("discarded")
                raise SourceUnavailableError("shop is banned")
            yield item

        monkeypatch.setitem(CONNECTORS, "merchant-json", loader)
        monkeypatch.setitem(CONNECTORS, "acg-faka", loader)
        db.query(Shop).filter(Shop.token == "shop-b").update({"platform": "acg_faka"})
        db.commit()
        result = publish_sources(db, [
            SourceSpec("acg-faka", "https://b.example", (7,)),
            SourceSpec("merchant-json", "a"),
        ], carry_forward_current=carry_forward)

        db.expire_all()
        kept = db.get(Offer, original_offer.id)
        assert kept.price == original_price
        assert kept.observed_at == original_observed_at
        assert kept.snapshot_id == previous.snapshot_id
        assert db.query(Shop).filter(Shop.token == "shop-discarded").count() == 0
        assert db.query(RawProduct).count() == 2
        assert db.execute(text("SELECT count(*) FROM offer_history")).scalar_one() == history_count + 1
        assert db.query(Offer).filter(Offer.snapshot_id == result.snapshot_id).count() == 1
        assert result.imports[0].to_dict()["status"] == "skipped_unavailable"
        assert result.imports[0].to_dict()["reason"] == "shop is banned"
        assert result.imports[1].public_offer_count == 1
        intake = db.execute(text("SELECT status, product_count, finished_at FROM source_intakes WHERE id=7")).one()
        assert tuple(intake) == ("published", 1, None)
        assert dispatched == []
    finally:
        db.close()


@pytest.mark.parametrize("error_type", [SourceUnavailableError, SourceFetchError])
def test_all_unavailable_sources_keep_previous_snapshot(monkeypatch, error_type):
    install_loader(monkeypatch)
    db = session_for("sqlite://")
    try:
        previous = publish_sources(db, [SourceSpec("merchant-json", "a")])

        def unavailable(_source):
            yield record("discarded")
            raise error_type("shop cannot be fetched")

        monkeypatch.setitem(CONNECTORS, "16688", unavailable)
        with pytest.raises(SourceImportError, match="all catalog sources are unavailable"):
            publish_sources(db, [SourceSpec("16688", "https://www.16688.store/shop/S1")])
        assert db.query(CatalogSnapshot).count() == 1
        assert db.query(Offer).one().snapshot_id == previous.snapshot_id
        assert db.query(Shop).count() == 1
    finally:
        db.close()


@pytest.mark.parametrize("carry_forward", [False, True])
@pytest.mark.parametrize(("connector", "platform", "source"), [
    ("16688", "16688", "https://WWW.16688.COM.CN:443/shop/S1/"),
    ("16688", "16688", "https://www.16688.store/goods/G1"),
    ("acg-faka", "acg_faka", "https://b.example/"),
    ("acg-faka", "acg_faka", "https://B.EXAMPLE:443/"),
    ("schema-org", "schema_org", "https://B.EXAMPLE:443/sitemap.xml"),
    ("dujiao-next", "dujiao_next", "https://B.EXAMPLE:443/"),
])
def test_fetch_failure_retains_only_its_shop_without_refreshing_observations(
    monkeypatch, carry_forward, connector, platform, source,
):
    from datetime import timedelta

    old_time = utcnow() - timedelta(days=10)

    def shop_records():
        first = record("b")
        first.update(source_platform=platform, observed_at=old_time)
        if connector == "16688":
            first.update(shop_url="https://www.16688.store/shop/S1", product_url="https://www.16688.store/goods/G1")
        yield first
        second = dict(first, product_key="second", product_url="https://b.example/second")
        yield second

    def initial_loader(_source):
        yield from shop_records()
        yield dict(record("unrelated"), source_platform=platform)

    monkeypatch.setitem(CONNECTORS, connector, initial_loader)
    db = session_for("sqlite://")
    try:
        publish_sources(db, [SourceSpec(connector, "baseline")])
        original_offers = db.query(Offer).join(Shop).filter(Shop.token == "shop-b").all()
        originals = {o.id: (o.price, o.observed_at) for o in original_offers}

        def loader(value):
            if value == source:
                yield dict(next(shop_records()), listed_price="90.00")
                yield record("discarded")
                raise SourceFetchError("HTTP 403")
            yield dict(record("a"), source_platform=platform)

        monkeypatch.setitem(CONNECTORS, connector, loader)
        for _ in range(2):
            result = publish_sources(db, [SourceSpec(connector, source), SourceSpec(connector, "a")],
                                     carry_forward_current=carry_forward)
            db.expire_all()
            assert result.offer_count == (4 if carry_forward else 3)
            assert result.imports[0].status == "fetch_failed"
            assert result.imports[0].retained == (0 if carry_forward else 2)
            for offer_id, (price, observed_at) in originals.items():
                kept = db.get(Offer, offer_id)
                assert (kept.price, kept.observed_at, kept.snapshot_id) == (price, observed_at, result.snapshot_id)
            assert db.query(Shop).filter(Shop.token == "shop-discarded").count() == 0
    finally:
        db.close()


def test_unexpected_failure_after_skipped_source_still_rolls_back_everything(monkeypatch):
    install_loader(monkeypatch)
    db = session_for("sqlite://")
    try:
        previous = publish_sources(db, [SourceSpec("merchant-json", "a")])

        def loader(source):
            if source == "closed":
                raise SourceUnavailableError("shop is banned")
            if source == "bad":
                raise ValueError("invalid API payload")
            yield record(str(source))

        monkeypatch.setitem(CONNECTORS, "merchant-json", loader)
        with pytest.raises(SourceImportError, match="invalid API payload"):
            publish_sources(db, [SourceSpec("merchant-json", name) for name in ("closed", "new", "bad")])
        assert db.query(CatalogSnapshot).count() == 1
        assert db.query(Offer).one().snapshot_id == previous.snapshot_id
        assert db.query(Shop).count() == 1
    finally:
        db.close()


@pytest.mark.parametrize("connector", ["16688", "acg-faka", "schema-org", "dujiao-next"])
def test_certificate_verification_failure_keeps_previous_catalog(monkeypatch, connector):
    import ssl
    from connectors import acg_faka, dujiao_next, platform_16688, schema_org
    from price_radar_http import PinnedHTTPSClient

    install_loader(monkeypatch)
    db = session_for("sqlite://")
    try:
        previous = publish_sources(db, [SourceSpec("merchant-json", "a")])

        class UntrustedClient:
            normalize_url = staticmethod(PinnedHTTPSClient.normalize_url)

            def __init__(self, **_kwargs):
                pass

            def get(self, *_args, **_kwargs):
                raise ssl.SSLCertVerificationError("certificate verify failed")

            post_json = get

        module, source = {
            "16688": (platform_16688, "https://www.16688.store/shop/S1"),
            "acg-faka": (acg_faka, "https://b.example/"),
            "schema-org": (schema_org, "https://b.example/"),
            "dujiao-next": (dujiao_next, "https://b.example/"),
        }[connector]
        monkeypatch.setattr(module, "PinnedHTTPSClient", UntrustedClient)
        monkeypatch.setitem(CONNECTORS, connector, module.load_records)
        with pytest.raises(SourceImportError, match="certificate verify failed"):
            publish_sources(db, [SourceSpec("merchant-json", "new"), SourceSpec(connector, source)])
        assert db.query(CatalogSnapshot).count() == 1
        assert db.query(Offer).one().snapshot_id == previous.snapshot_id
        assert db.query(Shop).count() == 1
    finally:
        db.close()


def test_validated_ldxp_intake_is_onboarded_only_after_public_snapshot():
    calls = []

    class FakeBridge:
        enabled = True

        def __init__(self, api_url, worker_key):
            assert (api_url, worker_key) == ("http://api", "worker")

        def onboard(self, **payload):
            calls.append(payload)
            return {"status": "onboarded"}

    db = session_for("sqlite://")
    try:
        db.execute(text(
            "CREATE TABLE source_intakes ("
            "id INTEGER PRIMARY KEY, source_type TEXT NOT NULL, status TEXT NOT NULL, "
            "attempt_count INTEGER NOT NULL)"
        ))
        db.execute(text(
            "INSERT INTO source_intakes(id, source_type, status, attempt_count) "
            "VALUES (7, 'ldxp', 'validated', 3)"
        ))
        snapshot = begin_snapshot(db, "ldxp")
        upsert_offer(
            db,
            {
                **record("ldxp-intake"),
                "token": "INTAKE-7",
                "source_platform": "ldxp",
                "collected_at": utcnow().isoformat(),
            },
            ensure_products(db),
            snapshot.id,
        )
        snapshot.published_at = utcnow()
        db.commit()

        errors = onboard_validated_ldxp_intakes(
            db,
            snapshot_id=snapshot.id,
            intake_tokens={7: {"INTAKE-7"}},
            intake_attempts={7: 3},
            api_url="http://api",
            worker_key="worker",
            bridge_factory=FakeBridge,
        )

        assert errors == []
        assert calls == [{"intake_id": 7, "attempt_count": 3, "product_count": 1}]

        db.execute(text("UPDATE source_intakes SET status='onboarded' WHERE id=7"))
        db.commit()
        assert onboard_validated_ldxp_intakes(
            db,
            snapshot_id=snapshot.id,
            intake_tokens={7: {"INTAKE-7"}},
            intake_attempts={7: 3},
            api_url="http://api",
            worker_key="worker",
            bridge_factory=FakeBridge,
        ) == []
        assert len(calls) == 1
    finally:
        db.close()


def test_approved_dujiao_sources_require_current_api_verification(tmp_path: Path):
    review_db = tmp_path / "discovery.db"
    create_review_db(review_db)

    assert approved_dujiao_sources(review_db) == [
        "https://approved.example",
        "https://future.example",
    ]
    validate_dujiao_source_access(
        "https://approved.example/",
        review_db=review_db,
        allow_unreviewed=False,
    )
    with pytest.raises(ValueError, match="not approved"):
        validate_dujiao_source_access(
            "https://stale.example",
            review_db=review_db,
            allow_unreviewed=False,
        )


def test_approved_dujiao_sources_can_enter_atomic_publish(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
):
    review_db = tmp_path / "discovery.db"
    create_review_db(review_db)

    def loader(source: str | Path):
        value = str(source).removeprefix("https://").split(".", 1)[0]
        item = record(value)
        item["source_platform"] = "dujiao_next"
        yield item

    monkeypatch.setitem(CONNECTORS, "dujiao-next", loader)
    db = session_for("sqlite://")
    try:
        result = publish_sources(
            db,
            [SourceSpec("dujiao-next", source) for source in approved_dujiao_sources(review_db)],
        )

        assert result.offer_count == 2
        assert db.query(Offer).filter(Offer.snapshot_id == result.snapshot_id).count() == 2
    finally:
        db.close()


@pytest.mark.parametrize("intake_status", ["disabled", "rejected", "pending_review"])
def test_current_intake_decision_overrides_legacy_dujiao_approval(monkeypatch, tmp_path, intake_status):
    review_db = tmp_path / "discovery.db"
    create_review_db(review_db)

    def loader(source):
        name = str(source).removeprefix("https://").split(".", 1)[0]
        item = record(name)
        item.update(source_platform="dujiao_next", shop_url=str(source))
        yield item

    monkeypatch.setitem(CONNECTORS, "dujiao-next", loader)
    db = session_for("sqlite://")
    try:
        create_source_intakes(db)
        db.execute(text(
            "INSERT INTO source_intakes(id, source_type, detected_platform, source_url, status) "
            "VALUES (1, 'dujiao_next', 'dujiao_next', 'https://approved.example/', 'approved')"
        ))
        db.commit()
        legacy = [SourceSpec("dujiao-next", source) for source in approved_dujiao_sources(review_db)]
        first = publish_sources(db, merge_sources([*legacy, *approved_intake_sources(db)]))
        assert first.offer_count == 2

        db.execute(text("UPDATE source_intakes SET status=:status WHERE id=1"), {"status": intake_status})
        db.commit()
        for _ in range(2):
            current = publish_sources(db, merge_sources([*legacy, *approved_intake_sources(db)]))
            assert current.offer_count == 1
            assert [row.source for row in current.imports if row.status == "imported"] == ["https://future.example"]
            assert [row.source for row in current.imports if row.status == "skipped_inactive"] == ["https://approved.example"]
            assert db.execute(text("SELECT status FROM source_intakes WHERE id=1")).scalar_one() == intake_status
    finally:
        db.close()


@pytest.mark.parametrize("intake_status", ["disabled", "rejected", "pending_review"])
def test_incremental_other_source_does_not_inherit_inactive_dujiao(monkeypatch, intake_status):
    install_loader(monkeypatch)

    def loader(source):
        name = str(source).removeprefix("https://").split(".", 1)[0]
        item = record(name)
        item.update(source_platform="dujiao_next", shop_url=str(source))
        yield item

    monkeypatch.setitem(CONNECTORS, "dujiao-next", loader)
    db = session_for("sqlite://")
    try:
        create_source_intakes(db)
        db.execute(text(
            "INSERT INTO source_intakes(id, source_type, detected_platform, source_url, status) "
            "VALUES (1, 'dujiao_next', 'dujiao_next', 'https://approved.example/', 'approved')"
        ))
        db.commit()
        first = publish_sources(db, [
            SourceSpec("dujiao-next", "https://approved.example"),
            SourceSpec("dujiao-next", "https://enabled.example"),
        ])
        assert first.offer_count == 2
        inactive_offer = db.query(Offer).join(Shop).filter(Shop.source_url == "https://approved.example").one()
        original_observed_at = inactive_offer.observed_at

        db.execute(text("UPDATE source_intakes SET status=:status WHERE id=1"), {"status": intake_status})
        db.commit()
        for _ in range(2):
            current = publish_sources(db, [SourceSpec("merchant-json", "other")], carry_forward_current=True)
            assert current.offer_count == 2
            current_urls = {
                url for url, in db.query(Shop.source_url).join(Offer).filter(Offer.snapshot_id == current.snapshot_id)
            }
            assert current_urls == {"https://enabled.example", "https://other.example"}
        db.refresh(inactive_offer)
        assert inactive_offer.snapshot_id == first.snapshot_id
        assert inactive_offer.observed_at == original_observed_at
    finally:
        db.close()


@pytest.mark.parametrize("carry_forward", [False, True])
@pytest.mark.parametrize("intake_status", ["disabled", "rejected", "pending_review"])
def test_last_inactive_dujiao_source_publishes_empty_catalog_and_feed(monkeypatch, tmp_path, carry_forward, intake_status):
    import export_snapshot

    output_dir = tmp_path / "feed"
    monkeypatch.setattr(export_snapshot, "DEFAULT_OUTPUT_DIR", output_dir)

    def loader(source):
        item = record("last")
        item.update(source_platform="dujiao_next", shop_url=str(source))
        yield item

    monkeypatch.setitem(CONNECTORS, "dujiao-next", loader)
    db = session_for("sqlite://")
    try:
        create_source_intakes(db)
        db.execute(text(
            "INSERT INTO source_intakes(id, source_type, detected_platform, source_url, status) "
            "VALUES (1, 'dujiao_next', 'dujiao_next', 'https://last.example/', 'approved')"
        ))
        db.commit()
        sources = [SourceSpec("dujiao-next", "https://last.example")]
        assert publish_sources(db, sources).offer_count == 1

        db.execute(text("UPDATE source_intakes SET status=:status WHERE id=1"), {"status": intake_status})
        db.commit()
        current = publish_sources(db, sources, carry_forward_current=carry_forward)
        assert current.offer_count == 0
        assert db.query(Offer).filter(Offer.snapshot_id == current.snapshot_id).count() == 0
        assert [item.status for item in current.imports] == ["skipped_inactive"]
        feed = json.loads((output_dir / "latest.json").read_text(encoding="utf-8"))
        assert feed["snapshot_id"] == str(current.snapshot_id)
        snapshot_feed = json.loads((output_dir / "v1" / "snapshots" / f"{current.snapshot_id}.json").read_text(encoding="utf-8"))
        assert sum(product["offer_count"] for product in snapshot_feed["products"]) == 0
    finally:
        db.close()


def test_unreviewed_dujiao_bypass_requires_flag_and_environment_gate():
    source = "https://development.example"
    with pytest.raises(ValueError, match="not approved"):
        validate_dujiao_source_access(
            source,
            review_db=None,
            allow_unreviewed=False,
            environ={UNREVIEWED_DUJIAO_ENV: "1"},
        )
    with pytest.raises(ValueError, match=UNREVIEWED_DUJIAO_ENV):
        validate_dujiao_source_access(
            source,
            review_db=None,
            allow_unreviewed=True,
            environ={},
        )
    validate_dujiao_source_access(
        source,
        review_db=None,
        allow_unreviewed=True,
        environ={UNREVIEWED_DUJIAO_ENV: "1"},
    )


def test_compatibility_publish_carries_forward_other_sources(monkeypatch: pytest.MonkeyPatch):
    install_loader(monkeypatch)
    db = session_for("sqlite://")
    try:
        first = publish_sources(
            db,
            [SourceSpec("merchant-json", "a")],
            carry_forward_current=True,
        )
        second = publish_sources(
            db,
            [SourceSpec("merchant-json", "b")],
            carry_forward_current=True,
        )

        assert first.snapshot_id != second.snapshot_id
        assert db.query(Offer).filter(Offer.snapshot_id == second.snapshot_id).count() == 2
    finally:
        db.close()


def test_dry_run_does_not_publish_or_change_current_snapshot(monkeypatch: pytest.MonkeyPatch):
    install_loader(monkeypatch)
    db = session_for("sqlite://")
    try:
        previous = publish_sources(db, [SourceSpec("merchant-json", "a")])
        publish_sources(
            db,
            [SourceSpec("merchant-json", "b")],
            carry_forward_current=True,
            dry_run=True,
        )

        assert db.query(CatalogSnapshot).count() == 1
        assert db.query(Offer).one().snapshot_id == previous.snapshot_id
    finally:
        db.close()


def test_approved_woocommerce_intake_publishes_atomically_and_becomes_published(monkeypatch: pytest.MonkeyPatch):
    def loader(source: str | Path):
        item = record("approved-woo")
        item["source_platform"] = "woocommerce"
        item["shop_url"] = str(source)
        yield item

    monkeypatch.setitem(CONNECTORS, "woocommerce-store", loader)
    db = session_for("sqlite://")
    try:
        create_source_intakes(db)
        db.execute(text(
            "INSERT INTO source_intakes(id, source_type, detected_platform, source_url, status) "
            "VALUES (1, 'woocommerce', 'woocommerce', 'https://approved.example', 'approved')"
        ))
        db.commit()

        sources = approved_intake_sources(db)
        assert sources == [SourceSpec("woocommerce-store", "https://approved.example", (1,))]
        result = publish_sources(db, sources)

        row = db.execute(text("SELECT status, product_count FROM source_intakes WHERE id=1")).one()
        assert row == ("published", 1)
        assert db.query(Offer).filter(Offer.snapshot_id == result.snapshot_id).count() == 1
    finally:
        db.close()


def test_approved_dujiao_intake_is_published_and_retained_in_consecutive_refreshes(monkeypatch):
    def loader(source):
        item = record("dujiao")
        item.update(source_platform="dujiao_next", shop_url=str(source))
        yield item

    monkeypatch.setitem(CONNECTORS, "dujiao-next", loader)
    db = session_for("sqlite://")
    try:
        create_source_intakes(db)
        db.execute(text(
            "INSERT INTO source_intakes(id, source_type, detected_platform, source_url, status) "
            "VALUES (1, 'dujiao_next', 'dujiao_next', 'https://dujiao.example', 'approved')"
        ))
        db.commit()
        for _ in range(2):
            sources = approved_intake_sources(db)
            assert sources == [SourceSpec("dujiao-next", "https://dujiao.example", (1,))]
            result = publish_sources(db, sources)
            assert db.query(Offer).filter(Offer.snapshot_id == result.snapshot_id).count() == 1
            assert db.execute(text("SELECT status FROM source_intakes WHERE id=1")).scalar_one() == "published"
        db.execute(text("UPDATE source_intakes SET status='disabled' WHERE id=1"))
        db.commit()
        assert approved_intake_sources(db) == []
    finally:
        db.close()


def test_all_structured_intake_platforms_use_the_atomic_publish_path():
    db = session_for("sqlite://")
    try:
        create_source_intakes(db)
        db.execute(text(
            "INSERT INTO source_intakes(id, source_type, detected_platform, source_url, status) VALUES "
            "(1, 'woocommerce', 'woocommerce', 'https://woo.example', 'approved'), "
            "(2, 'schema_org', 'schema_org', 'https://structured.example', 'published'), "
            "(3, 'schema_org', 'other', 'https://mismatch.example', 'approved'), "
            "(4, 'woocommerce', 'woocommerce', 'https://disabled.example', 'disabled'), "
            "(5, '16688', '16688', 'https://www.16688.store/shop/S343514', 'approved')"
        ))
        db.commit()

        assert approved_intake_sources(db) == [
            SourceSpec("woocommerce-store", "https://woo.example", (1,)),
            SourceSpec("schema-org", "https://structured.example", (2,)),
            SourceSpec("16688", "https://www.16688.store/shop/S343514", (5,)),
        ]
    finally:
        db.close()


@pytest.mark.parametrize("shop_status", ["published", "disabled"])
def test_removed_16688_goods_reuses_only_an_independently_approved_shop(monkeypatch, shop_status):
    shop_url = "https://www.16688.store/shop/S358780"
    goods_url = "https://www.16688.store/goods/G22076118"
    calls = []

    def loader(source):
        calls.append(str(source))
        if str(source) == goods_url:
            raise ValueError("16688 API error: 商品不存在")
        item = record("canonical-shop")
        item.update(token="16688-S358780", source_platform="16688", shop_url=shop_url, product_url=goods_url)
        yield item

    monkeypatch.setitem(CONNECTORS, "16688", loader)
    db = session_for("sqlite://")
    try:
        create_source_intakes(db)
        original = publish_sources(db, [SourceSpec("16688", shop_url)])
        db.execute(text(
            "INSERT INTO source_intakes(id, source_type, detected_platform, source_url, status) VALUES "
            "(1, '16688', '16688', :shop_url, :shop_status), "
            "(2, '16688', '16688', :goods_url, 'published')"
        ), {"shop_url": shop_url, "goods_url": goods_url, "shop_status": shop_status})
        db.commit()
        calls.clear()
        sources = merge_sources(approved_intake_sources(db))
        if shop_status == "published":
            assert sources == [SourceSpec("16688", shop_url, (1, 2))]
            result = publish_sources(db, sources)
            assert calls == [shop_url]
            assert result.offer_count == 1
            assert db.execute(text("SELECT status,product_count FROM source_intakes ORDER BY id")).all() == [("published", 1), ("published", 1)]
        else:
            assert sources == [SourceSpec("16688", goods_url, (2,))]
            with pytest.raises(SourceImportError, match="商品不存在"):
                publish_sources(db, sources)
            assert db.query(Offer).filter(Offer.snapshot_id == original.snapshot_id).count() == 1
    finally:
        db.close()


@pytest.mark.parametrize("second_shop_visible", [True, False])
def test_ambiguous_16688_goods_does_not_ignore_unapproved_or_hidden_history(second_shop_visible):
    goods_url = "https://www.16688.store/goods/G22076118"
    approved_shop_url = "https://www.16688.store/shop/S358780"
    db = session_for("sqlite://")
    try:
        create_source_intakes(db)
        for index, url in enumerate([approved_shop_url, "https://www.16688.store/shop/OTHER"]):
            shop = Shop(token=f"16688-history-{index}", source_url=url, platform="16688", is_visible=True if index == 0 else second_shop_visible)
            db.add(shop)
            db.flush()
            db.add(RawProduct(shop_id=shop.id, source_product_key="G22076118", original_name="historical item", source_url=goods_url))
        db.execute(text(
            "INSERT INTO source_intakes(id, source_type, detected_platform, source_url, status) VALUES "
            "(1, '16688', '16688', :shop_url, 'published'), "
            "(2, '16688', '16688', :goods_url, 'published')"
        ), {"shop_url": approved_shop_url, "goods_url": goods_url})
        db.commit()
        assert approved_intake_sources(db) == [SourceSpec("16688", approved_shop_url, (1,)), SourceSpec("16688", goods_url, (2,))]
    finally:
        db.close()


def test_direct_sitemap_intake_keeps_exact_path_through_atomic_publish(
    monkeypatch: pytest.MonkeyPatch,
):
    sitemap_url = "https://structured.example/product-sitemap.xml"
    called_with: list[str] = []

    def loader(source: str | Path):
        called_with.append(str(source))
        item = record("direct-sitemap")
        item["source_platform"] = "schema_org"
        item["shop_url"] = "https://structured.example"
        yield item

    monkeypatch.setitem(CONNECTORS, "schema-org", loader)
    db = session_for("sqlite://")
    try:
        create_source_intakes(db)
        db.execute(text(
            "INSERT INTO source_intakes(id, source_type, detected_platform, source_url, status) "
            "VALUES (1, 'schema_org', 'schema_org', :source_url, 'approved')"
        ), {"source_url": sitemap_url})
        db.commit()

        sources = approved_intake_sources(db)
        assert sources == [SourceSpec("schema-org", sitemap_url, (1,))]
        result = publish_sources(db, sources)

        assert called_with == [sitemap_url]
        row = db.execute(text("SELECT status FROM source_intakes WHERE id=1")).one()
        assert row == ("published",)
        assert db.query(Offer).filter(Offer.snapshot_id == result.snapshot_id).count() == 1
    finally:
        db.close()


def test_published_intake_remains_in_later_snapshots_until_disabled(monkeypatch: pytest.MonkeyPatch):
    def loader(source: str | Path):
        label = "replacement" if "replacement" in str(source) else "persistent-woo"
        item = record(label)
        item["source_platform"] = "woocommerce"
        item["shop_url"] = str(source)
        yield item

    monkeypatch.setitem(CONNECTORS, "woocommerce-store", loader)
    db = session_for("sqlite://")
    try:
        create_source_intakes(db)
        db.execute(text(
            "INSERT INTO source_intakes(id, source_type, detected_platform, source_url, status) "
            "VALUES (1, 'woocommerce', 'woocommerce', 'https://persistent.example', 'approved')"
        ))
        db.commit()

        first = publish_sources(db, approved_intake_sources(db))
        assert db.execute(text("SELECT status FROM source_intakes WHERE id=1")).scalar_one() == "published"

        second_sources = approved_intake_sources(db)
        assert second_sources == [SourceSpec("woocommerce-store", "https://persistent.example", (1,))]
        second = publish_sources(db, second_sources)
        assert second.snapshot_id != first.snapshot_id
        assert db.query(Offer).filter(Offer.snapshot_id == second.snapshot_id).count() == 1

        db.execute(text("UPDATE source_intakes SET status='disabled' WHERE id=1"))
        db.commit()
        assert approved_intake_sources(db) == []
        third = publish_sources(db, [SourceSpec("woocommerce-store", "https://replacement.example")])
        current_tokens = {
            token for (token,) in db.execute(text(
                "SELECT shops.token FROM offers JOIN shops ON shops.id=offers.shop_id "
                "WHERE offers.snapshot_id=:snapshot_id"
            ), {"snapshot_id": third.snapshot_id})
        }
        assert current_tokens == {"shop-replacement"}
        assert db.query(Offer).filter(Offer.snapshot_id == third.snapshot_id).count() == 1
    finally:
        db.close()


def test_intake_requires_a_public_offer_before_becoming_published(monkeypatch: pytest.MonkeyPatch):
    def loader(_source: str | Path):
        item = record("unclassified")
        item["product_name"] = "Generic hosting support service"
        item["category_name"] = "Other"
        yield item

    monkeypatch.setitem(CONNECTORS, "merchant-json", loader)
    db = session_for("sqlite://")
    try:
        create_source_intakes(db)
        db.execute(text(
            "INSERT INTO source_intakes(id, source_type, detected_platform, source_url, status) "
            "VALUES (1, 'merchant_json', 'merchant_json', 'https://feed.example/catalog.json', 'approved')"
        ))
        db.commit()

        result = publish_sources(db, approved_intake_sources(db))

        imported = result.imports[0]
        assert (imported.raw_record_count, imported.classified_offer_count, imported.public_offer_count) == (1, 0, 0)
        assert db.execute(text("SELECT status, product_count FROM source_intakes WHERE id=1")).one() == (
            "no_products",
            0,
        )
    finally:
        db.close()


def test_public_offer_count_is_scoped_to_the_intake_import(monkeypatch: pytest.MonkeyPatch):
    def loader(source: str | Path):
        item = record(str(source))
        item["token"] = "shared-shop"
        if str(source) == "unclassified":
            item["product_name"] = "Generic hosting support service"
            item["category_name"] = "Other"
        yield item

    monkeypatch.setitem(CONNECTORS, "merchant-json", loader)
    db = session_for("sqlite://")
    try:
        create_source_intakes(db)
        db.execute(text(
            "INSERT INTO source_intakes(id, source_type, detected_platform, source_url, status) "
            "VALUES (1, 'merchant_json', 'merchant_json', 'unclassified', 'approved')"
        ))
        db.commit()

        sources = [SourceSpec("merchant-json", "public"), *approved_intake_sources(db)]
        result = publish_sources(db, sources)

        assert result.imports[0].public_offer_count == 1
        assert result.imports[1].public_offer_count == 0
        assert db.execute(text("SELECT status FROM source_intakes WHERE id=1")).scalar_one() == "no_products"
    finally:
        db.close()


def test_approved_woocommerce_intake_requires_a_successful_live_import(monkeypatch: pytest.MonkeyPatch):
    def unavailable_loader(_source: str | Path):
        raise ValueError("WooCommerce public API validation failed")
        yield

    monkeypatch.setitem(CONNECTORS, "woocommerce-store", unavailable_loader)
    db = session_for("sqlite://")
    try:
        create_source_intakes(db)
        db.execute(text(
            "INSERT INTO source_intakes(id, source_type, detected_platform, source_url, status) "
            "VALUES (1, 'woocommerce', 'woocommerce', 'https://approved.example', 'approved')"
        ))
        db.commit()

        with pytest.raises(SourceImportError, match="public API validation failed"):
            publish_sources(db, approved_intake_sources(db))

        assert db.execute(text("SELECT status FROM source_intakes WHERE id=1")).scalar_one() == "approved"
        assert db.query(CatalogSnapshot).count() == 0
    finally:
        db.close()


def test_approved_intake_stays_approved_when_atomic_publish_fails(monkeypatch: pytest.MonkeyPatch):
    install_loader(monkeypatch, failing_source="https://feed.example/catalog.json")
    db = session_for("sqlite://")
    try:
        create_source_intakes(db)
        db.execute(text(
            "INSERT INTO source_intakes(id, source_type, detected_platform, source_url, status) "
            "VALUES (1, 'merchant_json', 'merchant_json', 'https://feed.example/catalog.json', 'approved')"
        ))
        db.commit()

        with pytest.raises(SourceImportError):
            publish_sources(db, approved_intake_sources(db))

        assert db.execute(text("SELECT status FROM source_intakes WHERE id=1")).scalar_one() == "approved"
        assert db.query(CatalogSnapshot).count() == 0
    finally:
        db.close()


def create_intake_tables(db) -> None:
    db.execute(text(
        "CREATE TABLE source_intakes ("
        "id INTEGER PRIMARY KEY, source_type TEXT, detected_platform TEXT, "
        "source_url TEXT, source_key TEXT, shop_name TEXT, contact_email TEXT, "
        "status TEXT, product_count INT DEFAULT 0, approved_at TEXT, finished_at TEXT, updated_at TEXT)"
    ))
    db.execute(text(
        "CREATE TABLE notification_outbox ("
        "id INTEGER PRIMARY KEY, event_type TEXT, recipient TEXT, subject TEXT, "
        "text_body TEXT, status TEXT, attempt_count INT, next_attempt_at TEXT, "
        "last_error TEXT, dedupe_key TEXT UNIQUE, created_at TEXT)"
    ))
    db.commit()


def install_16688_shop_loader(
    monkeypatch: pytest.MonkeyPatch,
    *,
    shop_no: str,
    shop_name: str,
    product_count: int = 4,
) -> None:
    """Emit records the way the real 16688 connector does: the resolved shop token.

    A goods-page source is resolved upstream, so the loader always yields the shop's
    canonical token and shop URL regardless of which page the applicant submitted.
    """

    def loader(source: str | Path):
        for i in range(1, product_count + 1):
            yield {
                "token": f"16688-{shop_no}",
                "shop_name": shop_name,
                "shop_url": f"https://www.16688.store/shop/{shop_no}",
                "source_platform": "16688",
                "product_key": f"16688:G{i}",
                "product_name": f"ChatGPT Plus 直充 {i}",
                "product_url": f"https://www.16688.store/goods/G{i}",
                "listed_price": "88.00",
                "currency": "CNY",
                "stock_count": 1,
                "product_status": "in_stock",
            }

    monkeypatch.setitem(CONNECTORS, "16688", loader)


def test_published_new_shop_intake_enqueues_onboarded_notification(monkeypatch: pytest.MonkeyPatch):
    shop_url = "https://www.16688.store/shop/S230844"
    install_16688_shop_loader(monkeypatch, shop_no="S230844", shop_name="凌越穹顶")
    db = session_for("sqlite://")
    try:
        create_intake_tables(db)
        db.execute(text(
            "INSERT INTO source_intakes(id, source_type, detected_platform, source_url, source_key, shop_name, contact_email, status) "
            "VALUES (44, '16688', '16688', :url, :url, '凌越穹顶', '3470570896@qq.com', 'approved')"
        ), {"url": shop_url})
        db.commit()

        publish_sources(db, approved_intake_sources(db))

        # Verify status is published
        assert db.execute(text("SELECT status, product_count FROM source_intakes WHERE id=44")).one() == ("published", 4)

        # Verify outbox entry
        outbox = db.execute(text("SELECT event_type, recipient, subject, text_body, dedupe_key FROM notification_outbox")).mappings().all()
        assert len(outbox) == 1
        assert outbox[0]["event_type"] == "shop_intake.onboarded"
        assert outbox[0]["recipient"] == "3470570896@qq.com"
        assert outbox[0]["subject"] == "店铺已正式收录"
        assert "凌越穹顶" in outbox[0]["text_body"]
        assert "4" in outbox[0]["text_body"]
        assert "本站收录页面：https://ai.pricememo.cn/shops/16688-S230844" in outbox[0]["text_body"]
        assert outbox[0]["dedupe_key"] == "source-intake:44:shop_intake.onboarded"

        # Idempotency: publishing again does not duplicate the notification
        publish_sources(db, approved_intake_sources(db))
        assert db.execute(text("SELECT count(*) FROM notification_outbox")).scalar_one() == 1
    finally:
        db.close()


def test_published_new_shop_submitted_via_goods_link_still_gets_onboarded(monkeypatch: pytest.MonkeyPatch):
    """A first-time shop applied through one goods page is new, not an existing shop."""
    goods_url = "https://www.16688.store/goods/G90000001"
    install_16688_shop_loader(monkeypatch, shop_no="S90000001", shop_name="新店直供")
    db = session_for("sqlite://")
    try:
        create_intake_tables(db)
        db.execute(text(
            "INSERT INTO source_intakes(id, source_type, detected_platform, source_url, source_key, shop_name, contact_email, status) "
            "VALUES (48, '16688', '16688', :goods, :goods, 'www.16688.store', 'new@example.com', 'approved')"
        ), {"goods": goods_url})
        db.commit()

        publish_sources(db, approved_intake_sources(db))

        outbox = db.execute(text("SELECT event_type, subject, text_body FROM notification_outbox")).mappings().all()
        assert len(outbox) == 1
        assert outbox[0]["event_type"] == "shop_intake.onboarded"
        assert outbox[0]["subject"] == "店铺已正式收录"
        body = outbox[0]["text_body"]
        assert "新店直供" in body
        assert "本站收录页面：https://ai.pricememo.cn/shops/16688-S90000001" in body
        assert "无需重复申请收录" not in body
    finally:
        db.close()


def test_published_goods_intake_for_existing_shop_explains_auto_discovery(monkeypatch: pytest.MonkeyPatch):
    """A single goods page for an already-indexed shop must not claim a new onboarding."""
    # The submitted goods page is one this shop already carries.
    goods_url = "https://www.16688.store/goods/G1"
    shop_url = "https://www.16688.store/shop/S358780"
    install_16688_shop_loader(monkeypatch, shop_no="S358780", shop_name="千羽ai批发")
    db = session_for("sqlite://")
    try:
        create_intake_tables(db)
        # The shop was indexed earlier, so it already exists before this application.
        db.execute(text(
            "INSERT INTO source_intakes(id, source_type, detected_platform, source_url, source_key, shop_name, contact_email, status) "
            "VALUES (46, '16688', '16688', :shop, :shop, '千羽ai批发', 'owner@example.com', 'published')"
        ), {"shop": shop_url})
        db.commit()
        publish_sources(db, approved_intake_sources(db))
        # A later applicant submits one goods page of that same, already-indexed shop.
        db.execute(text(
            "INSERT INTO source_intakes(id, source_type, detected_platform, source_url, source_key, shop_name, contact_email, status) "
            "VALUES (47, '16688', '16688', :goods, :goods, 'www.16688.store', '2172382955@qq.com', 'approved')"
        ), {"goods": goods_url})
        db.commit()

        publish_sources(db, approved_intake_sources(db))

        outbox = db.execute(text(
            "SELECT event_type, recipient, subject, text_body FROM notification_outbox "
            "WHERE recipient = '2172382955@qq.com'"
        )).mappings().all()
        assert len(outbox) == 1
        assert outbox[0]["event_type"] == "shop_intake.goods_added"
        assert outbox[0]["subject"] == "店铺已收录，新增商品无需重新申请"
        body = outbox[0]["text_body"]
        assert "所属店铺：千羽ai批发" in body
        assert f"店铺地址：{shop_url}" in body
        assert f"本次提交地址：{goods_url}" in body
        assert "新增商品无需再次提交收录申请" in body
        assert "系统会自动扫描并同步" in body
        assert "店铺收录页面：https://ai.pricememo.cn/shops/16688-S358780" in body
        # The broken link that treated the goods URL as a shop token must not return.
        assert "/shops/https" not in body
        assert "店铺已正式收录" not in body
    finally:
        db.close()


def test_published_intake_skips_notification_when_no_email(monkeypatch: pytest.MonkeyPatch):
    install_loader(monkeypatch)
    db = session_for("sqlite://")
    try:
        db.execute(text(
            "CREATE TABLE source_intakes ("
            "id INTEGER PRIMARY KEY, source_type TEXT, detected_platform TEXT, "
            "source_url TEXT, source_key TEXT, shop_name TEXT, contact_email TEXT, "
            "status TEXT, product_count INT DEFAULT 0, approved_at TEXT, finished_at TEXT, updated_at TEXT)"
        ))
        db.execute(text(
            "CREATE TABLE notification_outbox ("
            "id INTEGER PRIMARY KEY, event_type TEXT, recipient TEXT, subject TEXT, "
            "text_body TEXT, status TEXT, attempt_count INT, next_attempt_at TEXT, "
            "last_error TEXT, dedupe_key TEXT UNIQUE, created_at TEXT)"
        ))
        db.execute(text(
            "INSERT INTO source_intakes(id, source_type, detected_platform, source_url, source_key, shop_name, contact_email, status) "
            "VALUES (42, '16688', '16688', 'https://www.16688.store/shop/S269286', 'https://www.16688.store/shop/S269286', 'www.16688.store', '', 'approved')"
        ))
        db.commit()

        publish_sources(db, approved_intake_sources(db))

        assert db.execute(text("SELECT status FROM source_intakes WHERE id=42")).scalar_one() == "published"
        assert db.execute(text("SELECT count(*) FROM notification_outbox")).scalar_one() == 0
    finally:
        db.close()


def test_carry_forward_prunes_stale_offers_for_touched_shops(monkeypatch: pytest.MonkeyPatch):
    custom_records = {
        "round1": [
            {
                "token": "shop-alpha",
                "shop_name": "Shop Alpha",
                "shop_url": "https://alpha.example",
                "source_platform": "merchant_json",
                "product_key": "P1",
                "product_name": "ChatGPT Plus Alpha 1",
                "product_url": "https://alpha.example/p1",
                "listed_price": "28.80",
                "currency": "CNY",
                "stock_count": 4,
                "product_status": "in_stock",
            },
            {
                "token": "shop-alpha",
                "shop_name": "Shop Alpha",
                "shop_url": "https://alpha.example",
                "source_platform": "merchant_json",
                "product_key": "P2",
                "product_name": "ChatGPT Plus Alpha 2",
                "product_url": "https://alpha.example/p2",
                "listed_price": "135.00",
                "currency": "CNY",
                "stock_count": 5,
                "product_status": "in_stock",
            },
            {
                "token": "shop-beta",
                "shop_name": "Shop Beta",
                "shop_url": "https://beta.example",
                "source_platform": "merchant_json",
                "product_key": "P3",
                "product_name": "ChatGPT Plus Beta",
                "product_url": "https://beta.example/p3",
                "listed_price": "140.00",
                "currency": "CNY",
                "stock_count": 2,
                "product_status": "in_stock",
            },
        ],
        "round2": [
            # P1 has been removed from shop-alpha upstream! Only P2 remains.
            {
                "token": "shop-alpha",
                "shop_name": "Shop Alpha",
                "shop_url": "https://alpha.example",
                "source_platform": "merchant_json",
                "product_key": "P2",
                "product_name": "ChatGPT Plus Alpha 2",
                "product_url": "https://alpha.example/p2",
                "listed_price": "135.00",
                "currency": "CNY",
                "stock_count": 5,
                "product_status": "in_stock",
            },
        ],
    }

    def custom_loader(source: str | Path):
        for rec in custom_records.get(str(source), []):
            yield dict(rec)

    monkeypatch.setitem(CONNECTORS, "merchant-json", custom_loader)

    db = session_for("sqlite://")
    try:
        # First publication: all 3 offers published
        first_result = publish_sources(db, [SourceSpec("merchant-json", "round1")])
        assert first_result.offer_count == 3

        # Second publication: incremental sync with carry_forward_current=True
        # Only shop-alpha updated, P1 removed upstream.
        second_result = publish_sources(
            db,
            [SourceSpec("merchant-json", "round2")],
            carry_forward_current=True,
        )

        assert second_result.imports[0].pruned == 1
        assert second_result.offer_count == 2

        all_offers = {
            raw.source_product_key: offer
            for offer, raw in db.query(Offer, RawProduct).join(RawProduct, Offer.raw_product_id == RawProduct.id).all()
        }
        # P1 must be pruned: snapshot_id removed and stock_status marked unavailable
        assert all_offers["P1"].snapshot_id is None
        assert all_offers["P1"].stock_status == "unavailable"

        # P2 must be in the new snapshot
        assert all_offers["P2"].snapshot_id == second_result.snapshot_id
        assert all_offers["P2"].stock_status == "in_stock"

        # P3 from untouched shop-beta must be preserved in the new snapshot
        assert all_offers["P3"].snapshot_id == second_result.snapshot_id
        assert all_offers["P3"].stock_status == "in_stock"
    finally:
        db.close()


def test_import_result_to_dict_json_serializable():
    import json
    from publish_catalog import ImportResult

    res = ImportResult(
        connector="16688",
        source="https://www.16688.store/shop/S294441",
        total=10,
        raw_record_count=10,
        classified_offer_count=8,
        public_offer_count=5,
        created=5,
        changed=0,
        pruned=0,
        offer_ids={101, 102, 103},
    )
    d = res.to_dict()
    assert "offer_ids" not in d
    assert d["public_offer_count"] == 5
    payload = json.dumps({"imports": [d]})
    parsed = json.loads(payload)
    assert parsed["imports"][0]["connector"] == "16688"


def test_ldxp_carry_forward_prunes_closed_and_empty_shops_without_pruning_failed_shops(tmp_path):
    import sqlite3
    from common import RawProduct, Shop

    ldxp_db = tmp_path / "ldxp.db"
    conn = sqlite3.connect(ldxp_db)
    conn.executescript("""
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
            product_key TEXT,
            product_name TEXT,
            category_name TEXT,
            product_url TEXT,
            listed_price REAL,
            stock_count INTEGER,
            product_status TEXT,
            auto_delivery TEXT,
            collected_at TEXT,
            raw_json TEXT
        );
    """)
    for token, status in (("SHOP_CLOSED", "success"), ("SHOP_EMPTY", "success"), ("SHOP_ERR", "success")):
        conn.execute(
            "INSERT INTO candidates VALUES (?, ?, 10, '2026-07-26T00:00:00+00:00', 0, '2026-07-26T00:00:00+00:00')",
            (token, status),
        )
        conn.execute(
            "INSERT INTO matches VALUES (?, ?, ?, ?, 'ChatGPT Plus 成品号 月卡', 'GPT', ?, 88.0, 5, '有货', '是', '2026-07-26T00:00:00+00:00', '{}')",
            (token, f"Shop {token}", f"https://pay.ldxp.cn/shop/{token}", f"k-{token}", f"https://pay.ldxp.cn/item/{token}"),
        )
    conn.commit()
    conn.close()

    db = session_for("sqlite://")
    try:
        first = publish_sources(db, [SourceSpec("ldxp", str(ldxp_db))])
        assert first.offer_count == 3

        # Next scan: SHOP_CLOSED is closed (0 matches), SHOP_EMPTY is empty_shop (0 matches),
        # SHOP_ERR hit challenge/error (0 matches — must NOT be pruned).
        conn = sqlite3.connect(ldxp_db)
        conn.execute("DELETE FROM matches")
        conn.execute("UPDATE candidates SET status='closed' WHERE token='SHOP_CLOSED'")
        conn.execute("UPDATE candidates SET status='empty_shop' WHERE token='SHOP_EMPTY'")
        conn.execute("UPDATE candidates SET status='challenge' WHERE token='SHOP_ERR'")
        conn.commit()
        conn.close()

        second = publish_sources(db, [SourceSpec("ldxp", str(ldxp_db))], carry_forward_current=True)
        assert second.imports[0].pruned == 2
        assert second.offer_count == 1

        shops = {s.token: s for s in db.query(Shop).all()}
        assert shops["SHOP_CLOSED"].status == "closed"
        assert shops["SHOP_EMPTY"].status == "success"

        offers_by_token = {
            s.token: o
            for o, s in db.query(Offer, Shop).join(Shop, Offer.shop_id == Shop.id).all()
        }
        assert offers_by_token["SHOP_CLOSED"].snapshot_id is None
        assert offers_by_token["SHOP_CLOSED"].stock_status == "unavailable"
        assert offers_by_token["SHOP_EMPTY"].snapshot_id is None
        assert offers_by_token["SHOP_EMPTY"].stock_status == "unavailable"
        assert offers_by_token["SHOP_ERR"].snapshot_id == second.snapshot_id
        assert offers_by_token["SHOP_ERR"].stock_status == "in_stock"
    finally:
        db.close()
