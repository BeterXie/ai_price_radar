"""Notify Bing when the primary site's public sitemap gains a canonical page."""
from __future__ import annotations

import asyncio
from email.utils import parsedate_to_datetime
from html.parser import HTMLParser
import json
import logging
import re
import time
from urllib.parse import unquote, urlsplit
from xml.etree import ElementTree

import httpx

from ..core.config import get_settings
from ..models import SystemSetting

HOST = "ai.pricememo.cn"
ORIGIN = f"https://{HOST}"
KEY_URL = f"{ORIGIN}/indexnow-key.txt"
ENDPOINT = "https://www.bing.com/indexnow"
STATE_KEY = f"indexnow:{HOST}"
NAMESPACE = "{http://www.sitemaps.org/schemas/sitemap/0.9}"
# Bound page verification traffic on the two-core public site.
BATCH_SIZE = 20
RETRY_SECONDS = 600
logger = logging.getLogger("uvicorn.error")


def _public_url(url: str) -> bool:
    if url in (ORIGIN, ORIGIN + "/"):
        return True
    if not url.startswith(ORIGIN + "/") or not re.fullmatch(r"[A-Za-z0-9._~%:/?=-]+", url):
        return False
    parsed = urlsplit(url)
    path = unquote(parsed.path)
    if "\\" in path or "//" in path or any(part in (".", "..") for part in path.split("/")):
        return False
    if path.split("/")[1] in {"admin", "account", "api", "offers", "data", "sitemap.xml", "indexnow-key.txt"}:
        return False
    return "?" not in url or (path == "/alerts" and parsed.query in {"view=drops", "view=rises", "view=team"})


async def _get(client: httpx.AsyncClient, url: str) -> httpx.Response:
    async with asyncio.timeout(15):
        response = await client.get(url)
        response.raise_for_status()
        return response


async def sitemap_urls(client: httpx.AsyncClient) -> set[str]:
    response = await _get(client, ORIGIN + "/sitemap.xml")
    if response.status_code != 200 or b"<!DOCTYPE" in response.content:
        raise ValueError("Invalid sitemap response")
    root = ElementTree.fromstring(response.content)
    urls = {node.text.strip().removesuffix("/") for node in root.findall(f"{NAMESPACE}url/{NAMESPACE}loc")
            if node.text and _public_url(node.text.strip())}
    if root.tag != NAMESPACE + "urlset" or not {ORIGIN, ORIGIN + "/products", ORIGIN + "/skills"} <= urls:
        raise ValueError("Incomplete primary sitemap")
    return urls


def _noindex(value: str) -> bool:
    return bool(re.search(r"\b(noindex|none)\b", value, re.I))


class _PageMetadata(HTMLParser):
    def __init__(self):
        super().__init__()
        self.canonical = ""
        self.blocked = False

    def handle_starttag(self, tag, attrs):
        attributes = dict(attrs)
        if tag == "link" and (attributes.get("rel") or "").lower() == "canonical":
            self.canonical = attributes.get("href") or ""
        if tag == "meta" and (attributes.get("name") or "").lower() in ("robots", "bingbot"):
            self.blocked |= _noindex(attributes.get("content") or "")


async def _ready(client: httpx.AsyncClient, url: str) -> bool:
    try:
        page = await _get(client, url)
    except httpx.HTTPStatusError as exc:
        if exc.response.status_code == 429:
            raise
        return False
    except (httpx.RequestError, TimeoutError):
        return False
    if page.status_code != 200 or _noindex(page.headers.get("X-Robots-Tag", "")):
        return False
    meta = _PageMetadata()
    meta.feed(page.text)
    return not meta.blocked and meta.canonical.rstrip("/") == url


def _paused(session_factory) -> bool:
    with session_factory() as db:
        row = db.get(SystemSetting, STATE_KEY)
        return bool(row and json.loads(row.value)["pause_until"] > time.time())


def _claim(session_factory, urls: set[str], now: int) -> list[str]:
    # No open transaction during HTTP requests. A reservation expires if the
    # process exits before recording the result.
    with session_factory.begin() as db:
        row = db.get(SystemSetting, STATE_KEY, with_for_update=True)
        state = json.loads(row.value) if row else {}
        if state.get("pause_until", 0) > now:
            return []
        if "known" not in state:
            # The public sitemap may omit reports or return an empty catalog
            # on partial failure. Only initialize from a populated primary site.
            sections = ("shops", "products", "skills", "reports")
            if not all(any(url.startswith(f"{ORIGIN}/{s}/") for url in urls) for s in sections):
                raise ValueError("Incomplete IndexNow baseline")
            if row is None:
                row = SystemSetting(key=STATE_KEY)
                db.add(row)
            row.value = json.dumps({"known": sorted(urls), "pending": {}, "pause_until": 0})
            logger.info("IndexNow baseline: %d URLs, no historical submissions", len(urls))
            return []

        # Keep known URLs through delistings and partial snapshots. Price and
        # stock churn must not repeatedly notify Bing for the same address.
        known = set(state["known"])
        pending = {url: due for url, due in state["pending"].items() if due > now or url in urls}
        for url in sorted(urls - known):
            pending.setdefault(url, 0)
        candidates = [url for url, due in pending.items() if url in urls and due <= now]
        separate = set(state.get("separate", [])) & (urls | pending.keys())
        state["separate"] = sorted(separate)
        # A rejected URL must not keep valid neighbours in a failing batch.
        if candidates and candidates[0] in separate:
            batch = candidates[:1]
        else:
            batch = [url for url in candidates if url not in separate][:BATCH_SIZE]
        if batch:
            state["pause_until"] = now + RETRY_SECONDS
            for url in batch:
                pending.pop(url)
                pending[url] = state["pause_until"]
        state["pending"] = pending
        row.value = json.dumps(state)
        return batch


