"""Regression tests for the connection-pool starvation incident.

Production ran with SQLAlchemy's default QueuePool (size 5, overflow 10,
timeout 30s). Every sync endpoint holds one anyio worker thread while it waits
for a connection, so once the pool saturated, all 40 workers parked on
``QueuePool._do_get`` and ``/health`` — which touches no database at all —
timed out too. These tests pin the three fixes:

1. the pool timeout is short enough to fail fast instead of parking a worker;
2. ``get_db`` rolls back on error so no connection returns to the pool with an
   open transaction (the ``idle in transaction`` rows that held the pool);
3. the current-snapshot pointer is cached, so the hottest public read stops
   costing one round trip per request.
"""

from __future__ import annotations

import time
from datetime import datetime, timezone

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.core.config import get_settings
from app.database import get_db
from app.models import Base, CatalogSnapshot
from app.services.catalog import (
    clear_current_snapshot_cache,
    get_current_snapshot,
)


@pytest.fixture(autouse=True)
def _clear_snapshot_cache():
    clear_current_snapshot_cache()
    yield
    clear_current_snapshot_cache()


def _sqlite_session() -> Session:
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    return Session(engine)


def test_pool_timeout_stays_under_the_worker_budget():
    """A pool wait must not consume a worker thread for the old 30 seconds."""
    settings = get_settings()
    assert settings.db_pool_timeout_seconds <= 10
    assert settings.db_pool_timeout_seconds < 30
    assert settings.db_pool_size >= 1
    assert settings.db_pool_max_overflow >= 0


def test_postgres_engine_uses_configured_pool_limits(monkeypatch):
    """The pool knobs reach create_engine for non-SQLite URLs."""
    settings = get_settings()
    monkeypatch.setattr(settings, "db_pool_size", 7)
    monkeypatch.setattr(settings, "db_pool_max_overflow", 3)
    monkeypatch.setattr(settings, "db_pool_timeout_seconds", 2.5)
    monkeypatch.setattr(settings, "db_pool_recycle_seconds", 900)

    # Re-import the module so module-level engine construction reruns.
    import importlib

    import app.database as database

    monkeypatch.setattr(settings, "database_url", "postgresql+psycopg://u:p@localhost:5432/db")
    reloaded = importlib.reload(database)
    try:
        pool = reloaded.engine.pool
        assert pool.size() == 7
        assert pool._max_overflow == 3
        assert pool._timeout == 2.5
        assert pool._recycle == 900
    finally:
        monkeypatch.undo()
        importlib.reload(database)


def test_get_db_rolls_back_when_the_endpoint_raises():
    """A failing endpoint must not return a connection with an open transaction."""
    session = _sqlite_session()
    session.add(CatalogSnapshot(source="rollback", published_at=datetime.now(timezone.utc)))
    session.commit()

    closed: list[bool] = []

    class _TrackingSession:
        def __init__(self, inner: Session) -> None:
            self._inner = inner

        def __getattr__(self, name):
            return getattr(self._inner, name)

        def rollback(self) -> None:
            closed.append(True)
            self._inner.rollback()

        def close(self) -> None:
            self._inner.close()

    import app.database as database

    original = database.SessionLocal
    database.SessionLocal = lambda: _TrackingSession(session)
    try:
        generator = get_db()
        next(generator)
        with pytest.raises(RuntimeError):
            generator.throw(RuntimeError("endpoint exploded"))
    finally:
        database.SessionLocal = original

    assert closed == [True], "get_db must roll back before closing on error"


def test_current_snapshot_cache_serves_repeated_lookups_without_a_query():
    """The second lookup inside the TTL must not hit the database again."""
    db = _sqlite_session()
    db.add(CatalogSnapshot(source="older", published_at=datetime(2026, 1, 1, tzinfo=timezone.utc)))
    db.add(CatalogSnapshot(source="newest", published_at=datetime(2026, 2, 1, tzinfo=timezone.utc)))
    db.commit()

    first = get_current_snapshot(db)
    assert first is not None and first.source == "newest"

    statements: list[str] = []

    def _record(conn, cursor, statement, parameters, context, executemany):
        statements.append(statement)

    from sqlalchemy import event

    engine = db.get_bind()
    event.listen(engine, "before_cursor_execute", _record)
    try:
        second = get_current_snapshot(db)
    finally:
        event.remove(engine, "before_cursor_execute", _record)

    assert second is not None and second.source == "newest"
    assert statements == [], "cached lookup must not issue SQL"


