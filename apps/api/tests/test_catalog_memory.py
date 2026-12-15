"""Keep public reads proportional to the returned details, not merchant payload size."""
from collections import Counter
from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest
from sqlalchemy import create_engine, event, text, update
from sqlalchemy.dialects import postgresql
from sqlalchemy.orm import Session

from app.database import Base
from app.models import CatalogSnapshot, Offer, Product, RawProduct, Shop
from app.services.catalog import (
    OfferFilters,
    get_product_detail,
    get_product_group_page,
    get_product_offer_page,
    list_product_cards,
)


@pytest.fixture
def large_catalog():
    engine = create_engine('sqlite://')
    Base.metadata.create_all(engine)
    now = datetime.now(timezone.utc)
    with Session(engine) as db:
        snapshot = CatalogSnapshot(source='memory-test', published_at=now)
        shop = Shop(token='memory-shop', name='Shop', source_url='https://example.com')
        product = Product(slug='memory-product', platform='OpenAI', display_name='Product')
        db.add_all([snapshot, shop, product])
        db.flush()
        for index in range(160):
            raw = RawProduct(
                shop_id=shop.id, source_product_key=str(index), original_name=f'Quote {index}',
                raw_json={'description': '<p>' + 'description ' * 800 + '</p>'},
            )
            db.add(raw)
            db.flush()
            db.add(Offer(
                raw_product_id=raw.id, product_id=product.id, shop_id=shop.id,
                snapshot_id=snapshot.id, price=Decimal('1' if index == 0 else '100'),
                currency='CNY', stock_status='in_stock', is_comparable=True,
                delivery_type='finished_account', item_fingerprint=f'item-{index}',
                tags=['account'], observed_at=now, source_url='https://example.com/item',
            ))
        db.commit()
        product_id, snapshot_id = product.id, snapshot.id
    yield engine, product_id, snapshot_id
    engine.dispose()


@pytest.mark.parametrize('endpoint,detail_limit', [
    ('offers', 7), ('groups', 7), ('detail', 30), ('cards', 0),
])
def test_catalog_reads_bound_materialized_offer_details(large_catalog, endpoint, detail_limit):
    engine, product_id, snapshot_id = large_catalog
    loaded = Counter()
    with Session(engine) as db:
        event.listen(db, 'loaded_as_persistent', lambda _db, obj: loaded.update([type(obj).__name__]))
        if endpoint == 'offers':
            result = get_product_offer_page(db, 'memory-product', offset=7, limit=7, snapshot_id=snapshot_id)
            assert len(result) == 7
        elif endpoint == 'groups':
            result, groups, offers = get_product_group_page(db, product_id, offset=7, limit=7, filters=OfferFilters())
            assert len(result) == 7 and groups == offers == 160
        elif endpoint == 'detail':
            result = get_product_detail(db, 'memory-product', snapshot_id=snapshot_id)
            assert result.offer_count == 160 and len(result.offer_groups) == 30
            assert result.lowest_price == Decimal('100')
        else:
            result = list_product_cards(db, limit=24, snapshot_id=snapshot_id)
            assert len(result) == 1 and result[0].offer_count == 160
            assert result[0].trusted_offer_count == 159
        assert loaded['RawProduct'] <= detail_limit
        assert loaded['Offer'] <= detail_limit


def test_stock_rankings_are_shared_across_offsets_only_within_the_same_scope(large_catalog, monkeypatch):
    from app.services import catalog
    engine, _, snapshot_id = large_catalog
    catalog.clear_public_read_caches()
    opts = dict(limit=100, filters=OfferFilters(in_stock=True))
    with Session(engine) as db:
        catalog.begin_catalog_read(db)
        calls = []
        def rank(_connection, _cursor, sql, *_):
            if "representative_rank" in sql:
                calls.append(1)
        event.listen(engine, "before_cursor_execute", rank)
        try:
            page = catalog.get_catalog_group_page(db, offset=0, **opts)
            more = catalog.get_catalog_group_page(db, offset=100, **opts)
            beyond = catalog.get_catalog_group_page(db, offset=200, **opts)
            assert page[1:] == more[1:] == beyond[1:]
            assert page[1:5] == (160, 160, 160, 160)
            assert [len(p[0]) for p in (page, more, beyond)] == [100, 60, 0]
            assert len({g.representative.id for g in page[0] + more[0]}) == 160
            assert len(calls) == 1
            assert not page[0][0].representative.is_trusted_price
            assert catalog.get_catalog_group_page(db, offset=0, platform="Other", **opts)[1] == 0
            assert catalog.get_catalog_group_page(db, offset=0, limit=100,
                filters=OfferFilters(in_stock=True, source_platform="16688"))[1] == 0
            assert len(calls) == 3
            with monkeypatch.context() as scoped:
                scoped.setattr(catalog.get_settings(), "public_read_cache_ttl_seconds", 0)
                assert catalog.get_catalog_group_page(db, offset=100, **opts) == more
            assert len(calls) == 4
            catalog.clear_public_read_caches()
            catalog.get_catalog_group_page(db, offset=100, **opts)
            assert len(calls) == 5
            assert db.get(CatalogSnapshot, snapshot_id).id == snapshot_id
        finally:
            event.remove(engine, "before_cursor_execute", rank)
            catalog.clear_public_read_caches()


