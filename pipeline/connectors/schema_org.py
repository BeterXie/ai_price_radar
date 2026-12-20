from __future__ import annotations

import hashlib
import http.client
import json
import logging
import re
import ssl
import time
import urllib.parse
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from html.parser import HTMLParser
from pathlib import Path
from typing import Any

from defusedxml import ElementTree
from defusedxml.common import DefusedXmlException
from price_radar_http import PinnedHTTPSClient, PinnedResponse

from currencies import normalize_currency

from .base import SourceFetchError, validate_record


name = "schema-org"
logger = logging.getLogger(__name__)


class _PageNotFoundError(SourceFetchError):
    """Per-product page HTTP 404/410 response."""

MAX_RESPONSE_BYTES = 2 * 1024 * 1024
MAX_TOTAL_BYTES = 50 * 1024 * 1024
MAX_TOTAL_SECONDS = 120.0
REQUEST_TIMEOUT_SECONDS = 15.0
MAX_SITEMAP_DEPTH = 3
MAX_SITEMAPS = 32
MAX_PRODUCT_URLS = 2_000
MAX_JSONLD_SCRIPTS = 100
MAX_JSONLD_NODES = 2_000

_JSONLD_MEDIA_TYPE = "application/ld+json"
_CONTROL_CHARACTERS = re.compile(r"[\x00-\x1f\x7f]")
_PRODUCT_PATH = re.compile(r"/(?:products?|goods|item)/[^/]+/?$", re.IGNORECASE)


@dataclass(frozen=True, slots=True)
class _Price:
    amount: Decimal
    rendered: str
    currency: str
    availability: str
    field: str


class _JSONLDScriptParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.documents: list[str] = []
        self._parts: list[str] | None = None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag.casefold() != "script" or self._parts is not None:
            return
        attributes = {key.casefold(): value or "" for key, value in attrs}
        media_type = attributes.get("type", "").split(";", 1)[0].strip().casefold()
        if media_type == _JSONLD_MEDIA_TYPE:
            self._parts = []

    def handle_data(self, data: str) -> None:
        if self._parts is not None:
            self._parts.append(data)

    def handle_endtag(self, tag: str) -> None:
        if tag.casefold() == "script" and self._parts is not None:
            self.documents.append("".join(self._parts))
            self._parts = None


class _FetchBudget:
    def __init__(self, client: PinnedHTTPSClient) -> None:
        self.client = client
        self.started = time.monotonic()
        self.total_bytes = 0
        self.requests = 0

    def get(self, url: str, *, accept: str) -> PinnedResponse:
        self._check_time()
        self.requests += 1
        if self.requests > MAX_SITEMAPS + MAX_PRODUCT_URLS:
            raise ValueError("Schema.org source exceeds request limit")
        try:
            response = self.client.get(url, accept=accept)
        except ssl.SSLCertVerificationError:
            raise
        except (OSError, http.client.HTTPException) as exc:
            raise SourceFetchError(f"Schema.org source request failed: {exc}") from exc
        self._check_time()
        if response.status in (404, 410):
            raise _PageNotFoundError(f"Schema.org source returned HTTP {response.status}")
        if response.status != 200:
            raise SourceFetchError(f"Schema.org source returned HTTP {response.status}")
        headers = {str(key).casefold(): str(value) for key, value in response.headers.items()}
        encoding = headers.get("content-encoding", "").strip().casefold()
        if encoding and encoding != "identity":
            raise ValueError("Schema.org source must not use compressed response encoding")
        body = response.body
        if not isinstance(body, bytes):
            raise ValueError("Schema.org source returned a non-bytes response")
        if len(body) > MAX_RESPONSE_BYTES:
            raise ValueError("Schema.org source response exceeds size limit")
        try:
            declared_length = int(headers.get("content-length", "0"))
        except ValueError as exc:
            raise ValueError("Schema.org source returned invalid Content-Length") from exc
        if declared_length < 0 or declared_length > MAX_RESPONSE_BYTES:
            raise ValueError("Schema.org source response exceeds size limit")
        self.total_bytes += len(body)
        if self.total_bytes > MAX_TOTAL_BYTES:
            raise ValueError("Schema.org source exceeds total byte limit")
        return response

    def _check_time(self) -> None:
        if time.monotonic() - self.started > MAX_TOTAL_SECONDS:
            raise SourceFetchError("Schema.org source exceeded total time limit")