def test_current_snapshot_cache_expires_and_returns_detached_rows():
    """After the TTL the cache re-reads and never hands back a bound instance."""
    db = _sqlite_session()
    db.add(CatalogSnapshot(source="first", published_at=datetime(2026, 1, 1, tzinfo=timezone.utc)))
    db.commit()

    first = get_current_snapshot(db)
    assert first is not None
    # A detached copy: the cached value must not belong to the live session.
    assert first not in db

    db.add(CatalogSnapshot(source="second", published_at=datetime(2026, 3, 1, tzinfo=timezone.utc)))
    db.commit()

    # Still inside the default TTL, so the pointer is intentionally stale.
    assert get_current_snapshot(db).source == "first"

    settings = get_settings()
    original = settings.current_snapshot_cache_ttl_seconds
    settings.current_snapshot_cache_ttl_seconds = 0
    try:
        refreshed = get_current_snapshot(db)
    finally:
        settings.current_snapshot_cache_ttl_seconds = original

    assert refreshed is not None and refreshed.source == "second"


def test_current_snapshot_cache_is_isolated_per_engine():
    """Two databases in one process must not share a cached pointer."""
    db_a = _sqlite_session()
    db_a.add(CatalogSnapshot(source="a", published_at=datetime(2026, 1, 1, tzinfo=timezone.utc)))
    db_a.commit()

    db_b = _sqlite_session()
    db_b.add(CatalogSnapshot(source="b", published_at=datetime(2026, 5, 1, tzinfo=timezone.utc)))
    db_b.commit()

    assert get_current_snapshot(db_a).source == "a"
    assert get_current_snapshot(db_b).source == "b"


def test_concurrency_budget_prevents_threadpool_queuepool_priority_inversion(monkeypatch):
    """Public concurrency limit must stay strictly below both DB pool and AnyIO workers."""
    settings = get_settings()
    pool_total = settings.db_pool_size + settings.db_pool_max_overflow
    assert settings.api_max_concurrent_requests < pool_total
    assert settings.api_max_concurrent_requests < settings.api_worker_threads

    import importlib
    import app.database as database

    monkeypatch.setattr(settings, "database_url", "postgresql+psycopg://u:p@localhost:5432/db")
    reloaded = importlib.reload(database)
    try:
        opts = str(reloaded.connect_args.get("options") or "")
        assert "idle_in_transaction_session_timeout=" in opts
        assert "statement_timeout=" in opts
    finally:
        monkeypatch.undo()
        importlib.reload(database)


