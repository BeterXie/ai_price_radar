"""Read and search published JSON quotes without opening a database connection."""
from __future__ import annotations

import json
import os
import re
import threading
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

from pydantic_core import from_json

from .catalog_vocabulary import BRAND_ALIASES, normalize_search
from .stock_state import is_stock_available, stock_rank, stock_state, stock_confirm_hours_from_env


class SnapshotUnavailable(ValueError):
    pass


@dataclass
class QuoteQuery:
    product: str = ""
    brand: str = ""
    terms: tuple[str, ...] = ()
    delivery: str = ""
    access: str = ""
    period: str = ""
    warranty: str = ""
    stock: str = ""
    currency: str = ""
    min_price: Decimal | None = None
    max_price: Decimal | None = None
    related: bool = False

    @property
    def includes_related(self) -> bool:
        return self.related or self.access == "shared" or self.delivery == "relay_api" or self.stock == "out_of_stock" or self.currency not in ("", "CNY")


def timestamp(value: str) -> datetime:
    result = datetime.fromisoformat(value.replace("Z", "+00:00"))
    return result.replace(tzinfo=timezone.utc) if result.tzinfo is None else result


def quote_order(row: tuple[dict, dict], stock_cutoff: datetime | None = None) -> tuple:
    offer = row[1]
    price = Decimal(str(offer["price"])) if offer.get("price") is not None else None
    currency = offer.get("currency", "CNY")
    observed = timestamp(offer["observed_at"])
    stock = stock_rank(offer.get("stock_status"), observed, stock_cutoff) if stock_cutoff else (
        0 if offer.get("stock_status") == "in_stock" else 2
    )
    return (
        stock, not offer.get("is_comparable"),
        currency != "CNY", currency, price is None, price is not None and price < 1,
        price if price is not None else Decimal("Infinity"),
        -observed.timestamp(), offer["id"],
    )


class SnapshotCatalog:
    def __init__(self, data: dict[str, Any]):
        if data.get("search_schema_version") != 1:
            raise SnapshotUnavailable("报价快照需要更新，请等待下一次价格同步。")
        self.id = str(data["snapshot_id"])
        self.published_at = timestamp(data["published_at"])
        max_age = float(data["stale_offer_hours"])
        if not 1 <= max_age <= 24 * 30:
            raise SnapshotUnavailable("报价快照包含无效有效期，请等待下一次价格同步。")
        self.max_age = timedelta(hours=max_age)
        # Snapshots published before stock_confirm_hours existed fall back to
        # the shared STOCK_CONFIRM_HOURS setting.
        confirm_hours = data.get("stock_confirm_hours")
        if isinstance(confirm_hours, bool) or not isinstance(confirm_hours, (int, float)) or not 0 < confirm_hours <= 24 * 30:
            confirm_hours = stock_confirm_hours_from_env()
        self.stock_confirm = timedelta(hours=float(confirm_hours))
        self.products = {p["slug"]: p for p in data["products"]}
        if len(self.products) != len(data["products"]):
            raise SnapshotUnavailable("报价快照包含重复分类，请等待下一次价格同步。")
        self.aliases: dict[str, set[str]] = {}
        self.brands: dict[str, str] = dict(BRAND_ALIASES)
        self.rows: list[tuple[dict, dict]] = []
        self.by_id: dict[int, tuple[dict, dict]] = {}
        for product in self.products.values():
            for field in ("slug", "brand", "display_name"):
                if not isinstance(product[field], str) or not product[field]:
                    raise SnapshotUnavailable("报价快照包含无效商品分类，请等待下一次价格同步。")
            if not isinstance(product.get("offers"), list) or len(product["offers"]) != product["offer_count"]:
                raise SnapshotUnavailable("报价快照不完整，请等待下一次价格同步。")
            if not isinstance(product["comparable_offer_count"], int) or not 0 <= product["comparable_offer_count"] <= product["offer_count"]:
                raise SnapshotUnavailable("报价快照包含无效分类统计，请等待下一次价格同步。")
            for alias in product.get("search_aliases", [product["slug"], product["display_name"]]):
                normalized = normalize_search(alias)
                if normalized:
                    self.aliases.setdefault(normalized, set()).add(product["slug"])
            for alias in [product["brand"], *product.get("brand_aliases", [])]:
                self.brands[normalize_search(alias)] = product["brand"]
            for offer in product["offers"]:
                # Validate before installing a new snapshot; never partially replace the cache.
                if type(offer["id"]) is not int or offer["id"] in self.by_id:
                    raise SnapshotUnavailable("报价快照包含无效报价标识，请等待下一次价格同步。")
                for field in ("original_name", "shop_name", "shop_token", "stock_status", "delivery_type", "service_period", "warranty", "currency", "account_access"):
                    if not isinstance(offer[field], str):
                        raise SnapshotUnavailable("报价快照包含无效分类，请等待下一次价格同步。")
                for field in ("is_comparable", "is_trusted_price"):
                    if not isinstance(offer[field], bool):
                        raise SnapshotUnavailable("报价快照包含无效价格标记，请等待下一次价格同步。")
                if "click_count" in offer and (type(offer["click_count"]) is not int or offer["click_count"] < 0):
                    raise SnapshotUnavailable("报价快照包含无效点击统计，请等待下一次价格同步。")
                for field in ("item_fingerprint", "source_url"):
                    if offer.get(field) is not None and not isinstance(offer[field], str):
                        raise SnapshotUnavailable("报价快照包含无效商品详情，请等待下一次价格同步。")
                timestamp(offer["observed_at"])
                if offer.get("price") is not None:
                    price = Decimal(str(offer["price"]))
                    if not price.is_finite() or price < 0:
                        raise SnapshotUnavailable("报价快照包含无效价格，请等待下一次价格同步。")
                offer["search_text"] = normalize_search(" ".join([
                    product["display_name"], product["slug"], offer.get("search_text", ""),
                    *product.get("search_keywords", []),
                    *offer.get("use_scenarios", []), *offer.get("tags", []),
                    offer["original_name"], offer["shop_name"], offer["shop_token"],
                ]))
                self.rows.append((product, offer))
                self.by_id[offer["id"]] = (product, offer)
        if len(self.rows) != data["offer_count"]:
            raise SnapshotUnavailable("报价快照不完整，请等待下一次价格同步。")
        self.by_product = {slug: [] for slug in self.products}
        for row in self.rows:
            self.by_product[row[0]["slug"]].append(row)

    def stock_cutoff(self, now: datetime | None = None) -> datetime:
        return (now or datetime.now(timezone.utc)) - self.stock_confirm

    def stock_state(self, offer: dict, *, now: datetime | None = None) -> str:
        """"in_stock" only while the observation is fresh; older in-stock rows are "unconfirmed"."""
        return stock_state(offer.get("stock_status"), timestamp(offer["observed_at"]), self.stock_cutoff(now))

    def matching_rows(self, query: QuoteQuery, *, now: datetime | None = None) -> list[tuple[dict, dict]]:
        """Apply public quote filters before choosing representatives or computing statistics."""
        now = now or datetime.now(timezone.utc)
        cutoff = now - self.max_age
        stock_cutoff = self.stock_cutoff(now)
        rows = self.by_product.get(query.product, []) if query.product else self.rows
        found = []
        for product, offer in rows:
            observed = timestamp(offer["observed_at"])
            if observed < cutoff:
                continue
            available = is_stock_available(offer.get("stock_status"), observed, stock_cutoff)
            if query.brand and product["brand"] != query.brand:
                continue
            if any(term not in offer["search_text"] for term in query.terms):
                continue
            if not query.includes_related and not (
                offer.get("is_comparable") and offer.get("is_trusted_price")
                and available and offer.get("currency") == "CNY"
            ):
                continue
            if query.delivery == "account":
                if offer["delivery_type"] not in {"finished_account", "semi_finished_account"}:
                    continue
            elif query.delivery and offer["delivery_type"] != query.delivery:
                continue
            if query.stock == "in_stock" and not available:
                continue
            if any(wanted and offer.get(field) != wanted for field, wanted in (
                ("account_access", query.access),
                ("service_period", query.period), ("currency", query.currency),
                ("stock_status", query.stock if query.stock != "in_stock" else ""),
            )):
                continue
            if query.warranty == "covered" and offer.get("warranty", "unknown") in ("none", "unknown"):
                continue
            if query.warranty and query.warranty != "covered" and offer.get("warranty") != query.warranty:
                continue
            price = Decimal(str(offer["price"])) if offer.get("price") is not None else None
            if query.min_price is not None and (price is None or price < query.min_price):
                continue
            if query.max_price is not None and (price is None or price > query.max_price):
                continue
            found.append((product, offer))
        return found

    def search(self, query: QuoteQuery, *, now: datetime | None = None) -> list[tuple[dict, dict]]:
        # Keep every quote in the file, and group only after applying the user's filters.
        grouped = {}
        stock_cutoff = self.stock_cutoff(now)
        for row in sorted(self.matching_rows(query, now=now), key=lambda item: quote_order(item, stock_cutoff)):
            offer = row[1]
            key = (row[0]["slug"], offer.get("item_fingerprint") or str(offer["id"]), offer["currency"])
            grouped.setdefault(key, row)
        return list(grouped.values())