def _retry_time(response: httpx.Response, now: int) -> int:
    header = response.headers.get("Retry-After", "")
    try:
        retry = now + int(header) if header.isdecimal() else int(parsedate_to_datetime(header).timestamp())
    except (TypeError, ValueError, OverflowError):
        retry = 0
    return max(now + RETRY_SECONDS, retry)


def _record(session_factory, ready: list[str], response: httpx.Response | None, site_pause: int) -> int:
    now = int(time.time())
    accepted = response is not None and response.status_code in (200, 202)
    with session_factory.begin() as db:
        row = db.get(SystemSetting, STATE_KEY, with_for_update=True)
        if row is None:  # Sitemap throttled before the first complete baseline.
            row = SystemSetting(key=STATE_KEY, value="{}")
            db.add(row)
        state = json.loads(row.value)
        state["pause_until"] = site_pause
        if response is not None:
            state["last_submission"] = {"at": now, "http_status": response.status_code, "urls": ready}
            if accepted:
                state["known"] = sorted(set(state["known"]).union(ready))
                state["separate"] = sorted(set(state["separate"]).difference(ready))
                for url in ready:
                    state["pending"].pop(url, None)
            elif response.status_code in (400, 422):
                state["separate"] = sorted(set(state["separate"]).union(ready))
            else:
                state["pause_until"] = max(site_pause, _retry_time(response, now))
            logger.log(logging.INFO if accepted else logging.WARNING,
                       "IndexNow Bing HTTP %d: %s", response.status_code, ready)
        row.value = json.dumps(state)
    return len(ready) if accepted else 0


async def sync_indexnow(session_factory, client: httpx.AsyncClient, key: str) -> int:
    if await asyncio.to_thread(_paused, session_factory):
        return 0
    ready = []
    site_pause = 0
    try:
        urls = await sitemap_urls(client)
        batch = await asyncio.to_thread(_claim, session_factory, urls, int(time.time()))
        if not batch:
            return 0
        check = await _get(client, KEY_URL)
        if check.status_code != 200 or check.text.strip() != key:
            logger.warning("IndexNow ownership file mismatch, retry pending")
            return 0
        for url in batch:
            if await _ready(client, url):
                ready.append(url)
        if len(ready) < len(batch):
            logger.warning("IndexNow deferred %d pages awaiting canonical HTML", len(batch) - len(ready))
    except httpx.HTTPStatusError as exc:
        if exc.response.status_code != 429:
            raise
        # Stop contacting our site, but deliver any already verified pages.
        site_pause = _retry_time(exc.response, int(time.time()))
        logger.warning("IndexNow site rate limit, paused until %d", site_pause)

    if not ready:
        return await asyncio.to_thread(_record, session_factory, [], None, site_pause)
    payload = {"host": HOST, "key": key, "keyLocation": KEY_URL, "urlList": ready}
    async with asyncio.timeout(15):
        # Only the response status and Retry-After are needed. A stalled body
        # after HTTP 200/202 must not turn an acknowledgement into a retry.
        async with client.stream("POST", ENDPOINT, json=payload,
                                 headers={"Content-Type": "application/json; charset=utf-8"}) as response:
            return await asyncio.to_thread(_record, session_factory, ready, response, site_pause)


async def indexnow_loop(session_factory) -> None:
    settings = get_settings()
    key = settings.indexnow_key.get_secret_value().strip()
    if not key or settings.app_env.strip().casefold() != "production" or settings.public_site_url.rstrip("/") != ORIGIN:
        return
    if not re.fullmatch(r"[a-zA-Z0-9-]{8,128}", key):
        logger.warning("IndexNow disabled: invalid ownership key format")
        return

    while True:
        # Let both the API and Web start before requesting the dynamic sitemap.
        await asyncio.sleep(60)
        try:
            async with httpx.AsyncClient(timeout=10, trust_env=False, follow_redirects=False,
                                         headers={"User-Agent": "PriceMemo-IndexNow/1.0"}) as client:
                await sync_indexnow(session_factory, client, key)
        except Exception as exc:
            logger.warning("IndexNow sync deferred (%s)", type(exc).__name__)