def _normalized_url(value: object, *, base_url: str | None = None) -> str:
    raw = str(value or "")
    if not raw or raw != raw.strip() or _CONTROL_CHARACTERS.search(raw) or "#" in raw:
        raise ValueError("URL must not be empty or contain whitespace, control characters, or a fragment")
    parsed = urllib.parse.urlsplit(raw)
    if parsed.scheme and parsed.scheme.casefold() != "https":
        raise ValueError("URL must use HTTPS")
    if not parsed.scheme and base_url is None:
        raise ValueError("URL must be absolute")
    absolute = urllib.parse.urljoin(base_url, raw) if base_url is not None else raw
    return PinnedHTTPSClient.normalize_url(absolute)


def _origin(url: str) -> str:
    parsed = urllib.parse.urlsplit(url)
    host = parsed.hostname or ""
    rendered_host = f"[{host}]" if ":" in host else host
    return urllib.parse.urlunsplit(("https", rendered_host, "", "", ""))


def _same_origin(url: str, origin: str) -> bool:
    parsed = urllib.parse.urlsplit(url)
    expected = urllib.parse.urlsplit(origin)
    return (
        parsed.scheme.casefold() == "https"
        and (parsed.hostname or "").casefold() == (expected.hostname or "").casefold()
        and (parsed.port or 443) == 443
    )


def _safe_same_origin_url(value: object, *, base_url: str, origin: str) -> str | None:
    if isinstance(value, dict):
        value = value.get("@id") or value.get("url")
    if isinstance(value, list):
        for item in value:
            candidate = _safe_same_origin_url(item, base_url=base_url, origin=origin)
            if candidate:
                return candidate
        return None
    try:
        candidate = _normalized_url(value, base_url=base_url)
    except (TypeError, ValueError):
        return None
    return candidate if _same_origin(candidate, origin) else None


def _home_product_urls(body: bytes, *, base_url: str, origin: str) -> list[str]:
    links: list[str] = []
    seen: set[str] = set()

    class Parser(HTMLParser):
        def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
            if tag.casefold() != "a":
                return
            candidate = _safe_same_origin_url(dict(attrs).get("href"), base_url=base_url, origin=origin)
            if candidate is None or candidate in seen or not _PRODUCT_PATH.search(urllib.parse.urlsplit(candidate).path):
                return
            if len(seen) >= MAX_PRODUCT_URLS:
                raise ValueError("Schema.org source exceeds product URL limit")
            seen.add(candidate)
            links.append(candidate)

    Parser().feed(body.decode("utf-8", errors="replace"))
    links.sort(key=lambda url: not bool(_PRODUCT_PATH.fullmatch(urllib.parse.urlsplit(url).path)))
    return links


def _entry(source: str | Path) -> tuple[str, str]:
    normalized = _normalized_url(str(source))
    origin = _origin(normalized)
    return normalized, origin


def _local_name(tag: str) -> str:
    return tag.rsplit("}", 1)[-1].casefold()


def _sitemap_locations(body: bytes) -> tuple[str, list[str]]:
    try:
        root = ElementTree.fromstring(body, forbid_dtd=True)
    except DefusedXmlException as exc:
        raise ValueError("Schema.org sitemap must not contain DTD or entity declarations") from exc
    except ElementTree.ParseError as exc:
        raise ValueError("Schema.org sitemap is invalid XML") from exc
    kind = _local_name(root.tag)
    if kind not in {"sitemapindex", "urlset"}:
        raise ValueError("Schema.org source is not a sitemap or sitemap index")
    namespace = root.tag.partition("}")[0] + "}" if root.tag.startswith("{") else ""
    child = "url" if kind == "urlset" else "sitemap"
    locations = [
        str(element.text or "").strip()
        for element in root.findall(f"{namespace}{child}/{namespace}loc")
        if str(element.text or "").strip()
    ]
    return kind, locations


