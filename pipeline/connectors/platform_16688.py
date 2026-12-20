from __future__ import annotations

import json
import http.client
import random
import re
import ssl
import time
import urllib.parse
from collections import OrderedDict
from collections.abc import Iterable
from pathlib import Path
from typing import Any

from price_radar_http import PinnedHTTPSClient
from price_radar_http.platform_16688 import API_ORIGIN, HOSTS, canonical_url

from .base import SourceFetchError, SourceUnavailableError, validate_record


name = "16688"
SHOP_PATH = re.compile(r"^/shop/([A-Za-z0-9._~-]+)$", re.IGNORECASE)
GOODS_PATH = re.compile(r"^/goods/([A-Za-z0-9._~-]+)$", re.IGNORECASE)
CODE_PATTERN = re.compile(r"[A-Za-z0-9._~-]{1,128}")
CONTROL_CHARACTERS = re.compile(r"[\x00-\x1f\x7f]")
SHOP_DETAIL_PATH = "/shopApi/shop/detail"
GOODS_DETAIL_PATH = "/shopApi/goods/detail"
GOODS_LIST_PATH = "/shopApi/goods/list"
GOODS_CATEGORY_LIST_PATH = "/shopApi/goodsCategory/list"
MAX_RESPONSE_BYTES = 10 * 1024 * 1024
MAX_TOTAL_BYTES = 24 * 1024 * 1024
MAX_TASK_SECONDS = 120
REQUEST_TIMEOUT = 20


class CategoryCache:
    """Names only, owned by a single serial collector. No shop or product state."""

    def __init__(self) -> None:
        self._shops: OrderedDict[str, tuple[float, dict[str, str]]] = OrderedDict()

    def lookup(self, shop_no: str, required: set[str]) -> dict[str, str] | None:
        entry = self._shops.get(shop_no)
        if entry and time.monotonic() < entry[0] and required.issubset(entry[1]):
            return entry[1]
        return None

    def remember(self, shop_no: str, names: dict[str, str]) -> None:
        # Bound both the number of shops and the size of any one entry.
        self._shops.pop(shop_no, None)
        if not names or len(names) > 256 or sum(len(k) + len(v) for k, v in names.items()) > 8192:
            return
        if len(self._shops) >= 1024:
            self._shops.popitem(last=False)
        # Spread revalidation across rounds. Hits never extend the deadline.
        self._shops[shop_no] = (time.monotonic() + random.uniform(3 * 3600, 6 * 3600), names)


def _validate_store_url(value: str) -> tuple[urllib.parse.SplitResult, str | None, str | None]:
    raw = str(value or "")
    if not raw or raw != raw.strip() or CONTROL_CHARACTERS.search(raw) or "#" in raw:
        raise ValueError("16688 source must be a public shop or goods URL")
    try:
        parsed = urllib.parse.urlsplit(canonical_url(PinnedHTTPSClient.normalize_url(raw)))
    except (TypeError, ValueError) as exc:
        raise ValueError("16688 source must be a public HTTPS shop or goods URL") from exc
    host = (parsed.hostname or "").casefold()
    match_shop = SHOP_PATH.fullmatch(parsed.path.rstrip("/"))
    match_goods = GOODS_PATH.fullmatch(parsed.path.rstrip("/"))
    if host not in HOSTS or (match_shop is None and match_goods is None) or parsed.port not in (None, 443) or parsed.query or parsed.fragment:
        raise ValueError("16688 source must be an official /shop/{code} or /goods/{code} URL")
    if match_shop:
        shop_no = urllib.parse.unquote(match_shop.group(1)).strip()
        if CODE_PATTERN.fullmatch(shop_no) is None:
            raise ValueError("16688 shop code is invalid")
        normalized_path = f"/shop/{urllib.parse.quote(shop_no, safe='._~-')}"
        return parsed._replace(path=normalized_path), shop_no, None
    goods_no = urllib.parse.unquote(match_goods.group(1)).strip()
    if CODE_PATTERN.fullmatch(goods_no) is None:
        raise ValueError("16688 goods code is invalid")
    normalized_path = f"/goods/{urllib.parse.quote(goods_no, safe='._~-')}"
    return parsed._replace(path=normalized_path), None, goods_no


