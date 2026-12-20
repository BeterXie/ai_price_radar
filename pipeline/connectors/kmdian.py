from __future__ import annotations

import http.client
import json
import logging
import os
import re
import ssl
import time
import tempfile
from collections.abc import Iterable
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path
from typing import Any
from html.parser import HTMLParser
from html import unescape
from urllib.parse import urlsplit, unquote

from price_radar_http import PinnedHTTPSClient

from .base import SourceFetchError, validate_record


name = "kmdian"
API_URL = "https://www.kmdian.com/api/v1/open/products"
API_KEY_ENV = "KMDIAN_API_KEY"
PAGE_SIZE = 20
MAX_PAGES = 500
MAX_TASK_SECONDS = 1500  # Leave time for publication within the 30-minute host job.
REQUEST_INTERVAL_SECONDS = 1.1  # Below the platform's 60 requests/minute/key limit.
CODE_PATTERN = re.compile(r"[A-Za-z0-9_-]{1,100}")
UNAVAILABLE_DETAIL_CODE_PRODUCT = 30002
UNAVAILABLE_DETAIL_CODE_NOT_FOUND = 10004
UNAVAILABLE_DETAIL_SUBJECTS = ("商家", "店铺", "商品")
UNAVAILABLE_DETAIL_REASONS = ("封禁", "限制", "下架", "不存在", "停用", "关闭", "冻结", "禁用")
ROUTE_ERROR_MARKERS = ("路由", "route", "接口", "endpoint")
RAW_FIELDS = frozenset({
    "shop_name", "shop_url", "shop_code", "goods_no", "title", "product_url",
    "price_cent", "stock", "sales_count", "cover", "updated_at",
})
logger = logging.getLogger(__name__)


def _check_public_content(description: str, category: str, images: list[str], api_key: str) -> None:
    # Import lazily: the isolated Oracle worker imports the connector registry
    # but never runs this main-host, credentialed connector.
    from app.services.catalog import _plain_text
    values = [description, category, _plain_text(description, limit=200_001), _plain_text(category, limit=200_001), *images]
    if any(api_key in value or api_key in unquote(unescape(value)) for value in values):
        raise ValueError("kmdian detail contains the API credential")


def _write_cache(path: Path, data: dict) -> None:
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(mode='w',encoding='utf-8',dir=path.parent,suffix='.tmp',delete=False) as out:
            temporary = Path(out.name)
            json.dump(data,out,ensure_ascii=False)
        temporary.replace(path)
    finally:
        if temporary is not None:temporary.unlink(missing_ok=True)