def test_stock_page_cannot_outlive_the_earliest_observation(large_catalog, monkeypatch):
    from app.services import catalog
    engine, _, _ = large_catalog
    now = datetime.now(timezone.utc)
    with Session(engine) as db:
        db.execute(update(Offer).where(Offer.price == 1).values(observed_at=now - timedelta(hours=2)))
        db.commit()
        catalog.clear_public_read_caches()
        catalog.begin_catalog_read(db)
        opts = dict(offset=0, limit=100, filters=OfferFilters(in_stock=True))
        monkeypatch.setattr(catalog, "_stock_cutoff", lambda *_: now - timedelta(hours=3))
        assert catalog.get_catalog_group_page(db, **opts)[1] == 160
        monkeypatch.setattr(catalog, "_stock_cutoff", lambda *_: now - timedelta(hours=1))
        fresh = catalog.get_catalog_group_page(db, **opts)
        assert fresh[1] == 159
        assert fresh[0][0].representative.price == 100
        catalog.clear_public_read_caches()


def test_page_trust_uses_prices_beyond_the_page_and_keeps_all_details(large_catalog):
    engine, _, snapshot_id = large_catalog
    with Session(engine) as db:
        page = get_product_offer_page(db, 'memory-product', offset=0, limit=1, snapshot_id=snapshot_id)
        assert len(page) == 1
        assert page[0].price == Decimal('1')
        assert not page[0].is_trusted_price
        assert page[0].original_name == 'Quote 0'
        assert page[0].description_available
        assert page[0].original_description == ''  # Full text remains available through its existing endpoint.
        assert get_product_offer_page(db, 'memory-product', offset=160, limit=30, snapshot_id=snapshot_id) == []


def test_offer_sql_only_returns_the_requested_slice(large_catalog, monkeypatch):
    engine, _, snapshot_id = large_catalog
    sizes = []
    with Session(engine) as db:
        execute = db.execute
        def capture(statement, *args, **kwargs):
            result = execute(statement, *args, **kwargs)
            if "Offer" not in result.keys():
                return result
            # Without materialization, PostgreSQL can execute the median
            # windows once per output row when it misestimates page size.
            pg_query = str(statement.compile(dialect=postgresql.dialect()))
            assert "offer_medians AS MATERIALIZED" in pg_query
            frozen = result.freeze()
            sizes.append(len(frozen.data))
            return frozen()
        monkeypatch.setattr(db, "execute", capture)
        rows = get_product_offer_page(db, "memory-product", offset=151, limit=7, snapshot_id=snapshot_id)
        assert len(rows) == 7
        assert sizes == [7]
        assert get_product_offer_page(db, "memory-product", offset=160, limit=7, snapshot_id=snapshot_id) == []
        assert sizes == [7, 0]


def test_offer_page_medians_keep_half_cents_and_scope(large_catalog):
    engine, _, snapshot_id = large_catalog
    with Session(engine) as db:
        items = db.query(Offer).order_by(Offer.id).all()
        for item, price in zip(items, ("10.00", "40.01", "500.00", "600.00", "600.00", "600.00")):
            item.price = Decimal(price)
        items[2].stock_status = "out_of_stock"
        items[3].is_comparable = False
        items[4].currency = "USD"
        items[5].delivery_type = "subscription_recharge"
        for item in items[6:]:
            item.approved = False
        db.commit()
        # 40% of 25.005 is 10.002. Rounding the median to cents too early
        # would incorrectly promote the first quote.
        first = get_product_offer_page(db, "memory-product", offset=0, limit=1, snapshot_id=snapshot_id)
        assert first[0].price == Decimal("10") and not first[0].is_trusted_price
        scoped = get_product_offer_page(db, "memory-product", offset=0, limit=1,
                                        filters=OfferFilters(max_price=Decimal("10")), snapshot_id=snapshot_id)
        assert scoped[0].is_trusted_price


def test_publish_during_quote_read_cannot_turn_the_page_empty(tmp_path):
    engine = create_engine('sqlite:///' + str(tmp_path / 'publication.db'))
    with engine.connect() as connection:
        connection.execute(text('PRAGMA journal_mode=WAL'))
    Base.metadata.create_all(engine)
    now = datetime.now(timezone.utc)
    with Session(engine) as db:
        shop = Shop(token='atomic', name='Atomic', source_url='https://example.com')
        product = Product(slug='atomic', platform='OpenAI', display_name='Atomic')
        snapshot = CatalogSnapshot(source='before', published_at=now)
        db.add_all([shop, product, snapshot])
        db.flush()
        raw = RawProduct(shop_id=shop.id, source_product_key='1', original_name='Atomic quote')
        db.add(raw)
        db.flush()
        db.add(Offer(raw_product_id=raw.id, product_id=product.id, shop_id=shop.id,
                     snapshot_id=snapshot.id, price=Decimal('10'), observed_at=now,
                     stock_status='in_stock', is_comparable=True))
        db.commit()
        old_snapshot_id = snapshot.id
    published = []

    def publish_after_price_read(_conn, _cursor, statement, _parameters, _context, _executemany):
        if published or 'FROM offers' not in statement:
            return
        published.append(None)
        with Session(engine) as writer:
            new = CatalogSnapshot(source='after', published_at=now)
            writer.add(new)
            writer.flush()
            writer.execute(update(Offer).values(snapshot_id=new.id, price=Decimal('20')))
            writer.commit()
            published[0] = new.id

    event.listen(engine, 'after_cursor_execute', publish_after_price_read)
    try:
        with Session(engine) as db:
            page = get_product_offer_page(db, 'atomic', offset=0, limit=1, snapshot_id=old_snapshot_id)
            assert published
            assert len(page) == 1 and page[0].price == Decimal('10')
        with Session(engine) as db:
            page = get_product_offer_page(db, 'atomic', offset=0, limit=1, snapshot_id=published[0])
            assert len(page) == 1 and page[0].price == Decimal('20')
    finally:
        event.remove(engine, 'after_cursor_execute', publish_after_price_read)
        engine.dispose()