def _origin(parsed: urllib.parse.SplitResult) -> str:
    return urllib.parse.urlunsplit(("https", (parsed.hostname or "").casefold(), "", "", ""))


def _post_json(
    client: PinnedHTTPSClient,
    url: str,
    payload: dict[str, Any],
) -> dict[str, Any]:
    try:
        response = client.post_json(url, payload)
    except ssl.SSLCertVerificationError:
        raise
    except (OSError, http.client.HTTPException) as exc:
        raise SourceFetchError(f"16688 API request failed: {exc}") from exc
    if response.status != 200:
        raise SourceFetchError(f"16688 API returned HTTP {response.status}")
    content_type = response.headers.get("content-type", "").casefold()
    if content_type and "json" not in content_type:
        raise ValueError("16688 API must return JSON content")
    try:
        document = json.loads(response.body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError("16688 API returned invalid JSON") from exc
    if not isinstance(document, dict):
        raise ValueError("16688 API response must be an object")
    if document.get("code") != 1:
        message = str(document.get("msg") or document.get("code")).strip()
        if message in {
            "该商户已封禁", "店铺已打烊", "店铺不存在", "商户不存在", "该商户不存在",
            "商户已关闭", "店铺已关闭", "已注销", "商品不存在", "商品已下架",
        } or any(marker in message for marker in ("已封禁", "已打烊", "已关闭", "已注销", "店铺不存在", "商户不存在", "商品不存在", "商品已下架")):
            raise SourceUnavailableError(f"16688 API error: {message}")
        raise ValueError(f"16688 API error: {message}")
    return document


def _shop_token(shop_no: str) -> str:
    return f"16688-{shop_no}"


def _integer(value: Any) -> int | None:
    if isinstance(value, bool) or value in (None, ""):
        return None
    try:
        result = int(value)
    except (TypeError, ValueError):
        return None
    return result if result >= 0 else None


def _stock(item: dict[str, Any]) -> tuple[int | None, str]:
    raw_quantity = item.get("stock_available_quantity")
    count = _integer(raw_quantity)
    source_status = str(item.get("stock_available_status") or "").strip().casefold()
    item_status = item.get("status")
    if (
        item_status in (0, "0", "off", "offline", "disabled", "deleted")
        or item.get("is_sale") in (0, "0", False)
        or item.get("on_sale") in (0, "0", False)
        or item.get("is_deleted") in (1, "1", True)
        or source_status in {"unavailable", "offline", "closed", "off", "disabled", "deleted", "下架", "已下架", "停售"}
    ):
        return 0, "unavailable"
    if source_status in {"out", "sold_out", "empty", "zero", "缺货", "售罄", "已售罄", "无货"} or count == 0 or raw_quantity in (0, "0"):
        return 0, "out_of_stock"
    if count is not None and count > 0:
        return count, "in_stock"
    # On 16688, goods with negative quantity (-1) or active goods without explicit out-of-stock status
    # represent continuous supply / on-demand recharge services (e.g. 官方秒充, 直充) with abundant stock.
    if raw_quantity in (-1, "-1") or (isinstance(raw_quantity, (int, float)) and raw_quantity < 0) or source_status != "out":
        return None, "in_stock"
    return None, source_status or "unknown"


def _record(
    *,
    origin: str,
    shop_no: str,
    shop_name: str,
    item: dict[str, Any],
    category_name: str = "",
) -> dict[str, Any]:
    goods_no = str(item.get("goods_no") or "").strip()
    product_name = str(item.get("name") or "").strip()
    if CODE_PATTERN.fullmatch(goods_no) is None:
        raise ValueError("16688 goods number is missing or invalid")
    if not product_name:
        raise ValueError("16688 goods name is missing")
    stock_count, product_status = _stock(item)
    raw_json = dict(item)
    raw_json["description"] = str(item.get("description") or "")
    raw_json["16688_shop_no"] = shop_no
    return validate_record({
        "token": _shop_token(shop_no),
        "shop_name": shop_name,
        "shop_url": f"{origin}/shop/{urllib.parse.quote(shop_no, safe='._~-')}",
        "shop_status": "success",
        "source_platform": "16688",
        "source_kind": "public_api",
        "product_key": f"16688:{goods_no}",
        "variant_key": goods_no,
        "product_name": product_name,
        "category_name": category_name,
        "product_url": f"{origin}/goods/{urllib.parse.quote(goods_no, safe='._~-')}",
        "listed_price": item.get("price"),
        "currency": "CNY",
        "stock_count": stock_count,
        "product_status": product_status,
        "auto_delivery": None,
        "raw_json": raw_json,
    })


def load_records(
    source: str | Path, *, category_cache: CategoryCache | None = None, verified_token: str = "",
) -> Iterable[dict[str, Any]]:
    parsed, requested_shop_no, requested_goods_no = _validate_store_url(str(source))
    origin = _origin(parsed)
    client = PinnedHTTPSClient(
        max_response_bytes=MAX_RESPONSE_BYTES,
        max_task_bytes=MAX_TOTAL_BYTES,
        max_task_seconds=MAX_TASK_SECONDS,
        request_timeout=REQUEST_TIMEOUT,
        user_agent="AI-Price-Radar-Importer/1",
    )

    if requested_shop_no is None:
        goods_detail = _post_json(
            client,
            f"{API_ORIGIN}{GOODS_DETAIL_PATH}",
            {"goods_no": requested_goods_no},
        )
        goods_data = goods_detail.get("data")
        if not isinstance(goods_data, dict):
            raise ValueError("16688 goods detail is missing")
        requested_shop_no = str(goods_data.get("shop_no") or "").strip()
        if CODE_PATTERN.fullmatch(requested_shop_no) is None:
            raise ValueError("16688 goods detail returned an invalid shop number")

    detail = _post_json(
        client,
        f"{API_ORIGIN}{SHOP_DETAIL_PATH}",
        {"shop_no": requested_shop_no},
    )
    shop = detail.get("data")
    if not isinstance(shop, dict):
        raise ValueError("16688 shop detail is missing")
    shop_no = str(shop.get("shop_no") or requested_shop_no).strip()
    if CODE_PATTERN.fullmatch(shop_no) is None:
        raise ValueError("16688 shop detail returned an invalid shop number")
    shop_name = str(shop.get("name") or shop_no).strip()
    if not shop_name:
        shop_name = shop_no

    listing = _post_json(
        client,
        f"{API_ORIGIN}{GOODS_LIST_PATH}",
        {"shop_no": shop_no, "sort": "default"},
    )
    data = listing.get("data")
    items = data.get("list") if isinstance(data, dict) else None
    if not isinstance(items, list):
        raise ValueError("16688 goods API response is missing a list")

    required = {str(item["goods_category_no"]).strip() for item in items
                if isinstance(item, dict) and item.get("goods_category_no")}
    if verified_token != _shop_token(shop_no):
        category_cache = None
    cached = category_cache.lookup(shop_no, required) if category_cache and required else None
    categories: dict[str, str] = cached or {}
    if required and cached is None:
        category_listing = _post_json(
            client,
            f"{API_ORIGIN}{GOODS_CATEGORY_LIST_PATH}",
            {"shop_no": shop_no},
        )
        category_items = category_listing.get("data")
        if not isinstance(category_items, list):
            raise ValueError("16688 category API response is missing a list")
        for category in category_items:
            if not isinstance(category, dict):
                raise ValueError("16688 category item must be an object")
            category_no = str(category.get("goods_category_no") or "").strip()
            category_name = str(category.get("name") or "").strip()
            if CODE_PATTERN.fullmatch(category_no) is None or not category_name:
                raise ValueError("16688 category number or name is invalid")
            if category_no in categories:
                raise ValueError("16688 category list contains a duplicate category number")
            categories[category_no] = category_name

    seen_goods: set[str] = set()
    for item in items:
        if not isinstance(item, dict):
            raise ValueError("16688 goods item must be an object")
        goods_no = str(item.get("goods_no") or "").strip()
        if goods_no in seen_goods:
            raise ValueError("16688 goods list contains a duplicate goods number")
        seen_goods.add(goods_no)
        yield _record(
            origin=origin,
            shop_no=shop_no,
            shop_name=shop_name,
            item=item,
            category_name=categories.get(str(item.get("goods_category_no") or "").strip(), ""),
        )
    if category_cache is not None and required and cached is None:
        category_cache.remember(shop_no, categories)
