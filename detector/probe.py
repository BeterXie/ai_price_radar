from __future__ import annotations

import hashlib
import json
import re
import urllib.parse
from dataclasses import dataclass
from html.parser import HTMLParser
from typing import Any

from price_radar_http import PinnedHTTPSClient, PinnedResponse as ProbeResponse
from price_radar_http.platform_16688 import API_ORIGIN as PLATFORM_16688_API_ORIGIN, HOSTS as PLATFORM_16688_HOSTS, canonical_url as canonical_16688_url
from sitemap import product_links, product_page_urls, sitemap_locations
from storefront_catalog import is_storefront_catalog, normalize_storefront_catalog, storefront_name


MAX_RESPONSE_BYTES = 1024 * 1024
MAX_TASK_BYTES = 2 * 1024 * 1024
MAX_TASK_SECONDS = 15.0
LDXP_HOSTS = {"pay.ldxp.cn", "www.ldxp.cn", "ldxp.cn", "wzyp.cn", "www.wzyp.cn"}
CATFK_HOSTS = {"catfk.com"}
LDXP_PATH = re.compile(r"/shop/([A-Za-z0-9._~-]+)", re.IGNORECASE)
LDXP_ITEM_PATH = re.compile(r"/item/([A-Za-z0-9._~-]+)", re.IGNORECASE)
LDXP_CODE = re.compile(r"[A-Za-z0-9._~-]{1,128}")
PLATFORM_16688_PATH = re.compile(r"/shop/([A-Za-z0-9._~-]+)", re.IGNORECASE)
PLATFORM_16688_GOODS_PATH = re.compile(r"/goods/([A-Za-z0-9._~-]+)", re.IGNORECASE)
PLATFORM_16688_CODE = re.compile(r"[A-Za-z0-9._~-]{1,128}")


@dataclass(frozen=True, slots=True)
class ProbeResult:
    detected_platform: str
    source_url: str
    source_key: str
    shop_name: str = ""
    product_count: int = 0


class _JsonLdParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self._capturing = False
        self._chunks: list[str] = []
        self.documents: list[Any] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attributes = {name.casefold(): str(value or "").casefold() for name, value in attrs}
        if tag.casefold() == "script" and attributes.get("type", "").split(";", 1)[0].strip() == "application/ld+json":
            self._capturing = True
            self._chunks = []

    def handle_data(self, data: str) -> None:
        if self._capturing:
            self._chunks.append(data)

    def handle_endtag(self, tag: str) -> None:
        if tag.casefold() != "script" or not self._capturing:
            return
        self._capturing = False
        try:
            self.documents.append(json.loads("".join(self._chunks)))
        except (TypeError, ValueError, json.JSONDecodeError):
            pass
        self._chunks = []

def _json(response: ProbeResponse) -> Any:
    if response.status != 200:
        raise ValueError(f"source returned HTTP {response.status}")
    content_type = response.headers.get("content-type", "").casefold()
    if content_type and "json" not in content_type:
        raise ValueError("source did not return JSON")
    return json.loads(response.body.decode("utf-8"))


def _localized(value: Any) -> str:
    if isinstance(value, str):
        return value.strip()
    if not isinstance(value, dict):
        return ""
    for key in ("zh-CN", "zh-TW", "en-US", "en", *sorted(str(item) for item in value)):
        text = str(value.get(key) or "").strip()
        if text:
            return text
    return ""


def schema_service_products(value: dict[str, Any]) -> list[dict[str, Any]]:
    def has_type(node: dict[str, Any], expected: str) -> bool:
        types = node.get("@type")
        types = types if isinstance(types, list) else [types]
        return any(str(item).rstrip("/").rsplit("/", 1)[-1].casefold() == expected for item in types)

    if not has_type(value, "service"):
        return []
    entries = value.get("offers") or value.get("hasOfferCatalog")
    entries = entries if isinstance(entries, list) else [entries]
    products: list[dict[str, Any]] = []
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        offers = entry.get("itemListElement") if has_type(entry, "offercatalog") else [entry]
        offers = offers if isinstance(offers, list) else [offers]
        for offer in offers:
            if isinstance(offer, dict) and has_type(offer, "offer") and isinstance(offer.get("name"), str) and offer["name"].strip():
                products.append({**value, "name": offer["name"], "url": offer.get("url") or value.get("url"), "offers": offer})
    return products