def test_public_concurrency_guard_sheds_excess_load_while_keeping_health_instant(monkeypatch):
    """When public slots are full, excess requests fail fast with 503 while /health stays 200."""
    import asyncio
    from app.main import _PublicConcurrencyGuardMiddleware

    settings = get_settings()
    monkeypatch.setattr(settings, "api_max_concurrent_requests", 1)
    monkeypatch.setattr(settings, "api_concurrency_wait_seconds", 0.05)

    started = asyncio.Event()
    release = asyncio.Event()

    async def inner_app(scope, receive, send):
        if scope["path"] == "/health":
            await send({"type": "http.response.start", "status": 200, "headers": []})
            await send({"type": "http.response.body", "body": b'{"status":"ok"}'})
            return
        started.set()
        await release.wait()
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b"done"})

    guard = _PublicConcurrencyGuardMiddleware(inner_app)

    async def call(path: str):
        captured: dict[str, object] = {}

        async def receive():
            return {"type": "http.request", "body": b"", "more_body": False}

        async def send(message):
            if message["type"] == "http.response.start":
                captured["status"] = message["status"]
                captured["headers"] = {k.lower(): v for k, v in message.get("headers", [])}

        await guard({"type": "http", "path": path, "headers": []}, receive, send)
        return captured

    async def scenario():
        first = asyncio.create_task(call("/api/v1/catalog/groups"))
        await started.wait()
        # /health must bypass the saturated public gate immediately.
        health_res = await call("/health")
        assert health_res["status"] == 200
        # Second public request must shed quickly with 503 + Retry-After.
        second_res = await call("/api/v1/products/chatgpt-plus")
        assert second_res["status"] == 503
        assert second_res["headers"].get(b"retry-after") == b"6"
        # Filling the pending queue must shed extra public load immediately without waiting.
        monkeypatch.setattr(settings, "api_concurrency_wait_seconds", 5.0)
        waiters = [
            asyncio.create_task(call("/api/v1/products/chatgpt-plus")),
            asyncio.create_task(call("/api/v1/products/chatgpt-plus")),
        ]
        await asyncio.sleep(0.02)
        t0 = time.monotonic()
        overflow_res = await call("/api/v1/products/chatgpt-plus")
        elapsed = time.monotonic() - t0
        assert overflow_res["status"] == 503
        assert overflow_res["headers"].get(b"retry-after") == b"6"
        assert elapsed < 0.5, f"queue overflow should shed immediately, took {elapsed:.2f}s"
        # Control endpoints must still bypass even when the public queue is full.
        assert (await call("/health"))["status"] == 200
        release.set()
        first_res = await first
        assert first_res["status"] == 200
        for waiter in waiters:
            assert (await waiter)["status"] == 200

    asyncio.run(scenario())


@pytest.mark.parametrize("route,budget", [
    ("/api/v1/catalog/groups", "aggregates"),
    ("/api/v1/products/chatgpt-plus/history", "history_reads"),
])
def test_identical_cold_reads_wait_outside_database_slots_and_release_on_cancellation(monkeypatch, route, budget):
    import asyncio
    from app.main import _PublicConcurrencyGuardMiddleware

    monkeypatch.setattr(get_settings(), "api_max_concurrent_requests", 24)
    monkeypatch.setattr(get_settings(), "public_read_cache_ttl_seconds", 30)
    monkeypatch.setattr(get_settings(), "price_trend_cache_ttl_seconds", 3600)

    async def scenario():
        entered = []
        release = asyncio.Event()

        async def handler(scope, receive, send):
            entered.append(scope["query_string"])
            if scope["path"] == route:
                await release.wait()

        guard = _PublicConcurrencyGuardMiddleware(handler)
        async def request(query, path=route):
            await guard({"type": "http", "method": "GET", "path": path, "query_string": query}, None, None)

        first = asyncio.create_task(request(b"source_platform=ldxp"))
        await asyncio.sleep(0)
        duplicate = asyncio.create_task(request(b"source_platform=ldxp"))
        other = asyncio.create_task(request(b"source_platform=16688"))
        await asyncio.sleep(0)
        assert entered == [b"source_platform=ldxp", b"source_platform=16688"]
        assert getattr(guard._gate(), budget)._value == (2 if budget == "aggregates" else 0)
        await request(b"click", "/api/v1/offers/7")
        first.cancel()
        await asyncio.gather(first, return_exceptions=True)
        release.set()
        await asyncio.gather(duplicate, other)
        assert entered == [b"source_platform=ldxp", b"source_platform=16688", b"click", b"source_platform=ldxp"]
        assert not getattr(guard._gate(), budget).locked()
        assert guard._gate().pending == 0

    asyncio.run(scenario())


