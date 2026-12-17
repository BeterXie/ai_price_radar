import asyncio
from email.utils import formatdate
import json
from threading import Event
from types import SimpleNamespace
from unittest.mock import Mock
from xml.sax.saxutils import escape

import httpx
from pydantic import SecretStr
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.models import SystemSetting
from app.services import indexnow as ix

ORIGIN = ix.ORIGIN
KEY = "check-site-key-123"
BASE = [ORIGIN, ORIGIN + "/products", ORIGIN + "/skills"]
NEW = ORIGIN + "/skills/how-to"
SHOP = ORIGIN + "/shops/catfk%3Ashop"


@pytest.fixture
def site(monkeypatch):
    engine = create_engine("sqlite://")
    SystemSetting.__table__.create(engine)
    db = sessionmaker(bind=engine)
    site = SimpleNamespace(db=db, now=1_800_000_000, urls=BASE.copy(), key=KEY,
                           status=200, posts=[], pages={}, retry_after="", requests=[])
    monkeypatch.setattr(ix, "time", SimpleNamespace(time=lambda: site.now))

    def handle(request):
        url = str(request.url)
        site.requests.append(url)
        if url == getattr(site, "limited", None):
            return httpx.Response(429, headers={"Retry-After": "1800"})
        if url == ORIGIN + "/sitemap.xml":
            entries = "".join(f"<url><loc>{escape(u)}</loc><lastmod>{site.now}</lastmod></url>" for u in site.urls)
            return httpx.Response(200, text=f'<urlset xmlns="{ix.NAMESPACE[1:-1]}">{entries}</urlset>')
        if url == ix.KEY_URL:
            return httpx.Response(200, text=site.key)
        if url == "https://www.bing.com/indexnow":
            assert request.method == "POST"
            assert request.headers["Content-Type"] == "application/json; charset=utf-8"
            site.posts.append(json.loads(request.content))
            if site.status is None:
                raise httpx.ReadTimeout("No response")
            return httpx.Response(site.status, headers={"Retry-After": site.retry_after})
        assert url in site.urls
        return site.pages.get(url, httpx.Response(200, text=f'<link href="{url}" rel="canonical">'))

    def state():
        with db() as session:
            return json.loads(session.get(SystemSetting, ix.STATE_KEY).value)

    def sync(stop=None):
        with httpx.Client(transport=httpx.MockTransport(handle)) as client:
            return ix.sync_indexnow(db, client, KEY, stop)

    site.sync = sync
    site.state = state
    assert sync() == 0
    assert site.requests == [ORIGIN + "/sitemap.xml"]
    yield site
    engine.dispose()


@pytest.mark.parametrize("status", [200, 202])
def test_baseline_new_canonical_urls_once_across_restarts(site, status):
    site.status = status
    site.urls.extend([SHOP, NEW, SHOP, ORIGIN + "/reports/2026-W50"])
    assert site.sync() == 3
    assert site.posts == [{"host": "ai.pricememo.cn", "key": KEY,
                           "keyLocation": ORIGIN + "/indexnow-key.txt",
                           "urlList": sorted({SHOP, NEW, ORIGIN + "/reports/2026-W50"})}]
    state = site.state()
    assert not state["pending"] and KEY not in json.dumps(state)
    assert state["last_submission"]["http_status"] == status
    site.now += 3600
    site.urls.reverse()
    assert site.sync() == 0
    assert len(site.posts) == 1


def test_excludes_non_public_urls_and_filters_before_fetch(site):
    site.urls.extend(["http://ai.pricememo.cn/shop", "https://example.com/guide",
                      ORIGIN + ".other.example/a", ORIGIN + "@example.com/p", ORIGIN + ":5000/article"])
    site.urls.extend(ORIGIN + path for path in (
        "/admin", "/account/profile", "/api/thing", "/offers/3", "/products?q=private", "/skills/a#text",
        "/%61dmin/hidden", "/shops/%2E%2E/admin", "//other.example/path", "/indexnow-key.txt", "/sitemap.xml",
    ))
    assert site.sync() == 0
    assert set(site.requests) == {ORIGIN + "/sitemap.xml"}


def test_defers_bad_pages_without_blocking_valid_ones_or_retaining_withdrawn_urls(site):
    cases = [httpx.Response(200, text=f'<meta name="robots" content="NOINDEX, follow"><link rel="canonical" href="{ORIGIN}/articles/0">'),
             httpx.Response(301, headers={"Location": "https://elsewhere.example"}),
             httpx.Response(503), httpx.Response(404),
             httpx.Response(200, text='<link rel="canonical" href="https://elsewhere.example/">'),
             httpx.Response(200, text="<html>Loading</html>")]
    blocked = {ORIGIN + f"/articles/{i}": item for i, item in enumerate(cases)}
    site.pages.update(blocked)
    site.pages[NEW] = httpx.Response(200, headers={"X-Robots-Tag": "bingbot: noindex"},
                                    text=f'<link rel="canonical" href="{NEW}">')
    site.urls.extend([NEW, SHOP, *blocked])
    assert site.sync() == 1
    assert site.posts[-1]["urlList"] == [SHOP]
    assert set(site.state()["pending"]) == {NEW, *blocked}
    site.now += ix.RETRY_SECONDS
    site.pages.clear()
    site.urls = [*BASE, NEW, SHOP]
    assert site.sync() == 1
    assert site.posts[-1]["urlList"] == [NEW]
    assert not site.state()["pending"]