def _schema_product_count(body: bytes) -> int:
    parser = _JsonLdParser()
    parser.feed(body.decode("utf-8", errors="replace"))

    def walk(value: Any):
        if isinstance(value, list):
            for item in value:
                yield from walk(item)
        elif isinstance(value, dict):
            raw_types = value.get("@type")
            types = raw_types if isinstance(raw_types, list) else [raw_types]
            if any(str(item).casefold() == "product" for item in types):
                yield value
            yield from schema_service_products(value)
            for child in value.values():
                if isinstance(child, (dict, list)):
                    yield from walk(child)

    return sum(1 for document in parser.documents for _ in walk(document))


def _schema_from_sitemap(
    origin: str,
    client: PinnedHTTPSClient,
    *,
    entry_url: str | None = None,
    preloaded: ProbeResponse | None = None,
) -> tuple[str, int] | None:
    try:
        if entry_url is not None:
            response = preloaded or client.get(entry_url, accept="application/xml,text/xml")
            sitemap_locations(response.body)
        page_urls = product_page_urls(
            entry_url or f"{origin}/sitemap.xml",
            origin,
            client,
            preloaded=response if entry_url is not None else None,
        )
    except (OSError, TimeoutError, ValueError):
        return None
    for page_url in page_urls:
        try:
            response = client.get(page_url, accept="text/html,application/xhtml+xml")
        except (OSError, TimeoutError, ValueError):
            continue
        if response.status == 200 and (count := _schema_product_count(response.body)):
            return page_url, count
    return None


def _probe_16688(
    parsed: urllib.parse.SplitResult,
    requested_shop_no: str,
    client: PinnedHTTPSClient,
) -> ProbeResult:
    if not PLATFORM_16688_CODE.fullmatch(requested_shop_no):
        raise ValueError("16688 shop code is invalid")
    host = (parsed.hostname or "").casefold()
    origin = urllib.parse.urlunsplit(("https", host, "", "", ""))
    detail = _json(client.post_json(
        f"{PLATFORM_16688_API_ORIGIN}/shopApi/shop/detail",
        {"shop_no": requested_shop_no},
    ))
    if not isinstance(detail, dict) or detail.get("code") != 1 or not isinstance(detail.get("data"), dict):
        raise ValueError("source is not a valid 16688 shop")
    shop = detail["data"]
    shop_no = str(shop.get("shop_no") or requested_shop_no).strip()
    if not PLATFORM_16688_CODE.fullmatch(shop_no):
        raise ValueError("16688 shop detail returned an invalid shop number")
    listing = _json(client.post_json(
        f"{PLATFORM_16688_API_ORIGIN}/shopApi/goods/list",
        {"shop_no": shop_no, "sort": "default"},
    ))
    if not isinstance(listing, dict) or listing.get("code") != 1:
        raise ValueError("16688 goods API returned an error")
    data = listing.get("data")
    items = data.get("list") if isinstance(data, dict) else None
    if not isinstance(items, list) or any(not isinstance(item, dict) for item in items):
        raise ValueError("16688 goods API response is invalid")
    source_url = f"{origin}/shop/{urllib.parse.quote(shop_no, safe='._~-')}"
    shop_name = str(shop.get("name") or shop_no or host).strip()
    return ProbeResult("16688", source_url, source_url, shop_name, len(items))


def _probe_16688_goods(
    parsed: urllib.parse.SplitResult,
    goods_no: str,
    client: PinnedHTTPSClient,
) -> ProbeResult:
    if not PLATFORM_16688_CODE.fullmatch(goods_no):
        raise ValueError("16688 goods code is invalid")
    detail = _json(client.post_json(
        f"{PLATFORM_16688_API_ORIGIN}/shopApi/goods/detail",
        {"goods_no": goods_no},
    ))
    if not isinstance(detail, dict) or detail.get("code") != 1 or not isinstance(detail.get("data"), dict):
        raise ValueError("source is not a valid 16688 goods")
    shop_no = str(detail["data"].get("shop_no") or "").strip()
    if not PLATFORM_16688_CODE.fullmatch(shop_no):
        raise ValueError("16688 goods detail returned an invalid shop number")
    return _probe_16688(parsed, shop_no, client)