def test_bulk_group_pages_and_shop_lists_leave_room_for_interactive_reads(monkeypatch):
    import asyncio
    from app.main import _PublicConcurrencyGuardMiddleware

    monkeypatch.setattr(get_settings(), "api_max_concurrent_requests", 24)
    monkeypatch.setattr(get_settings(), "public_read_cache_ttl_seconds", 30)

    async def scenario():
        entered = []
        release = asyncio.Event()
        async def handler(scope, receive, send):
            entered.append(scope["query_string"])
            if scope["query_string"] != b"source_platform=ldxp":
                await release.wait()
        guard = _PublicConcurrencyGuardMiddleware(handler)
        async def request(path, query):
            await guard({"type": "http", "method": "GET", "path": path, "query_string": query}, None, None)

        route = "/api/v1/catalog/groups"
        queries = [
            b"in_stock=true&limit=100&offset=0",
            b"in_stock=true&limit=100&offset=100",
            b"in_stock=true&limit=100&offset=200&product=x",
            b"in_stock=true&limit=100&offset=300&product=y",
        ]
        tasks = [asyncio.create_task(request(route, query)) for query in queries]
        tasks += [asyncio.create_task(request(f"/api/v1/shops/s{i}", b"shop")) for i in range(10)]
        await asyncio.sleep(0)
        assert entered[:2] == [queries[0], queries[2]]
        assert entered.count(b"shop") == 4
        await asyncio.wait_for(request(route, b"source_platform=ldxp"), 1)
        tasks[0].cancel()
        tasks[4].cancel()
        release.set()
        outcomes = await asyncio.gather(*tasks, return_exceptions=True)
        assert sum(isinstance(v, asyncio.CancelledError) for v in outcomes) == 2
        assert all(v is None or isinstance(v, asyncio.CancelledError) for v in outcomes)
        assert len(entered) == len(tasks) + 1 and guard._gate().pending == 0
        assert not guard._gate().bulk_groups.locked() and not guard._gate().shop_reads.locked()

    asyncio.run(scenario())


def test_cached_shop_pages_can_send_concurrently_without_blocking_other_shops(monkeypatch):
    import asyncio
    from app.main import _PublicConcurrencyGuardMiddleware

    monkeypatch.setattr(get_settings(), "public_read_cache_ttl_seconds", 30)

    async def scenario():
        entered = []
        release = asyncio.Event()

        async def handler(scope, receive, send):
            entered.append(scope["query_string"])
            if scope["query_string"] == b"offer_offset=60":
                await release.wait()

        guard = _PublicConcurrencyGuardMiddleware(handler)
        async def request(shop, query):
            await guard({"type": "http", "path": "/api/v1/shops/" + shop, "query_string": query}, None, None)

        first = asyncio.create_task(request("store", b"offer_offset=60"))
        await asyncio.sleep(0)
        second = asyncio.create_task(request("store", b"offer_offset=90"))
        await asyncio.sleep(0)
        await asyncio.wait_for(request("elsewhere", b"offer_offset=30"), 1)
        assert entered == [b"offer_offset=60", b"offer_offset=90", b"offer_offset=30"]
        release.set()
        await asyncio.gather(first, second)
        assert guard._gate().pending == 0

    asyncio.run(scenario())


