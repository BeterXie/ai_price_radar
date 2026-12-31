from __future__ import annotations

import asyncio
import logging
import threading
import weakref
from contextlib import AsyncExitStack, asynccontextmanager, suppress

import anyio
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.exception_handlers import request_validation_exception_handler
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from starlette.datastructures import QueryParams

from .core.config import get_settings
from .core.runtime_safety import validate_api_runtime_settings
from .database import Base, engine
from .routers import admin, auth, collectors, discovery, feature_notice, home_banners, internal, public, public_feed, sites, user
from .seed import seed

settings = get_settings()
VERSION = "3.9.196"
PRIVACY_CLEANUP_INTERVAL_SECONDS = 24 * 60 * 60
logger = logging.getLogger(__name__)


async def _privacy_cleanup_loop(session_factory) -> None:
    while True:
        await asyncio.sleep(PRIVACY_CLEANUP_INTERVAL_SECONDS)

        def run_cleanup() -> None:
            from .services.privacy import cleanup_privacy_data

            with session_factory() as db:
                cleanup_privacy_data(db)

        try:
            await asyncio.to_thread(run_cleanup)
        except Exception:
            logger.exception("Periodic privacy cleanup failed")


@asynccontextmanager
async def lifespan(_: FastAPI):
    # Ensure AnyIO always has substantial spare worker threads above
    # api_max_concurrent_requests so DB session teardown (db.close()) never
    # stalls behind queued incoming requests.
    limiter = anyio.to_thread.current_default_thread_limiter()
    limiter.total_tokens = max(int(limiter.total_tokens), int(settings.api_worker_threads))
    validate_api_runtime_settings(settings)
    Base.metadata.create_all(bind=engine)
    from .services.db_migration import ensure_db_schema
    ensure_db_schema(engine)
    from .database import SessionLocal
    from .services.auth import migrate_legacy_session_tokens
    from .services.credential_crypto import migrate_bot_credentials
    from .services.privacy import cleanup_privacy_data

    if settings.seed_demo_data:
        seed()
    else:
        from .services.community_skills import seed_default_community_skills
        with SessionLocal() as db:
            seed_default_community_skills(db)

    with SessionLocal() as db:
        from .services.account_plans import ensure_account_plans
        ensure_account_plans(db)
        db.commit()
        migrate_legacy_session_tokens(db)
        migrate_bot_credentials(db)
        cleanup_privacy_data(db)

    privacy_cleanup_task = asyncio.create_task(_privacy_cleanup_loop(SessionLocal))
    from .services.relay_monitor import relay_monitor_loop
    relay_monitor_task = asyncio.create_task(relay_monitor_loop(SessionLocal))
    from .services.relay_pelican import relay_pelican_loop
    pelican_stop_event = threading.Event()
    relay_pelican_task = asyncio.create_task(relay_pelican_loop(SessionLocal, pelican_stop_event))
    from .services.relay_models import relay_model_sync_loop
    relay_model_task = asyncio.create_task(relay_model_sync_loop(SessionLocal))
    from .services.relay_snapshot import relay_snapshot_loop
    relay_snapshot_task = asyncio.create_task(relay_snapshot_loop(SessionLocal))
    from .services.catalog_snapshot import catalog_snapshot_loop
    catalog_snapshot_task = asyncio.create_task(catalog_snapshot_loop(SessionLocal))
    from .services.skill_publication import publication_loop
    publication_task = asyncio.create_task(publication_loop(SessionLocal))
    from .services.indexnow import indexnow_loop
    indexnow_task = asyncio.create_task(indexnow_loop(SessionLocal))
    from .services.classification_arbiter import classification_arbiter_loop
    classification_arbiter_task = asyncio.create_task(classification_arbiter_loop(SessionLocal))
    from .services.offer_probe import hot_probe_scheduler_loop
    hot_probe_task = asyncio.create_task(hot_probe_scheduler_loop(SessionLocal))

    try:
        from extensions.bots.qq_gateway import qq_gateway_service

        qq_gateway_service.start()
        print(">>> [FastAPI Lifespan] QQ Gateway service started <<<", flush=True)
    except Exception as exc:
        print(f">>> [FastAPI Lifespan] QQ Gateway service failed: {exc} <<<", flush=True)

    try:
        yield
    finally:
        pelican_stop_event.set()
        privacy_cleanup_task.cancel()
        hot_probe_task.cancel()
        classification_arbiter_task.cancel()
        indexnow_task.cancel()
        publication_task.cancel()
        with suppress(asyncio.CancelledError):
            await hot_probe_task
        with suppress(asyncio.CancelledError):
            await classification_arbiter_task
        with suppress(asyncio.CancelledError):
            await indexnow_task
        with suppress(asyncio.CancelledError):
            await publication_task
        relay_monitor_task.cancel()
        relay_pelican_task.cancel()
        relay_model_task.cancel()
        relay_snapshot_task.cancel()
        catalog_snapshot_task.cancel()
        with suppress(asyncio.CancelledError):
            await privacy_cleanup_task
        with suppress(asyncio.CancelledError):
            await relay_monitor_task
        with suppress(asyncio.CancelledError):
            await relay_pelican_task
        with suppress(asyncio.CancelledError):
            await relay_model_task
        with suppress(asyncio.CancelledError):
            await relay_snapshot_task
        with suppress(asyncio.CancelledError):
            await catalog_snapshot_task
        try:
            from extensions.bots.qq_gateway import qq_gateway_service

            await qq_gateway_service.stop()
        except Exception:
            pass