def probe_16688_goods_live(
    goods_no: str,
    client: PinnedHTTPSClient,
) -> dict[str, Any]:
    """Verify a single 16688 listing's live stock status, stock count, and price."""
    if not PLATFORM_16688_CODE.fullmatch(goods_no):
        raise ValueError("16688 goods code is invalid")
    detail = _json(client.post_json(
        f"{PLATFORM_16688_API_ORIGIN}/shopApi/goods/detail",
        {"goods_no": goods_no},
    ))
    if not isinstance(detail, dict):
        raise ValueError("16688 goods detail response must be an object")
    if detail.get("code") != 1:
        msg = str(detail.get("msg") or detail.get("code") or "").strip()
        if any(
            marker in msg
            for marker in ("已封禁", "已打烊", "已关闭", "已注销", "店铺不存在", "商户不存在", "商品不存在", "商品已下架")
        ):
            return {"status": "done", "stock_status": "unavailable", "stock_count": 0, "price": None, "error": msg[:200]}
        raise ValueError(f"16688 goods detail error: {msg}")
    item = detail.get("data")
    if not isinstance(item, dict):
        return {"status": "done", "stock_status": "unavailable", "stock_count": 0, "price": None, "error": "empty goods detail"}

    raw_qty = item.get("stock_available_quantity")
    count: int | None = None
    if not isinstance(raw_qty, bool) and raw_qty not in (None, ""):
        try:
            parsed_qty = int(raw_qty)
            if parsed_qty >= 0:
                count = parsed_qty
        except (TypeError, ValueError):
            count = None

    source_status = str(item.get("stock_available_status") or "").strip().casefold()
    item_status = item.get("status")
    if (
        item_status in (0, "0", "off", "offline", "disabled", "deleted")
        or item.get("is_sale") in (0, "0", False)
        or item.get("on_sale") in (0, "0", False)
        or item.get("is_deleted") in (1, "1", True)
        or source_status in {"unavailable", "offline", "closed", "off", "disabled", "deleted", "下架", "已下架", "停售"}
    ):
        stock_status, stock_count = "unavailable", 0
    elif source_status in {"out", "sold_out", "empty", "zero", "缺货", "售罄", "已售罄", "无货"} or count == 0 or raw_qty in (0, "0"):
        stock_status, stock_count = "out_of_stock", 0
    elif count is not None and count > 0:
        stock_status, stock_count = "in_stock", count
    elif raw_qty in (-1, "-1") or (isinstance(raw_qty, (int, float)) and raw_qty < 0) or source_status != "out":
        stock_status, stock_count = "in_stock", None
    else:
        stock_status, stock_count = "unknown", None

    raw_price = item.get("price")
    price_str: str | None = None
    if raw_price not in (None, "") and not isinstance(raw_price, bool):
        try:
            numeric = float(raw_price)
            if numeric > 0:
                price_str = f"{numeric:.2f}"
        except (TypeError, ValueError):
            price_str = None

    return {
        "status": "done",
        "stock_status": stock_status,
        "stock_count": stock_count,
        "price": price_str,
        "error": "",
    }


def _probe_ldxp_item(
    parsed: urllib.parse.SplitResult,
    goods_key: str,
    client: PinnedHTTPSClient,
) -> ProbeResult:
    if not LDXP_CODE.fullmatch(goods_key):
        raise ValueError("LDXP goods key is invalid")
    host = (parsed.hostname or "").casefold()
    canonical_host = "wzyp.cn" if host in {"wzyp.cn", "www.wzyp.cn"} else "pay.ldxp.cn"
    origin = urllib.parse.urlunsplit(("https", canonical_host, "", "", ""))
    detail = _json(client.post_json(
        f"{origin}/shopApi/Shop/goodsInfo",
        {"goods_key": goods_key},
    ))
    if not isinstance(detail, dict) or detail.get("code") != 1 or not isinstance(detail.get("data"), dict):
        raise ValueError("source is not a valid LDXP item")
    data = detail["data"]
    user = data.get("user") if isinstance(data.get("user"), dict) else {}
    token = str(user.get("token") or "").strip()
    if not LDXP_CODE.fullmatch(token):
        raise ValueError("LDXP item detail returned an invalid shop token")
    shop_name = str(user.get("nickname") or "").strip()
    source_url = f"https://{canonical_host}/shop/{urllib.parse.quote(token, safe='._~-')}"
    return ProbeResult("ldxp", source_url, token.casefold(), shop_name)