def read_public_snapshot(path: Path) -> dict[str, Any]:
    # A single emoji can widen an entire decoded 50 MiB JSON string to UTF-32.
    # Parse UTF-8 bytes directly and share the repeated field names.
    data = from_json(path.read_bytes(), cache_strings="keys", allow_inf_nan=False)
    if not isinstance(data, dict) or str(data.get("snapshot_id")) != path.stem:
        raise SnapshotUnavailable("报价快照版本不一致。")
    return data


class SnapshotStore:
    def __init__(self):
        self._key: tuple | None = None
        self._catalog: SnapshotCatalog | None = None
        self._lock = threading.Lock()

    def load(self) -> SnapshotCatalog:
        configured = os.getenv("PUBLIC_DATA_DIR", "").strip()
        directory = Path(configured) if configured else next((
            candidate for parent in Path(__file__).resolve().parents
            if (candidate := parent / "apps" / "web" / "public" / "data").is_dir()
        ), Path("data"))
        pointer = directory / "latest.json"
        try:
            with self._lock:
                stat = pointer.stat()
                key = (str(pointer.resolve()), stat.st_mtime_ns, stat.st_size)
                if self._key == key and self._catalog is not None:
                    return self._catalog
                latest = json.loads(pointer.read_text(encoding="utf-8"))
                snapshot_id = str(latest["snapshot_id"])
                if not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", snapshot_id):
                    raise SnapshotUnavailable("报价快照标识无效。")
                data = read_public_snapshot(directory / "v1" / "snapshots" / f"{snapshot_id}.json")
                catalog = SnapshotCatalog(data)
                self._catalog, self._key = catalog, key
                return catalog
        except SnapshotUnavailable:
            raise
        except (OSError, ValueError, TypeError, KeyError, AttributeError, InvalidOperation, OverflowError) as exc:
            raise SnapshotUnavailable("暂时无法读取完整报价快照，请稍后重试。") from exc


snapshot_store = SnapshotStore()