@pytest.mark.parametrize("limit,occupied_slots", [(24, 3), (6, 1)])
def test_parallel_exports_and_detail_reads_cannot_queue_a_search_behind_them(monkeypatch, limit, occupied_slots):
    import asyncio
    from app.main import _PublicConcurrencyGuardMiddleware

    monkeypatch.setattr(get_settings(), "api_max_concurrent_requests", limit)

    async def scenario():
        release = asyncio.Event()
        occupied = asyncio.Event()
        entered = []

        async def handler(scope, receive, send):
            entered.append(scope["query_string"])
            if len(entered) == occupied_slots:
                occupied.set()
            if scope["query_string"] not in (b"q=gpt", b"source_platform=kmdian", b"source_platform=ldxp&sort=quality&limit=100"):
                await release.wait()

        guard = _PublicConcurrencyGuardMiddleware(handler)
        async def request(path, query):
            await guard({"type": "http", "method": "GET", "path": path, "query_string": query}, None, None)

        route = "/api/v1/catalog/groups"
        work = [
            asyncio.create_task(request(route, b"limit=100&product=a")),
            asyncio.create_task(request("/api/v1/products/b/groups", b"limit=100")),
            asyncio.create_task(request("/api/v1/catalog/sitemap", b"")),
        ]
        await asyncio.wait_for(occupied.wait(), 1)
        queued = [asyncio.create_task(request("/api/v1/products/c", b"comparable=true")),
                  asyncio.create_task(request("/api/v1/meta", b""))]
        await asyncio.sleep(0)
        assert len(entered) == occupied_slots and guard._gate().page_pending == 5
        await asyncio.wait_for(request(route, b"q=gpt"), 1)
        await asyncio.wait_for(request("/api/v1/products/c", b"source_platform=kmdian"), 1)
        await asyncio.wait_for(request("/api/v1/products", b"source_platform=ldxp&sort=quality&limit=100"), 1)
        assert entered[occupied_slots:] == [b"q=gpt", b"source_platform=kmdian", b"source_platform=ldxp&sort=quality&limit=100"]
        for task in queued:
            task.cancel()
        release.set()
        await asyncio.gather(*work)
        for task in queued:
            with pytest.raises(asyncio.CancelledError):
                await task
        assert guard._gate().pending == guard._gate().page_pending == 0
        assert not guard._gate().background_reads.locked()

    asyncio.run(scenario())


def test_bulk_pagination_reserves_interactive_capacity_and_releases_slots(monkeypatch):
    import asyncio
    from app.main import _PublicConcurrencyGuardMiddleware

    monkeypatch.setattr(get_settings(), "api_max_concurrent_requests", 4)
    monkeypatch.setattr(get_settings(), "api_concurrency_wait_seconds", 0.1)

    async def scenario():
        started = asyncio.Event()
        release = asyncio.Event()
        path = "/api/v1/products/chatgpt-plus/offers"

        async def handler(scope, receive, send):
            if scope["path"] == path:
                started.set()
                await release.wait()
            await send({"type": "http.response.start", "status": 200})

        guard = _PublicConcurrencyGuardMiddleware(handler)

        async def request(url, query=b""):
            result = []
            async def send(message):
                if message["type"] == "http.response.start":
                    result.append(message["status"])
            await guard({"type": "http", "path": url, "query_string": query}, None, send)
            return result[0]

        first = asyncio.create_task(request(path))
        await asyncio.wait_for(started.wait(), 1)
        queued = [asyncio.create_task(request(path)) for _ in range(7)]
        await asyncio.sleep(0)
        assert await request(path) == 503
        assert await request("/api/v1/products/background") == 503
        assert await request("/api/v1/products", b"source_platform=kmdian&limit=100") == 503
        assert await request("/api/v1/products/background/groups", b"limit=100") == 503
        assert await request("/api/v1/catalog/sitemap") == 503
        assert await request("/api/v1/catalog/groups") == 200
        first.cancel()
        await asyncio.gather(first, return_exceptions=True)
        release.set()
        assert await asyncio.gather(*queued) == [200] * len(queued)
        assert guard._gate().pending == guard._gate().page_pending == 0
        assert await request(path) == 200

        gate = guard._gate()
        for _ in range(4):
            await gate.sem.acquire()
        async def stalled_send(message):
            if message["type"] == "http.response.start":
                assert message["status"] == 503
                assert not gate.offer_pages.locked()
                assert gate.pending == gate.page_pending == 0
        try:
            await guard({"type": "http", "path": path}, None, stalled_send)
        finally:
            for _ in range(4):
                gate.sem.release()

    asyncio.run(scenario())