app = FastAPI(
    title=settings.app_name,
    version=VERSION,
    lifespan=lifespan,
    docs_url="/docs" if settings.api_docs_enabled else None,
    redoc_url=None,
    openapi_url="/openapi.json" if settings.api_docs_enabled else None,
)
app.include_router(public.router)
app.include_router(public_feed.router)
app.include_router(auth.router)
app.include_router(user.router)
app.include_router(admin.router)
app.include_router(home_banners.router)
app.include_router(home_banners.admin_router)
app.include_router(feature_notice.router)
app.include_router(feature_notice.admin_router)
app.include_router(sites.router)
app.include_router(sites.admin_router)
app.include_router(internal.router)
app.include_router(collectors.router)
app.include_router(internal.detector_router)
app.include_router(internal.offer_probe_router)
app.include_router(discovery.router)
app.include_router(discovery.runs_router)
_UNGATED_PREFIXES = ("/health", "/api/v1/internal/", "/api/v1/admin/", "/api/v1/collectors/")


class _LoopConcurrencyGate:
    __slots__ = ("sem", "max_pending", "pending", "offer_pages", "max_page_pending", "page_pending",
                 "aggregates", "background_reads", "search_reads", "cold_reads", "shop_reads", "history_reads", "bulk_groups")

    def __init__(self, limit: int) -> None:
        self.sem = asyncio.Semaphore(limit)
        # Allow up to `limit` active + `2 * limit` queued public requests before
        # immediately shedding excess load, keeping uvicorn open for /health and
        # internal/admin/collector control paths.
        self.max_pending = limit * 3
        self.pending = 0
        # Share the pending cap across bulk pages and background summaries.
        # No combination of them can consume the whole public queue.
        self.offer_pages = asyncio.Semaphore(max(1, limit // 4))
        self.max_page_pending = limit * 2
        self.page_pending = 0
        # A burst of different cold summaries can saturate a two-core database.
        # A single-request configuration necessarily serializes all reads.
        aggregate_slots = min(limit, max(2, limit // 6))
        self.aggregates = asyncio.Semaphore(aggregate_slots)
        # Product crawls and exports must leave a slot for a search or source switch.
        self.background_reads = asyncio.Semaphore(max(1, aggregate_slots - 1))
        # A description search can scan many long texts. Keep those scans
        # from occupying all slots needed by ordinary source and page reads.
        self.search_reads = asyncio.Semaphore(max(1, aggregate_slots // 2))
        self.shop_reads = asyncio.Semaphore(max(1, limit // 6))
        self.history_reads = asyncio.Semaphore(max(1, limit // 12))
        self.bulk_groups = asyncio.Semaphore(max(1, limit // 12))
        self.cold_reads: weakref.WeakValueDictionary[tuple, asyncio.Lock] = weakref.WeakValueDictionary()


class _PublicConcurrencyGuardMiddleware:
    """Cap concurrent and queued public requests asynchronously on the event loop.

    Requests beyond the active budget wait as coroutines (0 OS threads, 0 DB
    connections) up to a bounded queue cap and fail fast with HTTP 503 instead
    of exhausting AnyIO worker threads and starving ``get_db()`` teardown into
    an ``idle in transaction`` livelock.
    """

    def __init__(self, app):
        self.app = app
        self._gates: weakref.WeakKeyDictionary[asyncio.AbstractEventLoop, _LoopConcurrencyGate] = (
            weakref.WeakKeyDictionary()
        )

    def _gate(self) -> _LoopConcurrencyGate:
        loop = asyncio.get_running_loop()
        gate = self._gates.get(loop)
        if gate is None:
            limit = max(1, int(get_settings().api_max_concurrent_requests))
            gate = _LoopConcurrencyGate(limit)
            self._gates[loop] = gate
        return gate

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        path = scope.get("path", "")
        if path == "/health" or path.startswith(_UNGATED_PREFIXES):
            await self.app(scope, receive, send)
            return
        gate = self._gate()
        raw_page = path.startswith("/api/v1/products/") and path.rstrip("/").endswith("/offers")
        route = path.rstrip("/")
        shop = route.startswith("/api/v1/shops/") and route.count("/") == 4 and route not in (
            "/api/v1/shops/cards", "/api/v1/shops/tokens",
        )
        history = route.startswith("/api/v1/products/") and route.count("/") == 5 and route.endswith("/history")
        if history and get_settings().catalog_snapshot_dir:
            # File reads must remain available when database reads are queued.
            await self.app(scope, receive, send)
            return
        query = scope.get("query_string", b"")
        groups = route == "/api/v1/catalog/groups"
        product_groups = route.startswith("/api/v1/products/") and route.count("/") == 5 and route.endswith("/groups")
        product = route == "/api/v1/products" or (route.startswith("/api/v1/products/") and route.count("/") == 4)
        background_route = route in ("/api/v1/catalog/sitemap", "/api/v1/meta", "/api/v1/watch.atom")
        summary = groups or product_groups or product or background_route
        params = QueryParams(query) if summary or history else QueryParams()
        bulk_groups = (groups or product_groups) and params.get("limit") == "100"
        large_page = raw_page or bulk_groups or (route == "/api/v1/products" and params.get("limit") == "100")
        background = background_route or bulk_groups or (
            product and not (params.get("q") or params.get("source_platform"))
        )
        limited_queue = large_page or background
        if gate.pending < gate.max_pending and (not limited_queue or gate.page_pending < gate.max_page_pending):
            gate.pending += 1
            if limited_queue:
                gate.page_pending += 1
            try:
                async with AsyncExitStack() as slots:
                    try:
                        async with asyncio.timeout(float(get_settings().api_concurrency_wait_seconds)):
                            # Wait before reserving a shared slot or a DB connection.
                            if raw_page:
                                await slots.enter_async_context(gate.offer_pages)
                            if history:
                                if get_settings().price_trend_cache_ttl_seconds > 0:
                                    key = (route, params.get("source_platform", ""))
                                    lock = gate.cold_reads.setdefault(key, asyncio.Lock())
                                    await slots.enter_async_context(lock)
                                await slots.enter_async_context(gate.history_reads)
                            if shop:
                                await slots.enter_async_context(gate.shop_reads)
                            if summary:
                                # Wait outside the thread and connection pools. A follower
                                # resolves its own current snapshot and reads the populated
                                # cache, never a response from a different transaction.
                                if get_settings().public_read_cache_ttl_seconds > 0 and not product_groups and route != "/api/v1/watch.atom":
                                    key: tuple = (route, query)
                                    sort = params.get("sort", "")
                                    search_pages = groups and params.get("q") and sort in ("", "default", "relevance")
                                    bulk_pages = (
                                        bulk_groups and (params.get("in_stock") == "true" or params.get("product"))
                                        and sort in ("", "default") and not (params.get("q") or params.get("exclude"))
                                    )
                                    if (search_pages or bulk_pages) and not params.get("updated_within_hours"):
                                        # Pages share a ranking. Serialize cold fills before
                                        # taking the aggregate or DB budgets.
                                        key = (route, tuple(sorted((k, v) for k, v in params.items() if k != "offset")))
                                    lock = gate.cold_reads.setdefault(key, asyncio.Lock())
                                    await slots.enter_async_context(lock)
                                if bulk_groups:
                                    await slots.enter_async_context(gate.bulk_groups)
                                if params.get("q") or params.get("exclude"):
                                    await slots.enter_async_context(gate.search_reads)
                                if background:
                                    await slots.enter_async_context(gate.background_reads)
                                await slots.enter_async_context(gate.aggregates)
                            await slots.enter_async_context(gate.sem)
                    except TimeoutError:
                        pass  # Release both budgets before sending a potentially slow 503.
                    else:
                        await self.app(scope, receive, send)
                        return
            finally:
                if limited_queue:
                    gate.page_pending -= 1
                gate.pending -= 1
        response = JSONResponse(
            status_code=503,
            content={"detail": "Service temporarily busy, please retry shortly."},
            headers={"Retry-After": "6"},
        )
        await response(scope, receive, send)


# Starlette executes middleware added last as outermost; register CORS last so
# 503 overload responses and preflight OPTIONS requests still receive CORS headers.
app.add_middleware(_PublicConcurrencyGuardMiddleware)
discovery.register_discovery_payload_guard(app)
app.add_middleware(
    CORSMiddleware,
    allow_origins=[settings.web_origin],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["X-Total-Count"],
)


@app.exception_handler(RequestValidationError)
async def validation_error(request: Request, exc: RequestValidationError):
    if request.url.path == "/api/v1/relay-requests" or request.url.path.startswith((
        "/api/v1/admin/relays",
        "/api/v1/admin/bot-ai",
        "/api/v1/user/2fa",
        "/api/v1/user/relays",
    )):
        # Pydantic includes raw input in errors, including secrets on model/container-level errors.
        return JSONResponse(status_code=422, content={"detail": [
            {key: error[key] for key in ("loc", "msg", "type") if key in error}
            for error in exc.errors()
        ]})
    return await request_validation_exception_handler(request, exc)


@app.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok", "version": VERSION}