def _discover_product_pages(
    sitemap_url: str,
    origin: str,
    budget: _FetchBudget,
    *,
    preloaded: PinnedResponse | None = None,
) -> list[str]:
    queue: list[tuple[str, int]] = [(sitemap_url, 0)]
    seen_sitemaps = {sitemap_url}
    product_urls: list[str] = []
    seen_products: set[str] = set()

    while queue:
        current_url, depth = queue.pop(0)
        if preloaded is not None and current_url == sitemap_url:
            response = preloaded
            preloaded = None
        else:
            response = budget.get(
                current_url,
                accept="application/xml,text/xml;q=0.9,*/*;q=0.1",
            )
        kind, locations = _sitemap_locations(response.body)
        if kind == "sitemapindex":
            if depth >= MAX_SITEMAP_DEPTH and locations:
                raise ValueError("Schema.org sitemap index exceeds recursion depth limit")
            for raw_location in locations:
                candidate = _safe_same_origin_url(
                    raw_location,
                    base_url=current_url,
                    origin=origin,
                )
                if candidate is None or candidate in seen_sitemaps:
                    continue
                seen_sitemaps.add(candidate)
                if len(seen_sitemaps) > MAX_SITEMAPS:
                    raise ValueError("Schema.org source exceeds sitemap count limit")
                queue.append((candidate, depth + 1))
            continue

        for raw_location in locations:
            candidate = _safe_same_origin_url(
                raw_location,
                base_url=current_url,
                origin=origin,
            )
            if candidate is None or candidate in seen_products:
                continue
            seen_products.add(candidate)
            if len(seen_products) > MAX_PRODUCT_URLS:
                raise ValueError("Schema.org source exceeds product URL limit")
            product_urls.append(candidate)
    return product_urls


def _looks_like_sitemap_url(url: str) -> bool:
    path = urllib.parse.urlsplit(url).path.casefold()
    return path.endswith(".xml") or "sitemap" in path


def _is_root_url(url: str) -> bool:
    parsed = urllib.parse.urlsplit(url)
    return parsed.path in ("", "/") and not parsed.query


def _entry_pages(
    entry_url: str,
    origin: str,
    budget: _FetchBudget,
) -> tuple[list[str], dict[str, PinnedResponse]]:
    response = budget.get(
        entry_url,
        accept="application/xml,text/xml,text/html;q=0.9,*/*;q=0.1",
    )
    try:
        _sitemap_locations(response.body)
    except ValueError:
        nodes = _jsonld_nodes(response.body)
        references = _reference_map(nodes)
        if any(_catalog_item(node, references) for node in nodes):
            return [entry_url], {entry_url: response}
        if _looks_like_sitemap_url(entry_url):
            raise
        if _is_root_url(entry_url):
            links = _home_product_urls(response.body, base_url=entry_url, origin=origin)
            preloaded: dict[str, PinnedResponse] = {}
            for page_url in links:
                page = budget.get(page_url, accept="text/html,application/xhtml+xml;q=0.9,*/*;q=0.1")
                preloaded[page_url] = page
                page_nodes = _jsonld_nodes(page.body)
                page_references = _reference_map(page_nodes)
                if any(_catalog_item(node, page_references) for node in page_nodes):
                    return links, preloaded
            return _discover_product_pages(
                f"{origin}/sitemap.xml",
                origin,
                budget,
            ), preloaded
        raise ValueError(
            "Schema.org source is not a sitemap or a page with Product or priced Service JSON-LD"
        ) from None
    return _discover_product_pages(
        entry_url,
        origin,
        budget,
        preloaded=response,
    ), {}


def _schema_type(value: object) -> str:
    text = str(value or "").strip().rstrip("/")
    return re.split(r"[/#: ]", text)[-1].casefold()


def _has_type(node: dict[str, Any], expected: str) -> bool:
    values = node.get("@type")
    if not isinstance(values, list):
        values = [values]
    return any(_schema_type(value) == expected.casefold() for value in values)