def _probe_catfk(
    parsed: urllib.parse.SplitResult,
    token: str,
    client: PinnedHTTPSClient,
) -> ProbeResult:
    if not LDXP_CODE.fullmatch(token):
        raise ValueError("catfk shop code is invalid")
    origin = f"https://{parsed.hostname}"
    info = _json(client.post_json(f"{origin}/shopApi/Shop/info", {"token": token}))
    if not isinstance(info, dict) or info.get("code") != 1 or not isinstance(info.get("data"), dict):
        raise ValueError("source is not a valid catfk shop")
    listing = _json(client.post_json(f"{origin}/shopApi/Shop/goodsList", {
        "token": token, "keywords": "", "category_id": 0,
        "goods_type": "card", "current": 1, "pageSize": 10,
    }))
    data = listing.get("data") if isinstance(listing, dict) else None
    if not isinstance(listing, dict) or listing.get("code") != 1 or not isinstance(data, dict):
        raise ValueError("catfk goods API returned an error")
    items = data.get("list")
    if not isinstance(items, list) or any(not isinstance(item, dict) for item in items):
        raise ValueError("catfk goods API response is invalid")
    total = data.get("total")
    product_count = int(total) if total not in (None, "") else len(items)
    if product_count < 0:
        raise ValueError("catfk goods API returned an invalid product count")
    source_url = f"{origin}/shop/{urllib.parse.quote(token, safe='._~-')}"
    identity = f"catfk:{token}" if len(token) <= 122 else "catfk:sha256:" + hashlib.sha256(token.casefold().encode("utf-8")).hexdigest()
    shop_name = str(info["data"].get("nickname") or info["data"].get("name") or parsed.hostname).strip()
    return ProbeResult("ldxp", source_url, identity.casefold(), shop_name, product_count)