@pytest.mark.parametrize("status", [400, 403, 422, 500, None])
def test_failures_are_not_acknowledged_and_recover_after_cooldown(site, status):
    site.status = status
    site.urls.append(NEW)
    if status is None:
        with pytest.raises(httpx.ReadTimeout):
            site.sync()
    else:
        assert site.sync() == 0
    assert NEW in site.state()["pending"] and NEW not in site.state()["known"]
    site.now += ix.RETRY_SECONDS - 1
    assert site.sync() == 0 and len(site.posts) == 1
    site.status = 200
    site.now += 1
    assert site.sync() == 1 and not site.state()["pending"]


@pytest.mark.parametrize("as_date", [False, True])
def test_throttle_respects_retry_after_across_workers(site, as_date):
    site.status = 429
    site.retry_after = formatdate(site.now + 1800, usegmt=True) if as_date else "1800"
    site.urls.append(NEW)
    assert site.sync() == 0
    site.now += 1799
    site.urls.append(SHOP)
    assert site.sync() == 0 and len(site.posts) == 1
    site.now += 1
    site.status = 200
    assert site.sync() == 2
    assert set(site.posts[-1]["urlList"]) == {NEW, SHOP}


def test_bad_key_incomplete_sitemap_and_transiently_missing_sections(site, caplog):
    site.urls.append(NEW)
    site.key = "unrelated-key"
    assert site.sync() == 0
    assert not site.posts and KEY not in caplog.text and site.key not in caplog.text
    site.key = KEY
    site.now += ix.RETRY_SECONDS
    site.urls = []
    with pytest.raises(ValueError, match="Incomplete primary sitemap"):
        site.sync()
    assert NEW in site.state()["pending"]
    site.urls = [*BASE, NEW]
    assert site.sync() == 1
    site.urls.remove(NEW)
    site.sync()
    site.now += 60
    site.urls.append(NEW)
    assert site.sync() == 0
    site.urls.remove(NEW)
    site.sync()
    site.now += ix.RETRY_SECONDS
    site.sync()
    site.urls.append(NEW)
    assert site.sync() == 1


def test_batches_are_bounded_and_reservations_expire_after_restart(site):
    site.urls.extend(ORIGIN + f"/products/{n}" for n in range(ix.BATCH_SIZE + 1))
    assert len(ix._claim(site.db, set(site.urls), site.now)) == ix.BATCH_SIZE
    assert site.sync() == 0
    site.now += ix.RETRY_SECONDS
    assert site.sync() == ix.BATCH_SIZE
    assert site.sync() == 1
    assert site.sync() == 0
    assert len({url for post in site.posts for url in post["urlList"]}) == ix.BATCH_SIZE + 1


@pytest.mark.parametrize("env,origin,key", [
    ("development", ORIGIN, KEY), ("production", "https://other.example", KEY),
    ("production", ORIGIN, ""), ("production", ORIGIN, "not a key"),
])
def test_background_loop_never_submits_from_development_or_other_sites(monkeypatch, env, origin, key):
    monkeypatch.setattr(ix, "get_settings", lambda: SimpleNamespace(
        app_env=env, public_site_url=origin, indexnow_key=SecretStr(key)))
    monkeypatch.setattr(ix.asyncio, "sleep", Mock(side_effect=AssertionError("loop should be disabled")))
    asyncio.run(ix.indexnow_loop(None))


@pytest.mark.parametrize("limited", [ORIGIN + "/sitemap.xml", ix.KEY_URL, SHOP])
def test_site_rate_limit_stops_all_requests_including_sitemap(site, limited):
    site.urls.extend([SHOP, NEW])
    site.limited = limited
    assert site.sync() == 0 and site.requests[-1] == limited
    n = len(site.requests)
    site.now += 1799
    site.limited = None
    assert site.sync() == 0 and len(site.requests) == n
    site.now += 1
    assert site.sync() == 2


def test_rejected_batch_retries_urls_separately(site):
    site.status = 422
    site.urls.extend([SHOP, NEW])
    assert site.sync() == 0
    site.now += ix.RETRY_SECONDS
    assert site.sync() == 0
    assert site.posts[-1]["urlList"] == [SHOP]
    site.status = 200
    assert site.sync() == 1
    assert site.posts[-1]["urlList"] == [NEW]
    assert site.state()["separate"] == [SHOP]


def test_briefly_absent_page_keeps_its_cooldown(site):
    site.urls.append(NEW)
    site.pages[NEW] = httpx.Response(503)
    assert site.sync() == 0
    site.pages.clear()
    site.urls.remove(NEW)
    site.now += 60
    assert site.sync() == 0
    site.urls.append(NEW)
    site.now += 60
    assert site.sync() == 0 and site.requests.count(NEW) == 1
    site.now += ix.RETRY_SECONDS - 120
    assert site.sync() == 1


def test_shutdown_during_validation_cancels_remaining_requests(site, monkeypatch):
    site.urls.extend([SHOP, NEW])
    stop = Event()
    ready = Mock(side_effect=lambda client, url: stop.set() or True)
    monkeypatch.setattr(ix, "_ready", ready)
    assert site.sync(stop) == 0
    assert not site.posts and ready.call_count == 1
    assert set(site.state()["pending"]) == {SHOP, NEW}


def test_production_loop_waits_for_worker_to_stop(monkeypatch):
    monkeypatch.setattr(ix, "get_settings", lambda: SimpleNamespace(
        app_env=" Production ", public_site_url=ORIGIN + "/", indexnow_key=SecretStr(KEY)))
    started, stopped = Event(), Event()

    def run(factory, client, key, stop):
        started.set()
        if stop.wait(3):
            stopped.set()

    async def immediate(_):
        pass

    async def shutdown():
        task = asyncio.create_task(ix.indexnow_loop(None))
        assert await asyncio.to_thread(started.wait, 3)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert stopped.is_set()

    monkeypatch.setattr(ix, "sync_indexnow", run)
    monkeypatch.setattr(ix.asyncio, "sleep", immediate)
    asyncio.run(shutdown())