def _walk_jsonld(value: Any) -> Iterator[dict[str, Any]]:
    stack = [value]
    visited = 0
    while stack:
        current = stack.pop()
        if isinstance(current, dict):
            visited += 1
            if visited > MAX_JSONLD_NODES:
                raise ValueError("Schema.org page exceeds JSON-LD node limit")
            yield current
            stack.extend(reversed(list(current.values())))
        elif isinstance(current, list):
            stack.extend(reversed(current))


def _jsonld_nodes(body: bytes) -> list[dict[str, Any]]:
    parser = _JSONLDScriptParser()
    try:
        parser.feed(body.decode("utf-8", errors="replace"))
        parser.close()
    except Exception:
        return []
    if len(parser.documents) > MAX_JSONLD_SCRIPTS:
        raise ValueError("Schema.org page exceeds JSON-LD script limit")
    nodes: list[dict[str, Any]] = []
    for script in parser.documents:
        try:
            document = json.loads(script)
        except (json.JSONDecodeError, TypeError):
            continue
        except RecursionError as exc:
            raise ValueError("Schema.org page exceeds JSON-LD nesting limit") from exc
        nodes.extend(_walk_jsonld(document))
        if len(nodes) > MAX_JSONLD_NODES:
            raise ValueError("Schema.org page exceeds JSON-LD node limit")
    return nodes