def test_parallel_search_offsets_only_share_a_cold_fill_for_identical_filters(monkeypatch):
    import asyncio
    from app.main import _PublicConcurrencyGuardMiddleware

    monkeypatch.setattr(get_settings(), "api_max_concurrent_requests", 24)
    monkeypatch.setattr(get_settings(), "public_read_cache_ttl_seconds", 30)

    async def scenario():
        release = asyncio.Event()
        first = b"q=plus&limit=100&offset=0"
        more = b"offset=100&limit=100&q=plus"
        narrowed = b"limit=30&q=plus&source_platform=16688"
        entered = []
        async def handler(scope, receive, send):
            entered.append(scope["query_string"])
            if entered[-1] == first:
                await release.wait()
        guard = _PublicConcurrencyGuardMiddleware(handler)
        async def request(query):
            await guard({"type": "http", "path": "/api/v1/catalog/groups",
                         "query_string": query}, None, None)
        tasks = [asyncio.create_task(request(query)) for query in (first, more)]
        await asyncio.sleep(0)
        await asyncio.wait_for(request(narrowed), 1)
        assert entered == [first, narrowed]
        release.set()
        await asyncio.gather(*tasks)
        assert entered == [first, narrowed, more]
        assert guard._gate().pending == 0

    asyncio.run(scenario())


def test_description_searches_have_a_separate_budget(monkeypatch):
    import asyncio
    from app.main import _PublicConcurrencyGuardMiddleware
    monkeypatch.setattr(get_settings(), "api_max_concurrent_requests", 24)

    async def scenario():
        release = asyncio.Event()
        entered = []
        async def handler(scope, receive, send):
            entered.append(scope["query_string"])
            if scope["query_string"].startswith(b"q="):
                await release.wait()
        guard = _PublicConcurrencyGuardMiddleware(handler)
        async def request(query):
            await guard({"type": "http", "path": "/api/v1/catalog/groups",
                         "query_string": query}, None, None)
        searches = [asyncio.create_task(request(f"q=term{i}".encode())) for i in range(4)]
        await asyncio.sleep(0)
        await asyncio.wait_for(request(b"source_platform=kmdian"), 1)
        assert entered == [b"q=term0", b"q=term1", b"source_platform=kmdian"]
        release.set()
        await asyncio.gather(*searches)
        assert len(entered) == 5 and not guard._gate().search_reads.locked()

    asyncio.run(scenario())


def test_app_cors_wraps_concurrency_guard_503_responses(monkeypatch):
    """Saturated 503 responses on the real app must still carry CORS headers for web_origin."""
    import asyncio
    from starlette.middleware.cors import CORSMiddleware
    from app.main import _PublicConcurrencyGuardMiddleware, app

    middleware_classes = [mw.cls for mw in app.user_middleware]
    assert middleware_classes.index(CORSMiddleware) < middleware_classes.index(_PublicConcurrencyGuardMiddleware)

    settings = get_settings()
    monkeypatch.setattr(settings, "api_max_concurrent_requests", 1)
    monkeypatch.setattr(settings, "api_concurrency_wait_seconds", 0.05)

    started = asyncio.Event()
    release = asyncio.Event()

    async def slow_inner(scope, receive, send):
        started.set()
        await release.wait()
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b"ok"})

    # Mirror the exact outer -> inner middleware ordering configured on `app`.
    guarded = CORSMiddleware(
        _PublicConcurrencyGuardMiddleware(slow_inner),
        allow_origins=[settings.web_origin],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
        expose_headers=["X-Total-Count"],
    )

    async def send_request(path: str, *, method: str = "GET", extra_headers: list[tuple[bytes, bytes]] | None = None):
        captured: dict[str, object] = {}

        async def receive():
            return {"type": "http.request", "body": b"", "more_body": False}

        async def send(message):
            if message["type"] == "http.response.start":
                captured["status"] = message["status"]
                captured["headers"] = {k.lower(): v for k, v in message.get("headers", [])}

        headers = [(b"origin", settings.web_origin.encode("latin-1"))]
        if extra_headers:
            headers.extend(extra_headers)
        await guarded(
            {
                "type": "http",
                "method": method,
                "path": path,
                "headers": headers,
                "query_string": b"",
            },
            receive,
            send,
        )
        return captured

    async def scenario():
        first = asyncio.create_task(send_request("/api/v1/catalog/groups"))
        await started.wait()

        # CORS preflight succeeds even while public slots are saturated.
        preflight = await send_request(
            "/api/v1/catalog/groups",
            method="OPTIONS",
            extra_headers=[(b"access-control-request-method", b"GET")],
        )
        assert preflight["status"] == 200
        assert preflight["headers"].get(b"access-control-allow-origin") == settings.web_origin.encode("latin-1")

        # Shedding response carries both Retry-After and Access-Control-Allow-Origin.
        shed = await send_request("/api/v1/products/chatgpt-plus")
        assert shed["status"] == 503
        assert shed["headers"].get(b"retry-after") == b"6"
        assert shed["headers"].get(b"access-control-allow-origin") == settings.web_origin.encode("latin-1")
        assert shed["headers"].get(b"access-control-allow-credentials") == b"true"

        release.set()
        first_res = await first
        assert first_res["status"] == 200

    asyncio.run(scenario())


