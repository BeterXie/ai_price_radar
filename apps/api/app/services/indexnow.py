"""Notify Bing when the primary site's public sitemap gains a canonical page."""
from __future__ import annotations

import asyncio
from email.utils import parsedate_to_datetime
from html.parser import HTMLParser
import json
import logging
import re
from threading import Event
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


def sitemap_urls(client: httpx.Client) -> set[str]:
    response = client.get(ORIGIN + "/sitemap.xml")
    response.raise_for_status()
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


def _ready(client: httpx.Client, url: str) -> bool:
    try:
        page = client.get(url)
    except httpx.HTTPError:
        return False
    if page.status_code == 429:
        page.raise_for_status()
    if page.status_code != 200 or _noindex(page.headers.get("X-Robots-Tag", "")):
        return False
    meta = _PageMetadata()
    meta.feed(page.text)
    return not meta.blocked and meta.canonical.rstrip("/") == url


def _claim(session_factory, urls: set[str], now: int) -> list[str]:
    # Lock only during state transitions. A restarted worker can pick up a
    # reserved batch after the cooldown, without holding a DB connection for I/O.
    with session_factory.begin() as db:
        row = db.get(SystemSetting, STATE_KEY, with_for_update=True)
        state = json.loads(row.value) if row else {}
        if state.get("pause_until", 0) > now:
            return []
        if "known" not in state:
            state = {"known": sorted(urls), "missing": {}, "pending": {}, "pause_until": 0}
            if row is None:
                db.add(SystemSetting(key=STATE_KEY, value=json.dumps(state)))
            else:
                row.value = json.dumps(state)
            logger.info("IndexNow baseline: %d URLs, no historical submissions", len(urls))
            return []

        known = set(state["known"])
        # A transiently missing sitemap section must not trigger a mass resend.
        missing = {url: state["missing"].get(url, now) for url in known - urls}
        state["missing"] = {url: since for url, since in missing.items() if now - since < RETRY_SECONDS}
        known.intersection_update(urls | state["missing"].keys())
        state["known"] = sorted(known)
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


def sync_indexnow(session_factory, client: httpx.Client, key: str, stop: Event | None = None) -> int:
    with session_factory() as db:
        row = db.get(SystemSetting, STATE_KEY)
        if row and json.loads(row.value)["pause_until"] > time.time():
            return 0
    try:
        return _submit_new(session_factory, client, key, stop or Event())
    except httpx.HTTPStatusError as exc:
        if exc.response.status_code != 429:
            raise
        until = _retry_time(exc.response, int(time.time()))
        with session_factory.begin() as db:
            row = db.get(SystemSetting, STATE_KEY, with_for_update=True)
            state = json.loads(row.value) if row else {}
            state["pause_until"] = max(until, state.get("pause_until", 0))
            if row is None:
                row = SystemSetting(key=STATE_KEY)
                db.add(row)
            row.value = json.dumps(state)
        logger.warning("IndexNow site rate limit; paused until %d", until)
        return 0


def _submit_new(session_factory, client: httpx.Client, key: str, stop: Event) -> int:
    urls = sitemap_urls(client)
    if stop.is_set():
        return 0
    batch = _claim(session_factory, urls, int(time.time()))
    if not batch:
        return 0
    # Use the same key as Web. Neither the key nor Bing response bodies belong in logs.
    check = client.get(KEY_URL)
    if check.status_code == 429:
        check.raise_for_status()
    if check.status_code != 200 or check.text.strip() != key:
        logger.warning("IndexNow ownership file mismatch, retry pending")
        return 0

    ready = []
    for url in batch:
        if stop.is_set():
            return 0
        if _ready(client, url):
            ready.append(url)
    if stop.is_set():
        return 0
    if len(ready) < len(batch):
        logger.warning("IndexNow deferred %d pages awaiting canonical HTML", len(batch) - len(ready))
    response = None
    if ready:
        response = client.post(ENDPOINT, json={
            "host": HOST, "key": key, "keyLocation": KEY_URL, "urlList": ready,
        }, headers={"Content-Type": "application/json; charset=utf-8"})

    now = int(time.time())
    accepted = response is not None and response.status_code in (200, 202)
    with session_factory.begin() as db:
        row = db.get(SystemSetting, STATE_KEY, with_for_update=True)
        state = json.loads(row.value)
        state["pause_until"] = 0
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
                state["pause_until"] = _retry_time(response, now)
            logger.log(logging.INFO if accepted else logging.WARNING,
                       "IndexNow Bing HTTP %d: %s", response.status_code, ready)
        row.value = json.dumps(state)
    return len(ready) if accepted else 0


async def indexnow_loop(session_factory) -> None:
    settings = get_settings()
    key = settings.indexnow_key.get_secret_value().strip()
    if not key or settings.app_env.strip().casefold() != "production" or settings.public_site_url.rstrip("/") != ORIGIN:
        return
    if not re.fullmatch(r"[a-zA-Z0-9-]{8,128}", key):
        logger.warning("IndexNow disabled: invalid ownership key format")
        return

    stop = Event()

    def run():
        with httpx.Client(timeout=10, trust_env=False, follow_redirects=False,
                          headers={"User-Agent": "PriceMemo-IndexNow/1.0"}) as client:
            sync_indexnow(session_factory, client, key, stop)

    while True:
        # Let both the API and Web start before requesting the dynamic sitemap.
        await asyncio.sleep(60)
        try:
            worker = asyncio.create_task(asyncio.to_thread(run))
            try:
                await asyncio.shield(worker)
            except asyncio.CancelledError:
                stop.set()
                await asyncio.gather(worker, return_exceptions=True)
                raise
        except Exception as exc:
            logger.warning("IndexNow sync deferred (%s)", type(exc).__name__)