def _reference_map(nodes: Iterable[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    references: dict[str, dict[str, Any]] = {}
    for node in nodes:
        identifier = node.get("@id")
        if isinstance(identifier, str) and identifier.strip():
            existing = references.get(identifier)
            if existing is None or len(node) > len(existing):
                references[identifier] = node
    return references


def _resolved_values(value: object, references: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    values = value if isinstance(value, list) else [value]
    resolved: list[dict[str, Any]] = []
    for item in values:
        if isinstance(item, str):
            item = references.get(item)
        elif isinstance(item, dict) and set(item) == {"@id"}:
            item = references.get(str(item.get("@id") or ""), item)
        if isinstance(item, dict):
            resolved.append(item)
    return resolved


def _service_offers(service: dict[str, Any], references: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    offers: list[dict[str, Any]] = []
    for entry in _resolved_values(service.get("offers") or service.get("hasOfferCatalog"), references):
        values = _resolved_values(entry.get("itemListElement"), references) if _has_type(entry, "OfferCatalog") else [entry]
        offers.extend(offer for offer in values if _has_type(offer, "Offer") and _text(offer.get("name")))
    return offers


def _catalog_item(node: dict[str, Any], references: dict[str, dict[str, Any]]) -> bool:
    return _has_type(node, "Product") or (
        _has_type(node, "Service")
        and any(_select_price({**node, "offers": [offer]}, references) for offer in _service_offers(node, references))
    )


def _amount(value: object) -> tuple[Decimal, str] | None:
    if isinstance(value, bool) or value in (None, ""):
        return None
    try:
        amount = Decimal(str(value).strip())
    except (InvalidOperation, ValueError):
        return None
    if not amount.is_finite() or amount < 0:
        return None
    if amount > Decimal("9999999999.99") or max(1, amount.adjusted() + 1) + max(0, -amount.as_tuple().exponent) > 64:
        return None
    return amount, format(amount, "f")


def _currency(value: object) -> str | None:
    if value in (None, ""):
        return None
    try:
        return normalize_currency(value, default="")
    except ValueError:
        return None


def _availability(value: object) -> str:
    if isinstance(value, dict):
        value = value.get("@id") or value.get("name")
    if not isinstance(value, str):
        return ""
    token = _schema_type(value)
    aliases = {
        "instock": "in_stock",
        "limitedavailability": "limited_availability",
        "onlineonly": "online_only",
        "outofstock": "out_of_stock",
        "soldout": "out_of_stock",
        "preorder": "pre_order",
        "presale": "pre_sale",
        "backorder": "back_order",
        "discontinued": "discontinued",
    }
    return aliases.get(token, token)


def _price_from_offer(
    offer: dict[str, Any],
    *,
    product: dict[str, Any],
) -> list[_Price]:
    aggregate = _has_type(offer, "AggregateOffer") or "lowPrice" in offer
    field = "lowPrice" if aggregate else "price"
    raw_amount = offer.get(field)
    amount = _amount(raw_amount)
    currency_value = offer.get("priceCurrency") or product.get("priceCurrency")

    if amount is None and not aggregate:
        specifications = offer.get("priceSpecification")
        specifications = specifications if isinstance(specifications, list) else [specifications]
        prices: list[_Price] = []
        for specification in specifications:
            if not isinstance(specification, dict):
                continue
            parsed_amount = _amount(specification.get("price"))
            parsed_currency = _currency(
                specification.get("priceCurrency") or currency_value
            )
            if parsed_amount is not None and parsed_currency is not None:
                prices.append(
                    _Price(
                        parsed_amount[0],
                        parsed_amount[1],
                        parsed_currency,
                        _availability(offer.get("availability") or product.get("availability")),
                        "priceSpecification.price",
                    )
                )
        return prices

    parsed_currency = _currency(currency_value)
    if amount is None or parsed_currency is None:
        return []
    return [
        _Price(
            amount[0],
            amount[1],
            parsed_currency,
            _availability(offer.get("availability") or product.get("availability")),
            field,
        )
    ]


def _select_price(
    product: dict[str, Any],
    references: dict[str, dict[str, Any]],
) -> _Price | None:
    offers = _resolved_values(product.get("offers"), references)
    candidates = [
        price
        for offer in offers
        for price in _price_from_offer(offer, product=product)
    ]
    if not candidates or len({candidate.currency for candidate in candidates}) != 1:
        return None
    return min(candidates, key=lambda candidate: candidate.amount)


def _text(value: object) -> str:
    if isinstance(value, (str, int, float)) and not isinstance(value, bool):
        return str(value).strip()
    return ""


def _category(value: object) -> str:
    if isinstance(value, dict):
        value = value.get("name") or value.get("@id")
    if isinstance(value, list):
        return " / ".join(filter(None, (_category(item) for item in value)))
    return _text(value)


def _product_url(product: dict[str, Any], *, page_url: str, origin: str) -> str:
    for value in (
        product.get("url"),
        product.get("mainEntityOfPage"),
        product.get("@id"),
    ):
        candidate = _safe_same_origin_url(value, base_url=page_url, origin=origin)
        if candidate:
            return candidate
    return page_url


def _product_key(product: dict[str, Any], product_url: str) -> tuple[str, str]:
    for field in ("sku", "productID", "mpn", "gtin", "gtin8", "gtin12", "gtin13", "gtin14"):
        value = _text(product.get(field))
        if value:
            key = f"{field}:{value}"
            if len(key) > 300:
                raise ValueError("Schema.org product identifier exceeds 300 characters")
            return key, value if field == "sku" else ""
    key = f"url:{product_url}"
    if len(key) > 300:
        raise ValueError("Schema.org product identifier exceeds 300 characters")
    return key, ""


def _offer_identity(offer: dict[str, Any], *, product_url: str, origin: str, currency: str) -> str:
    identity: tuple[str, ...] | None = None
    for field in ("sku", "productID", "mpn", "gtin", "gtin8", "gtin12", "gtin13", "gtin14", "@id"):
        value = _text(offer.get(field))
        if value:
            identity = (field, value, currency)
            break
    if identity is None:
        offer_url = _safe_same_origin_url(offer.get("url"), base_url=product_url, origin=origin) or ""
        identity = ("name", " ".join(_text(offer.get("name")).split()).casefold(), offer_url, currency)
    encoded = json.dumps(identity, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()[:24]


def _record(
    product: dict[str, Any],
    *,
    page_url: str,
    origin: str,
    token: str,
    references: dict[str, dict[str, Any]],
    offer: dict[str, Any] | None = None,
) -> dict[str, Any] | None:
    product_name = _text(product.get("name"))
    priced_product = {**product, "offers": [offer]} if offer is not None else product
    price = _select_price(priced_product, references)
    if not product_name or price is None:
        return None
    product_url = _product_url(product, page_url=page_url, origin=origin)
    product_key, sku = _product_key(product, product_url)
    if offer is not None:
        offer_name = _text(offer.get("name"))
        product_name = offer_name if _has_type(product, "Service") else f"{product_name} {offer_name}"
        identity = _offer_identity(offer, product_url=product_url, origin=origin, currency=price.currency)
        variant_key = f"offer:{identity}"
        if len(product_key) + len(variant_key) + 1 > 300:
            product_key = "product:" + hashlib.sha256(product_key.encode("utf-8")).hexdigest()
        product_key = f"{product_key}:{variant_key}"
        sku = _text(offer.get("sku")) or variant_key
        product_url = _safe_same_origin_url(offer.get("url"), base_url=page_url, origin=origin) or product_url
    stock_count = 0 if price.availability in {"out_of_stock", "discontinued"} else None
    raw_json = dict(product)
    if offer is not None:
        raw_json["schema_org_offer"] = dict(offer)
    raw_json["schema_org_page_url"] = page_url
    raw_json["schema_org_price_field"] = price.field
    raw = {
        "token": token,
        "shop_name": urllib.parse.urlsplit(origin).hostname or "Schema.org shop",
        "shop_url": origin,
        "shop_status": "success",
        "source_platform": "schema_org",
        "source_kind": "sitemap_jsonld",
        "product_key": product_key,
        "variant_key": sku,
        "product_name": product_name,
        "category_name": _category(product.get("category")),
        "product_url": product_url,
        "listed_price": price.rendered,
        "currency": price.currency,
        "stock_count": stock_count,
        "product_status": price.availability,
        "auto_delivery": None,
        "raw_json": raw_json,
    }
    return validate_record(raw)


def _product_records(
    product: dict[str, Any],
    *,
    page_url: str,
    origin: str,
    token: str,
    references: dict[str, dict[str, Any]],
) -> Iterator[dict[str, Any]]:
    if _has_type(product, "Service"):
        for offer in _service_offers(product, references):
            if record := _record(product, offer=offer, page_url=page_url, origin=origin, token=token, references=references):
                yield record
        return
    offers = _resolved_values(product.get("offers"), references)
    named = [offer for offer in offers if _text(offer.get("name")) and not _has_type(offer, "AggregateOffer")]
    arguments = {"page_url": page_url, "origin": origin, "token": token, "references": references}
    if not named:
        if record := _record(product, **arguments):
            yield record
        return
    for offer in named:
        if record := _record(product, offer=offer, **arguments):
            yield record
    unnamed = [offer for offer in offers if not _text(offer.get("name")) or _has_type(offer, "AggregateOffer")]
    if unnamed:
        record = _record({**product, "offers": unnamed}, **arguments)
        if record is not None:
            record["raw_json"]["offers"] = product.get("offers")
            yield record


def load_records(source: str | Path) -> Iterable[dict[str, Any]]:
    _normalized_entry, origin = _entry(source)
    client = PinnedHTTPSClient(
        max_response_bytes=MAX_RESPONSE_BYTES,
        max_task_bytes=MAX_TOTAL_BYTES,
        max_task_seconds=MAX_TOTAL_SECONDS,
        request_timeout=REQUEST_TIMEOUT_SECONDS,
        user_agent="AI-Price-Radar-Importer/3.6",
    )
    budget = _FetchBudget(client)
    pages, preloaded_pages = _entry_pages(_normalized_entry, origin, budget)
    token = "schema-org-" + hashlib.sha256(origin.encode("utf-8")).hexdigest()[:20]
    seen_products: set[str] = set()
    skipped_missing = 0

    for page_url in pages:
        try:
            response = preloaded_pages.get(page_url) or budget.get(
                page_url,
                accept="text/html,application/xhtml+xml;q=0.9,*/*;q=0.1",
            )
        except _PageNotFoundError as exc:
            skipped_missing += 1
            logger.warning("skipping missing Schema.org product page %s: %s", page_url, exc)
            continue
        nodes = _jsonld_nodes(response.body)
        references = _reference_map(nodes)
        for product in nodes:
            if not _catalog_item(product, references):
                continue
            for record in _product_records(
                product,
                page_url=page_url,
                origin=origin,
                token=token,
                references=references,
            ):
                identity = record["product_key"]
                if identity in seen_products:
                    continue
                seen_products.add(identity)
                yield record
    if pages and skipped_missing == len(pages):
        raise SourceFetchError("Schema.org source returned HTTP 404 for all product pages")