@pytest.mark.parametrize("field", ["in_stock", "updated_within_hours"])
def test_time_filtered_product_card_pages_recheck_availability(monkeypatch, field):
    from app.services import catalog

    with _sqlite_session() as db:
        calls = []
        totals = iter([1, 0])
        def load(*_args, **_kwargs):
            calls.append(1)
            return [], next(totals)
        monkeypatch.setattr(catalog, "_load_product_cards", load)
        opts = dict(sort="price", offset=0, limit=1, snapshot_id=1,
                    filters=catalog.OfferFilters(**{field: True if field == "in_stock" else 3}))
        assert catalog.get_product_card_page(db, **opts)[1] == 1
        assert catalog.get_product_card_page(db, **opts)[1] == 0
        assert len(calls) == 2


def test_public_read_caches_and_slim_raw_product_loading():
    """Catalog/product reads skip raw_json transfer, serve cache hits without SQL, and invalidate."""
    from decimal import Decimal
    from sqlalchemy import event
    from app.models import Offer, Product, RawProduct, Shop
    from app.services.catalog import (
        OfferFilters,
        clear_public_read_caches,
        get_catalog_group_page,
        get_product_card_page,
        get_product_detail,
    )

    db = _sqlite_session()
    now = datetime.now(timezone.utc)
    snap = CatalogSnapshot(source="cache-test", published_at=now)
    shop = Shop(token="shop-cache", name="Cache Shop", source_url="https://example.com/s", platform="ldxp", is_visible=True)
    prod = Product(slug="chatgpt-plus", platform="OpenAI", display_name="ChatGPT Plus", subtitle="", description="", product_type="subscription", is_visible=True)
    db.add_all([snap, shop, prod])
    db.flush()
    raw = RawProduct(
        shop_id=shop.id,
        source_product_key="k1",
        original_name="ChatGPT Plus 月卡",
        original_category="AI",
        source_url="https://example.com/item/1",
        description_text="支持真机兑换说明",
        raw_json={
            "goods_type": "card",
            "market_price": "199.00",
            "description": "<p>支持真机兑换说明</p>",
            "description_images": ["https://img.kmdian.com/pic.jpg"],
        },
        first_seen_at=now,
        last_seen_at=now,
    )
    db.add(raw)
    db.flush()
    offer = Offer(
        raw_product_id=raw.id,
        product_id=prod.id,
        shop_id=shop.id,
        snapshot_id=snap.id,
        price=Decimal("99.00"),
        currency="CNY",
        stock_count=5,
        stock_status="in_stock",
        is_comparable=True,
        delivery_type="finished_account",
        service_period="one_month",
        warranty="covered",
        active=True,
        approved=True,
        source_url="https://example.com/item/1",
        observed_at=now,
    )
    db.add(offer)
    db.commit()

    clear_public_read_caches()
    statements: list[str] = []

    def _record(conn, cursor, statement, parameters, context, executemany):
        statements.append(statement)

    engine = db.get_bind()
    event.listen(engine, "before_cursor_execute", _record)
    try:
        items, total, *_ = get_catalog_group_page(db, offset=0, limit=10, filters=OfferFilters(comparable=True))
        assert total == 1 and len(items) == 1
        rep = items[0].representative
        assert rep.description_available is True
        assert rep.goods_type == "card"
        assert rep.market_price == Decimal("199.00")
        # Full raw_json column must not be selected in list reads (only JSON field extraction).
        assert not any(", raw_products.raw_json," in s or "raw_products.raw_json AS" in s for s in statements)

        # Second call inside TTL must hit memory cache with zero SQL statements.
        statements.clear()
        items2, total2, *_ = get_catalog_group_page(db, offset=0, limit=10, filters=OfferFilters(comparable=True))
        assert total2 == 1 and len(items2) == 1
        assert statements == []

        page = dict(sort="quality", offset=0, limit=10, snapshot_id=snap.id, platform="OpenAI")
        cards, count = get_product_card_page(db, **page)
        assert count == len(cards) == 1 and cards[0].slug == "chatgpt-plus"
        assert all("JOIN raw_products" not in sql for sql in statements)
        statements.clear()
        assert get_product_card_page(db, **page) == (cards, count)
        assert not statements
        assert get_product_card_page(db, **page, filters=OfferFilters(source_platform="16688")) == ([], 0)
        assert statements
        clear_public_read_caches()
        statements.clear()
        assert get_product_card_page(db, **page) == (cards, count)
        assert statements

        detail1 = get_product_detail(db, "chatgpt-plus", filters=OfferFilters(comparable=True))
        assert detail1 is not None and detail1.offer_count == 1
        statements.clear()
        detail2 = get_product_detail(db, "chatgpt-plus", filters=OfferFilters(comparable=True))
        assert detail2 is not None and detail2.offer_count == 1
        assert statements == []

        clear_public_read_caches()
        detail3 = get_product_detail(db, "chatgpt-plus", filters=OfferFilters(comparable=True))
        assert detail3 is not None
        assert len(statements) > 0

        # A concurrent clear() between miss and put() must discard stale backfill.
        from app.services.catalog import get_cached_meta, put_cached_meta

        cached_before, stale_gen = get_cached_meta(db, ("meta-race",))
        assert cached_before is None
        clear_public_read_caches()
        assert put_cached_meta(db, ("meta-race",), {"notice": "stale"}, generation=stale_gen) is False
        cached_after, fresh_gen = get_cached_meta(db, ("meta-race",))
        assert cached_after is None
        assert fresh_gen != stale_gen
        assert put_cached_meta(db, ("meta-race",), {"notice": "fresh"}, generation=fresh_gen) is True
        cached_hit, _ = get_cached_meta(db, ("meta-race",))
        assert cached_hit == {"notice": "fresh"}

        # Search in get_catalog_group_page must scan raw_products once (plus representative hydrate),
        # not three separate times across selected/medians/metrics.
        from app.services.catalog import clear_click_read_caches, get_shop_detail

        clear_public_read_caches()
        statements.clear()
        search_items, search_total, offer_total, *_ = get_catalog_group_page(
            db, offset=0, limit=10, q="真机", filters=OfferFilters(comparable=True)
        )
        assert search_total == 1 and offer_total == 1 and len(search_items) == 1
        assert "真机" in search_items[0].representative.match_snippet
        search_scans = [s for s in statements if "description_text" in s and "LIKE" in s.upper()]
        assert len(search_scans) == 1, f"expected 1 search scan against description_text, got {len(search_scans)}"

        # Shop detail must serve cached reads without SQL and clear on click cache invalidation.
        shop1 = get_shop_detail(db, "shop-cache")
        assert shop1 is not None and shop1.offer_count == 1
        statements.clear()
        shop2 = get_shop_detail(db, "shop-cache")
        assert shop2 is not None and shop2.offer_count == 1
        assert statements == []
        clear_click_read_caches()
        shop3 = get_shop_detail(db, "shop-cache")
        assert shop3 is not None and len(statements) > 0
    finally:
        event.remove(engine, "before_cursor_execute", _record)