def probe_source(value: object, *, client: PinnedHTTPSClient | None = None) -> ProbeResult:
    client = client or PinnedHTTPSClient(
        max_response_bytes=MAX_RESPONSE_BYTES,
        max_task_bytes=MAX_TASK_BYTES,
        max_task_seconds=MAX_TASK_SECONDS,
        user_agent="AI-Price-Radar-Detector/1",
    )
    normalized = canonical_16688_url(client.normalize_url(value))
    parsed = urllib.parse.urlsplit(normalized)
    host = parsed.hostname or ""
    match = LDXP_PATH.fullmatch(parsed.path.rstrip("/"))
    if host in CATFK_HOSTS and match:
        return _probe_catfk(parsed, urllib.parse.unquote(match.group(1)).strip(), client)
    if host in LDXP_HOSTS and match:
        token = urllib.parse.unquote(match.group(1)).strip()
        canonical_host = "wzyp.cn" if host in {"wzyp.cn", "www.wzyp.cn"} else "pay.ldxp.cn"
        source_url = f"https://{canonical_host}/shop/{urllib.parse.quote(token, safe='._~-')}"
        return ProbeResult("ldxp", source_url, token.casefold())

    match_item = LDXP_ITEM_PATH.fullmatch(parsed.path.rstrip("/"))
    if host in LDXP_HOSTS and match_item:
        goods_key = urllib.parse.unquote(match_item.group(1)).strip()
        return _probe_ldxp_item(parsed, goods_key, client)

    match = PLATFORM_16688_PATH.fullmatch(parsed.path.rstrip("/"))
    if host in PLATFORM_16688_HOSTS and match:
        shop_no = urllib.parse.unquote(match.group(1)).strip()
        return _probe_16688(parsed, shop_no, client)

    match_goods = PLATFORM_16688_GOODS_PATH.fullmatch(parsed.path.rstrip("/"))
    if host in PLATFORM_16688_HOSTS and match_goods:
        goods_no = urllib.parse.unquote(match_goods.group(1)).strip()
        return _probe_16688_goods(parsed, goods_no, client)

    origin = urllib.parse.urlunsplit(("https", parsed.netloc, "", "", ""))
    page: ProbeResponse | None = None
    entry_error: Exception | None = None
    try:
        page = client.get(normalized, accept="text/html,application/xhtml+xml,application/json")
    except (OSError, TimeoutError, ValueError) as exc:
        entry_error = exc
    if page is not None and page.status == 200:
        if product_count := _schema_product_count(page.body):
            return ProbeResult("schema_org", normalized, normalized, host, product_count)
        if parsed.path in ("", "/") and not parsed.query:
            for page_url in product_links(page.body, normalized, origin, client):
                try:
                    product_page = client.get(page_url, accept="text/html,application/xhtml+xml")
                except (OSError, TimeoutError, ValueError):
                    continue
                if product_page.status == 200 and (count := _schema_product_count(product_page.body)):
                    return ProbeResult("schema_org", origin, origin, host, count)
        try:
            document = _json(page)
        except (ValueError, json.JSONDecodeError):
            document = None
        if is_storefront_catalog(document):
            feed = normalize_storefront_catalog(document, normalized)
            return ProbeResult("merchant_json", normalized, normalized, feed["shop"]["name"], len(feed["items"]))
        items = document if isinstance(document, list) else document.get("items") if isinstance(document, dict) else None
        if isinstance(items, list) and all(isinstance(item, dict) for item in items):
            name = ""
            if isinstance(document, dict) and isinstance(document.get("shop"), dict):
                name = str(document["shop"].get("name") or "").strip()
            return ProbeResult("merchant_json", normalized, normalized, name, len(items))
        # Only request this custom endpoint when the storefront exposes its
        # catalog UI, rather than probing it on every unrelated website.
        if b'id="catalog-sync-time"' in page.body and b'id="product-grid"' in page.body:
            catalog_url = f"{origin}/api/products"
            document = _json(client.get(catalog_url, accept="application/json"))
            feed = normalize_storefront_catalog(document, catalog_url, shop_name=storefront_name(page.body, host))
            return ProbeResult("merchant_json", catalog_url, catalog_url, feed["shop"]["name"], len(feed["items"]))
    try:
        config = _json(client.get(f"{origin}/api/v1/public/config", accept="application/json"))
        products = _json(client.get(
            f"{origin}/api/v1/public/products?page=1&page_size=1",
            accept="application/json",
        ))
        if (
            isinstance(config, dict)
            and config.get("status_code") == 0
            and isinstance(config.get("data"), dict)
            and isinstance(products, dict)
            and products.get("status_code") == 0
            and isinstance(products.get("data"), list)
            and isinstance(products.get("pagination"), dict)
        ):
            data = config["data"]
            brand = data.get("brand") if isinstance(data.get("brand"), dict) else {}
            shop_name = str(brand.get("site_name") or data.get("site_name") or host).strip()
            total = products["pagination"].get("total")
            product_count = int(total) if total not in (None, "") else len(products["data"])
            return ProbeResult("dujiao_next", origin, origin, shop_name, product_count)
    except (OSError, TimeoutError, ValueError, json.JSONDecodeError):
        pass

    try:
        woo_response = client.get(
            f"{origin}/wp-json/wc/store/v1/products?page=1&per_page=1",
            accept="application/json",
        )
        products = _json(woo_response)
        if (
            isinstance(products, list)
            and bool(products)
            and all(isinstance(item, dict) for item in products)
            and all({"id", "name", "prices"}.issubset(item) for item in products)
        ):
            total = woo_response.headers.get("x-wp-total")
            product_count = int(total) if total not in (None, "") else len(products)
            return ProbeResult("woocommerce", origin, origin, host, product_count)
    except (OSError, TimeoutError, ValueError, json.JSONDecodeError):
        pass

    try:
        acg_response = client.get(
            f"{origin}/user/api/index/commodity",
            accept="application/json",
        )
        document = _json(acg_response)
        if (
            isinstance(document, dict)
            and document.get("code") == 200
            and isinstance(document.get("data"), list)
        ):
            items = document["data"]
            if items and all(isinstance(item, dict) and "id" in item and "name" in item for item in items[:5]):
                shop_name = host
                try:
                    home_page = page if page is not None and parsed.path in ("", "/") and not parsed.query else client.get(origin, accept="text/html,application/xhtml+xml")
                    if home_page.status == 200:
                        m = re.search(r"<title>(.*?)</title>", home_page.body.decode("utf-8", errors="replace"), re.I)
                        if m:
                            parts = [p.strip() for p in m.group(1).split("-") if p.strip()]
                            for p in reversed(parts):
                                if p not in {"购物", "首页", "Home", "Shop", "商城"}:
                                    shop_name = p
                                    break
                except Exception:
                    pass
                return ProbeResult("acg_faka", origin, origin, shop_name, len(items))
    except (OSError, TimeoutError, ValueError, json.JSONDecodeError):
        pass

    if page is None:
        assert entry_error is not None
        raise entry_error
    if page.status != 200:
        raise ValueError(f"source returned HTTP {page.status}")
    if sitemap_result := _schema_from_sitemap(
        origin,
        client,
        entry_url=normalized,
        preloaded=page,
    ):
        _page_url, product_count = sitemap_result
        return ProbeResult("schema_org", normalized, normalized, host, product_count)
    if sitemap_result := _schema_from_sitemap(origin, client):
        _page_url, product_count = sitemap_result
        return ProbeResult("schema_org", origin, origin, host, product_count)
    return ProbeResult("other", normalized, normalized, host, 0)