class _DescriptionImages(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.images: list[str] = []

    def handle_starttag(self, tag, attrs):
        if tag.casefold() != "img" or len(self.images) >= 12:
            return
        src = dict(attrs).get("src") or ""
        if len(src) > 2000:
            return
        try:
            parsed = urlsplit(src)
        except ValueError:
            return
        if (len(src) <= 2000 and parsed.scheme == "https" and parsed.hostname == "img.kmdian.com"
                and parsed.netloc == "img.kmdian.com" and src not in self.images):
            self.images.append(src)


def _is_unavailable_detail_404(response: Any, api_key: str) -> tuple[bool, str]:
    """Identify per-product/per-merchant 404s without masking route or proxy errors."""
    if response.status != 404:
        return False, ""
    try:
        raw_body = response.body.decode("utf-8", errors="replace") if isinstance(response.body, (bytes, bytearray)) else str(response.body)
        document = json.loads(response.body)
    except (UnicodeDecodeError, json.JSONDecodeError, TypeError):
        return False, ""
    if (
        not isinstance(document, dict)
        or type(document.get("code")) is not int
        or document.get("data") is not None
        or not isinstance(document.get("message"), str)
    ):
        return False, ""
    encoded_doc = json.dumps(document, ensure_ascii=False, default=str)
    escaped_key = json.dumps(api_key, ensure_ascii=False)[1:-1]
    if (
        api_key in raw_body
        or api_key in unquote(unescape(raw_body))
        or api_key in encoded_doc
        or escaped_key in encoded_doc
    ):
        raise ValueError("kmdian detail contains the API credential")
    message = document["message"].strip()
    if not message:
        return False, ""
    _check_public_content(message, "", [], api_key)
    code = document["code"]
    lowered = message.casefold()
    if any(marker in lowered for marker in ROUTE_ERROR_MARKERS):
        return False, ""
    if code == UNAVAILABLE_DETAIL_CODE_PRODUCT:
        return True, "product_unavailable"
    if (
        code == UNAVAILABLE_DETAIL_CODE_NOT_FOUND
        and any(subject in message for subject in UNAVAILABLE_DETAIL_SUBJECTS)
        and any(reason in message for reason in UNAVAILABLE_DETAIL_REASONS)
    ):
        return True, "merchant_or_product_unavailable"
    return False, ""


def _enrich_detail(record: dict[str, Any], client: PinnedHTTPSClient, api_key: str) -> bool:
    goods_no = record["variant_key"]
    try:
        # Public storefront API: never forward the privileged platform key.
        response = client.get(f"https://www.kmdian.com/api/v1/products/{goods_no}", accept="application/json")
    except ssl.SSLCertVerificationError:
        raise
    except (OSError, http.client.HTTPException):
        raise SourceFetchError("kmdian product detail request failed") from None
    if response.status != 200:
        unavailable, reason = _is_unavailable_detail_404(response, api_key)
        if unavailable:
            logger.warning("skipping unavailable kmdian product %s (%s)", goods_no, reason)
            return False
        raise SourceFetchError(f"kmdian product detail returned HTTP {response.status}")
    try:
        document = json.loads(response.body)
        data = document["data"]
        product, shop = data["product"], data["shop"]
        if type(document.get("code")) is not int or document["code"] != 0:
            raise ValueError("invalid response code")
        if product["goods_no"] != goods_no or shop["shop_code"] != record["raw_json"]["shop_code"]:
            raise ValueError("mismatched identity")
        if product.get("is_active") is False or product.get("on_sale") is False or shop.get("is_active") is False:
            logger.warning("skipping inactive kmdian product %s", goods_no)
            return False
        description = product.get("description")
        usage = product.get("usage_note")
        category = data.get("category_name")
        description = "" if description is None else description
        usage = "" if usage is None else usage
        category = "" if category is None else category
        if not all(isinstance(value, str) for value in (description, usage, category)):
            raise ValueError("invalid content types")
        if len(description) + len(usage) > 200_000 or api_key in description + usage + category:
            raise ValueError("invalid public content")
    except (KeyError, TypeError, ValueError):
        raise ValueError("kmdian product detail identity or public content is invalid") from None
    description = description + ("\n" + usage if usage else "")
    parser = _DescriptionImages()
    parser.feed(description)
    _check_public_content(description, category, parser.images, api_key)
    record["raw_json"].update(description=description, description_images=parser.images)
    record["category_name"] = category
    return True


def _integer(value: Any, field: str, *, minimum: int = 0) -> int:
    if isinstance(value, bool) or not isinstance(value, (int, str)) or not re.fullmatch(r"\d+", str(value)):
        raise ValueError(f"kmdian {field} must be an integer")
    result = int(value)
    if result < minimum:
        raise ValueError(f"kmdian {field} must be at least {minimum}")
    return result


def _record(item: Any, *, api_key: str) -> dict[str, Any]:
    if not isinstance(item, dict):
        raise ValueError("kmdian product must be an object")
    for field in ("shop_code", "goods_no"):
        if not isinstance(item.get(field), str) or CODE_PATTERN.fullmatch(item[field]) is None:
            raise ValueError(f"kmdian {field} is missing or invalid")
    for field in ("shop_name", "title", "shop_url", "product_url"):
        if not isinstance(item.get(field), str) or not item[field].strip():
            raise ValueError(f"kmdian {field} is missing or invalid")
    for field, kind, identifier in (("shop_url", "shop", item['shop_code']), ("product_url", "item", item['goods_no'])):
        parsed = urlsplit(PinnedHTTPSClient.normalize_url(item[field]))
        if parsed.netloc not in {'kmdian.com','www.kmdian.com'} or parsed.path != f'/{kind}/{identifier}' or parsed.query:
            raise ValueError("kmdian public URL does not match platform identity")
    stock = None if item.get("stock") is None else _integer(item["stock"], "stock")
    price_cent = _integer(item.get("price_cent"), "price_cent")
    encoded_item = json.dumps(item, ensure_ascii=False, default=str)
    if json.dumps(api_key, ensure_ascii=False)[1:-1] in encoded_item:
        raise ValueError("kmdian response contains the API credential")
    for key in ("cover", "updated_at"):
        if item.get(key) is not None and not isinstance(item[key], str):
            raise ValueError(f"kmdian {key} must be a string")
    if item.get("sales_count") is not None:
        _integer(item["sales_count"], "sales_count")
    raw_json = {key: item[key] for key in RAW_FIELDS if key in item}
    return validate_record({
        "token": f"kmdian-{item['shop_code']}",
        "shop_name": item["shop_name"].strip(),
        "shop_url": PinnedHTTPSClient.normalize_url(item["shop_url"]),
        "shop_status": "success",
        "source_platform": name,
        "source_kind": "platform_api",
        "product_key": f"kmdian:{item['goods_no']}",
        "variant_key": item["goods_no"],
        "product_name": item["title"].strip(),
        "product_url": PinnedHTTPSClient.normalize_url(item["product_url"]),
        "listed_price": Decimal(price_cent) / 100,
        "currency": "CNY",
        "stock_count": stock,
        "product_status": "unknown" if stock is None else "in_stock" if stock > 0 else "out_of_stock",
        "auto_delivery": None,
        # Preserve sales_count, cover and source updated_at. The current request,
        # not the last product edit, determines observation freshness.
        "raw_json": raw_json,
    })


def _page(client: PinnedHTTPSClient, api_key: str, page: int) -> dict[str, Any]:
    try:
        response = client.get(
            f"{API_URL}?page={page}&per_page={PAGE_SIZE}",
            accept="application/json",
            headers={"X-Api-Key": api_key},
        )
    except ssl.SSLCertVerificationError:
        raise
    except (OSError, http.client.HTTPException):
        raise SourceFetchError("kmdian API request failed") from None
    if response.status in (401, 403):
        raise ValueError("kmdian API access denied: check KMDIAN_API_KEY and the collector IP whitelist")
    if response.status == 408:
        raise SourceFetchError("kmdian API request timeout (HTTP 408)")
    if response.status == 429:
        raise SourceFetchError("kmdian API rate limit exceeded (60 requests/minute/key)")
    if response.status >= 500:
        raise SourceFetchError(f"kmdian API returned HTTP {response.status}")
    if response.status != 200:
        raise ValueError(f"kmdian API returned HTTP {response.status}")
    try:
        document = json.loads(response.body)
    except (UnicodeDecodeError, json.JSONDecodeError):
        raise ValueError("kmdian API returned invalid JSON") from None
    if not isinstance(document, dict) or type(document.get("code")) is not int or document["code"] != 0:
        # Do not echo upstream error bodies: they may contain credentials.
        raise ValueError("kmdian API reported an unsuccessful response")
    data = document.get("data")
    if not isinstance(data, dict) or not isinstance(data.get("list"), list) or not isinstance(data.get("pagination"), dict):
        raise ValueError("kmdian API response is missing list or pagination")
    return data


def load_records(source: str | Path) -> Iterable[dict[str, Any]]:
    # The credential is only ever sent to this fixed endpoint; no configurable
    # hosts, product requests or pagination links can receive it.
    if str(source) != API_URL:
        raise ValueError(f"kmdian source must be {API_URL}")
    api_key = os.getenv(API_KEY_ENV, "").strip()
    if not api_key:
        raise ValueError("KMDIAN_API_KEY is required (app_id.secret)")
    if not api_key.isascii() or any(ord(ch) < 33 or ord(ch) == 127 for ch in api_key) or "." not in api_key:
        raise ValueError("KMDIAN_API_KEY must contain a valid app_id.secret")
    client = PinnedHTTPSClient(
        max_response_bytes=5 * 1024 * 1024,
        max_task_bytes=50 * 1024 * 1024,
        max_task_seconds=MAX_TASK_SECONDS,
        request_timeout=20,
        user_agent="AI-Price-Radar-Importer/1",
    )
    next_request_at = time.monotonic()
    deadline = next_request_at + MAX_TASK_SECONDS

    def read_pass() -> tuple[list[dict[str, Any]], int]:
        nonlocal next_request_at
        seen: set[tuple[str, str]] = set()
        expected_pagination: tuple[int, int, int] | None = None
        records: list[dict[str, Any]] = []
        for page in range(1, MAX_PAGES + 1):
            delay = next_request_at - time.monotonic()
            if delay > 0:
                time.sleep(delay)
            next_request_at = time.monotonic() + REQUEST_INTERVAL_SECONDS
            data = _page(client, api_key, page)
            observed_at = datetime.now(timezone.utc)
            pagination = data["pagination"]
            current_page = _integer(pagination.get("page"), "pagination.page", minimum=1)
            per_page = _integer(pagination.get("per_page"), "pagination.per_page", minimum=1)
            total = _integer(pagination.get("total"), "pagination.total")
            last_page = _integer(pagination.get("last_page"), "pagination.last_page")
            if current_page != page or per_page > PAGE_SIZE or last_page > MAX_PAGES:
                raise ValueError("kmdian API returned invalid pagination or exceeded the page limit")
            expected_last_page = (total + per_page - 1) // per_page
            if last_page != expected_last_page and not (total == 0 and last_page == 1):
                raise ValueError("kmdian API pagination does not match its total")
            signature = (per_page, total, last_page)
            if expected_pagination is not None and signature != expected_pagination:
                raise ValueError("kmdian catalog changed during pagination; retry the complete import")
            expected_pagination = signature
            expected_count = min(per_page, max(0, total - (page - 1) * per_page))
            if len(data["list"]) != expected_count:
                raise ValueError("kmdian API returned an incomplete page")
            for item in data["list"]:
                record = _record(item, api_key=api_key)
                identity = (record["token"], record["product_key"])
                if identity in seen:
                    raise ValueError("kmdian API repeated a product during pagination")
                seen.add(identity)
                record["observed_at"] = observed_at
                records.append(record)
            if page >= last_page:
                return records, page
        raise ValueError("kmdian API exceeded the page limit")

    first_pass, first_pages = read_pass()
    # The API exposes no snapshot/version token. For a multi-page response,
    # read it twice and only permit stale-offer pruning when the complete
    # product identity set agrees across both passes.
    if first_pages == 1:
        records = first_pass
    else:
        first_ids = {(row["token"], row["product_key"]) for row in first_pass}
        del first_pass
        records, _second_pages = read_pass()
        second_ids = {(row["token"], row["product_key"]) for row in records}
        if first_ids != second_ids:
            raise ValueError("kmdian catalog changed during pagination; retry the complete import")
    detail_ttl_seconds = max(300, int(os.getenv("KMDIAN_DETAIL_TTL_SECONDS", "3600")))
    resume_ttl_seconds = max(detail_ttl_seconds, int(os.getenv("KMDIAN_DETAIL_RESUME_TTL_SECONDS", str(24 * 3600))))
    cache_root = os.getenv('KMDIAN_DETAIL_CACHE_DIR','').strip()
    if not cache_root and os.getenv('COLLECTOR_RESULTS_DIR','').strip():
        cache_root = str(Path(os.environ['COLLECTOR_RESULTS_DIR'])/'kmdian-details')
    cache_dir = Path(cache_root) if cache_root else None
    completed_at = 0.0
    if cache_dir:
        try:
            cache_dir.mkdir(parents=True,exist_ok=True)
            if not os.access(cache_dir,os.W_OK):raise PermissionError('cache is not writable')
            marker = cache_dir/'completed'
            if marker.is_file():
                try:completed_at=float(marker.read_text())
                except (ValueError,OSError):pass
            active_files = {r['variant_key']+'.json' for r in records}
            for old in cache_dir.glob('*.json'):
                try:
                    if old.name not in active_files or time.time()-old.stat().st_mtime > resume_ttl_seconds:old.unlink()
                except FileNotFoundError:pass
        except OSError:
            logger.warning('KMDian detail cache unavailable; collection continues within its task budget')
            cache_dir = None
    yielded = 0
    skipped_unavailable = 0
    for index, record in enumerate(records):
        # The existing private result volume lets a later job resume verified
        # detail work when a large catalog reaches the bounded task deadline.
        # Normal completed runs re-check detail liveness (404/ban/delist) every
        # detail_ttl_seconds (default 1h) instead of masking 404s for 6h-7d.
        cache_file = cache_dir / (record['variant_key']+'.json') if cache_dir else None
        signature = [record['variant_key'],record['raw_json']['shop_code'],record['raw_json'].get('updated_at')]
        if cache_file:
            try:
                if not cache_file.is_file() or cache_file.stat().st_size > 1024*1024:
                    raise ValueError('no usable cached detail')
                cached = json.loads(cache_file.read_text(encoding='utf-8'))
                raw = cached['raw_json']
                if not isinstance(raw, dict):
                    raise ValueError('invalid cached detail')
                age = time.time()-cached['saved_at']
                within_normal_ttl = age < detail_ttl_seconds
                within_unfinished_resume = cached['saved_at'] > completed_at and age < resume_ttl_seconds
                if (cached['identity']==signature and (within_normal_ttl or within_unfinished_resume)
                        and isinstance(raw.get('description'),str) and isinstance(raw.get('description_images'),list)
                        and all(isinstance(item,str) for item in raw['description_images']) and isinstance(cached.get('category_name'),str)):
                    _check_public_content(raw['description'], cached['category_name'], raw['description_images'], api_key)
                    record['raw_json'].update({k:raw[k] for k in ('description','description_images')})
                    record['category_name']=cached['category_name']
                    if not within_normal_ttl and isinstance(cached.get('saved_observed_at'), str):
                        try:
                            cached_obs = datetime.fromisoformat(cached['saved_observed_at'])
                            if cached_obs.tzinfo is None:
                                cached_obs = cached_obs.replace(tzinfo=timezone.utc)
                            if cached_obs < record['observed_at']:
                                record['observed_at'] = cached_obs
                        except ValueError:
                            pass
                    yielded += 1
                    yield record
                    records[index] = None
                    continue
            except (OSError,ValueError,KeyError,TypeError):
                pass
        if time.monotonic() + 22 >= deadline:
            raise SourceFetchError('kmdian detail budget reached' + ('; verified details retained for the next job' if cache_dir else '; configure a private KMDIAN_DETAIL_CACHE_DIR to resume'))
        delay = next_request_at - time.monotonic()
        if delay > 0:
            time.sleep(delay)
        next_request_at = time.monotonic() + REQUEST_INTERVAL_SECONDS
        # Independent per-product bounds prevent detail traffic from exhausting
        # the credentialed list client's cumulative byte/time budget.
        detail_client = PinnedHTTPSClient(max_response_bytes=1024*1024,max_task_bytes=1024*1024,
            max_task_seconds=20,request_timeout=20,user_agent='AI-Price-Radar-Importer/1')
        if not _enrich_detail(record, detail_client, api_key):
            skipped_unavailable += 1
            if cache_file:
                try:
                    cache_file.unlink(missing_ok=True)
                except OSError:
                    pass
            records[index] = None
            continue
        if cache_file:
            try:
                _write_cache(cache_file,{'identity':signature,'saved_at':time.time(),'saved_observed_at':record['observed_at'].isoformat(),'category_name':record['category_name'],
                    'raw_json':{k:record['raw_json'][k] for k in ('description','description_images')}})
            except OSError:
                logger.warning('KMDian detail cache write failed; collection continues within its task budget')
                cache_dir = None
        yielded += 1
        yield record
        records[index] = None
    if skipped_unavailable and yielded == 0:
        raise SourceFetchError("all kmdian product details returned unavailable; aborting to preserve catalog")
    if cache_dir:
        try:(cache_dir/'completed').write_text(str(time.time()))
        except OSError:logger.warning('KMDian detail cache completion marker could not be written')
