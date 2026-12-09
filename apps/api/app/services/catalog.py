from __future__ import annotations

import json
import threading
import time
import re
from collections import OrderedDict, defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta, timezone
import unicodedata
from decimal import Decimal, InvalidOperation
from typing import TYPE_CHECKING, Any

from sqlalchemy import Float, Numeric, Row, Text, and_, case, cast, false, func, literal, not_, or_, select
from sqlalchemy.orm import Session, contains_eager, defer, load_only, selectinload

from ..core.config import get_settings
from ..models import CatalogSnapshot, Offer, OfferClick, OfferHistory, Product, RawProduct, Shop
from ..schemas import (
    DeliveryPriceSummary,
    OfferGroupPublic,
    OfferPublic,
    PriceTrendPoint,
    ProductCard,
    ProductDetail,
    ProductHistoryResponse,
    ShopProduct,
    ShopDetail,
)
from .account_plans import canonical_product_slug
from .catalog_vocabulary import BRAND_ALIASES, PRODUCT_ALIASES
from .offer_text import extract_match_snippet, extract_raw_description, plain_text
from .official_pricing import official_reference_for
from .pricing import MIN_TRUSTED_PRICE, is_trusted_price, low_price_warning, price_median
from .source_health import source_health
from .source_platform import (
    get_disabled_source_platforms,
    public_https_url_or_empty,
    public_source_platform,
    public_source_platform_column,
    source_kind,
    source_kind_label,
    source_platform_filter_values,
    source_platform_label,
)

if TYPE_CHECKING:
    # Imported lazily inside list_public_shops() to avoid a circular import at
    # module load; declared here so the return annotation resolves for type
    # checkers and get_type_hints().
    from ..schemas import ShopListResponse


DEFAULT_OFFER_PAGE_SIZE = 30
PRICE_CURRENCY = "CNY"


class SnapshotNotFoundError(LookupError):
    def __init__(self, snapshot_id: int):
        super().__init__(f"published snapshot {snapshot_id} not found")
        self.snapshot_id = snapshot_id


@dataclass(frozen=True, slots=True)
class OfferFilters:
    search: str = ""
    source_platform: str = ""
    delivery_type: str = ""
    service_period: str = ""
    warranty: str = ""
    auto_delivery: bool | None = None
    updated_within_hours: int | None = None
    comparable: bool | None = None
    exclude: str = ""
    in_stock: bool = False
    min_price: Decimal | None = None
    max_price: Decimal | None = None
    sort: str = ""


def _plain_text(value: Any, limit: int = 4000) -> str:
    return plain_text(value, limit)


def _raw_decimal(value: Any) -> Decimal | None:
    if value in (None, ""):
        return None
    try:
        result = Decimal(str(value)).quantize(Decimal("0.01"))
    except (InvalidOperation, ValueError):
        return None
    return result if result.is_finite() and result > 0 else None


def _fresh_cutoff() -> datetime:
    return datetime.now(timezone.utc) - timedelta(hours=get_settings().stale_offer_hours)


def _as_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _snapshot_cutoff(db: Session, snapshot: CatalogSnapshot | None) -> datetime:
    """Use a fixed publication-time window for historical snapshots."""
    current = get_current_snapshot(db)
    if (
        snapshot is not None
        and snapshot.published_at is not None
        and (current is None or snapshot.id != current.id)
    ):
        reference = _as_utc(snapshot.published_at)
        return reference - timedelta(hours=get_settings().stale_offer_hours)
    return _fresh_cutoff()


class _CurrentSnapshotCache:
    """Short-TTL process cache for the published-snapshot pointer.

    Every public request resolves the current snapshot before doing any real
    work, so this row is the single hottest read in the API. The cached value is
    a detached copy: callers only read ``id`` and ``published_at``, and a
    detached instance cannot keep a session or a connection alive.

    Entries are keyed by the bound engine so separate databases in one process
    (tests, or a replica read path) never share a pointer.
    """

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._entries: dict[int, tuple[float, CatalogSnapshot | None]] = {}

    @staticmethod
    def _engine_key(db: Session) -> int:
        bind = db.get_bind()
        return id(getattr(bind, "engine", bind))

    def get(self, db: Session, ttl_seconds: float) -> CatalogSnapshot | None:
        if ttl_seconds <= 0:
            return _query_current_snapshot(db)
        key = self._engine_key(db)
        moment = time.monotonic()
        with self._lock:
            entry = self._entries.get(key)
            if entry is not None and moment - entry[0] <= ttl_seconds:
                return entry[1]
        # The query runs outside the lock: two requests may race here, but both
        # issue the same bounded indexed read and store the same answer.
        detached = _detached_snapshot(_query_current_snapshot(db))
        with self._lock:
            self._entries[key] = (moment, detached)
        return detached

    def clear(self) -> None:
        with self._lock:
            self._entries.clear()


def _detached_snapshot(snapshot: CatalogSnapshot | None) -> CatalogSnapshot | None:
    if snapshot is None:
        return None
    return CatalogSnapshot(
        id=snapshot.id,
        source=snapshot.source,
        offer_count=snapshot.offer_count,
        published_at=snapshot.published_at,
    )


def _query_current_snapshot(db: Session) -> CatalogSnapshot | None:
    return db.scalar(
        select(CatalogSnapshot)
        .where(CatalogSnapshot.published_at.is_not(None))
        .order_by(CatalogSnapshot.id.desc())
        .limit(1)
    )


_current_snapshot_cache = _CurrentSnapshotCache()


class _BoundedTTLCache:
    """Thread-safe bounded LRU + TTL cache keyed by engine and snapshot id."""

    def __init__(self, *, maxsize: int = 256) -> None:
        self._maxsize = maxsize
        self._entries: OrderedDict[tuple, tuple[float, Any]] = OrderedDict()
        self._generation = 0
        self._lock = threading.Lock()

    def get(self, key: tuple, *, ttl_seconds: float) -> tuple[Any | None, int]:
        moment = time.monotonic()
        with self._lock:
            gen = self._generation
            if ttl_seconds <= 0:
                return None, gen
            entry = self._entries.get(key)
            if entry is None:
                return None, gen
            stored_at, value = entry
            if moment - stored_at > ttl_seconds:
                del self._entries[key]
                return None, gen
            self._entries.move_to_end(key)
            return value, gen

    def put(self, key: tuple, value: Any, *, expected_generation: int | None = None) -> bool:
        moment = time.monotonic()
        with self._lock:
            if expected_generation is not None and self._generation != expected_generation:
                return False
            self._entries[key] = (moment, value)
            self._entries.move_to_end(key)
            while len(self._entries) > self._maxsize:
                self._entries.popitem(last=False)
            return True

    def clear(self) -> None:
        with self._lock:
            self._generation += 1
            self._entries.clear()


_meta_cache = _BoundedTTLCache(maxsize=32)
_catalog_groups_cache = _BoundedTTLCache(maxsize=256)
_product_detail_cache = _BoundedTTLCache(maxsize=256)
_shop_detail_cache = _BoundedTTLCache(maxsize=256)
_offer_activity_cache = _BoundedTTLCache(maxsize=512)
# Shop signals are independent of offer pagination and clicks, so they are kept
# apart from _shop_detail_cache (which every recorded click clears).
_shop_signals_cache = _BoundedTTLCache(maxsize=512)
# Completed-week reports and their week-end price windows are effectively
# immutable, so they use a long TTL instead of the short public read TTL.
_weekly_report_cache = _BoundedTTLCache(maxsize=128)
WEEKLY_REPORT_CACHE_TTL_SECONDS = 3600.0


def _engine_cache_key(db: Session) -> int:
    bind = db.get_bind()
    return id(getattr(bind, "engine", bind))


def clear_click_read_caches() -> None:
    """Drop read caches that include click/activity counters after a recorded click."""
    _shop_detail_cache.clear()
    _offer_activity_cache.clear()


def clear_public_read_caches() -> None:
    """Drop all bounded public read caches (tests, admin mutations, snapshot updates)."""
    _meta_cache.clear()
    _catalog_groups_cache.clear()
    _product_detail_cache.clear()
    _shop_signals_cache.clear()
    _weekly_report_cache.clear()
    clear_click_read_caches()


def get_cached_meta(db: Session, key: tuple) -> tuple[Any | None, int]:
    ttl = float(get_settings().public_read_cache_ttl_seconds)
    return _meta_cache.get((_engine_cache_key(db), *key), ttl_seconds=ttl)


def put_cached_meta(db: Session, key: tuple, value: Any, *, generation: int | None = None) -> bool:
    if get_settings().public_read_cache_ttl_seconds > 0:
        return _meta_cache.put((_engine_cache_key(db), *key), value, expected_generation=generation)
    return False


def get_cached_weekly_report(db: Session, key: tuple) -> tuple[Any | None, int]:
    ttl = WEEKLY_REPORT_CACHE_TTL_SECONDS if get_settings().public_read_cache_ttl_seconds > 0 else 0
    return _weekly_report_cache.get((_engine_cache_key(db), *key), ttl_seconds=ttl)


def put_cached_weekly_report(db: Session, key: tuple, value: Any, *, generation: int | None = None) -> bool:
    if get_settings().public_read_cache_ttl_seconds > 0:
        return _weekly_report_cache.put((_engine_cache_key(db), *key), value, expected_generation=generation)
    return False


def get_cached_offer_activity(db: Session, key: tuple) -> tuple[Any | None, int]:
    ttl = min(15.0, float(get_settings().public_read_cache_ttl_seconds))
    return _offer_activity_cache.get((_engine_cache_key(db), *key), ttl_seconds=ttl)


def put_cached_offer_activity(db: Session, key: tuple, value: Any, *, generation: int | None = None) -> bool:
    if get_settings().public_read_cache_ttl_seconds > 0:
        return _offer_activity_cache.put((_engine_cache_key(db), *key), value, expected_generation=generation)
    return False


def clear_current_snapshot_cache() -> None:
    """Drop the cached snapshot pointer (tests and publisher hooks)."""
    _current_snapshot_cache.clear()
    clear_public_read_caches()


def get_current_snapshot(db: Session) -> CatalogSnapshot | None:
    return _current_snapshot_cache.get(db, get_settings().current_snapshot_cache_ttl_seconds)


def _snapshot_for_query(db: Session, snapshot_id: int | None = None) -> CatalogSnapshot | None:
    if snapshot_id is not None:
        snapshot = db.scalar(
            select(CatalogSnapshot).where(
                CatalogSnapshot.id == snapshot_id,
                CatalogSnapshot.published_at.is_not(None),
            )
        )
        if snapshot is None:
            raise SnapshotNotFoundError(snapshot_id)
        return snapshot
    return get_current_snapshot(db)


def get_snapshot(db: Session, snapshot_id: int | None = None) -> CatalogSnapshot | None:
    return _snapshot_for_query(db, snapshot_id)


def _base_public_offer_query(
    db: Session,
    *,
    include_details: bool = True,
    join_raw_product: bool = True,
    snapshot: CatalogSnapshot | None = None,
    cutoff: datetime | None = None,
):
    disabled_platforms = get_disabled_source_platforms()
    conditions = [
        Offer.active.is_(True),
        Offer.approved.is_(True),
        or_(Offer.hidden_reason.is_(None), func.trim(Offer.hidden_reason) == ""),
        Offer.product_id.is_not(None),
        or_(Offer.price.is_(None), Offer.price > 0),
        Shop.is_visible.is_(True),
        Offer.observed_at >= (cutoff or (_snapshot_cutoff(db, snapshot) if snapshot is not None else _fresh_cutoff())),
    ]
    if disabled_platforms:
        conditions.append(Shop.platform.notin_(disabled_platforms))
    stmt = (
        select(Offer)
        .join(Shop, Offer.shop_id == Shop.id)
    )
    if include_details or join_raw_product:
        stmt = stmt.join(RawProduct, Offer.raw_product_id == RawProduct.id)
    stmt = stmt.where(*conditions)
    # Live detail reads must resolve the published pointer in the same SQL
    # statement as their offers. A publisher can move offers to a new snapshot
    # while this API worker still has the previous pointer cached.
    snapshot_id = snapshot.id if snapshot is not None else (
        select(CatalogSnapshot.id)
        .where(CatalogSnapshot.published_at.is_not(None))
        .order_by(CatalogSnapshot.id.desc())
        .limit(1)
        .scalar_subquery()
    )
    stmt = stmt.where(Offer.snapshot_id == snapshot_id)
    if include_details:
        stmt = stmt.options(contains_eager(Offer.shop), contains_eager(Offer.raw_product))
    return stmt


def _json_text_nonempty(column, key: str, dialect_name: str):
    val_text = column[key].as_string()
    if dialect_name == "postgresql":
        is_str = func.json_typeof(column[key]) == "string"
    else:
        is_str = func.json_type(column, f"$.{key}") == "text"
    return and_(is_str, func.length(func.trim(func.coalesce(val_text, ""))) > 0)


def _raw_meta_columns(dialect_name: str):
    """Project lightweight scalar fields from raw_json so list reads skip large JSON blobs."""
    return (
        or_(
            func.length(func.trim(func.coalesce(RawProduct.description_text, ""))) > 0,
            _json_text_nonempty(RawProduct.raw_json, "description", dialect_name),
            _json_text_nonempty(RawProduct.raw_json, "content", dialect_name),
        ).label("_has_text_desc"),
        RawProduct.raw_json["goods_type"].as_string().label("_raw_goods_type"),
        RawProduct.raw_json["market_price"].as_string().label("_raw_market_price"),
        RawProduct.raw_json["description_images"].as_string().label("_raw_desc_images"),
    )


def _slim_raw_product_option(*, need_description_text: bool = False):
    option = contains_eager(Offer.raw_product).defer(RawProduct.raw_json)
    if not need_description_text:
        option = option.defer(RawProduct.description_text)
    return option


def _extract_raw_meta(row: Any) -> dict[str, Any]:
    raw_images = row._raw_desc_images
    if isinstance(raw_images, str):
        try:
            raw_images = json.loads(raw_images)
        except (ValueError, TypeError):
            raw_images = []
    return {
        "has_text_desc": bool(row._has_text_desc),
        "goods_type": row._raw_goods_type,
        "market_price": row._raw_market_price,
        "description_images": raw_images if isinstance(raw_images, list) else [],
    }


def _load_slim_offers_by_ids(
    db: Session,
    offer_ids: Sequence[int],
    *,
    snapshot: CatalogSnapshot | None = None,
    cutoff: datetime | None = None,
    need_description_text: bool = False,
) -> dict[int, tuple[Offer, dict[str, Any]]]:
    if not offer_ids:
        return {}
    dialect_name = db.get_bind().dialect.name
    detail_stmt = (
        _base_public_offer_query(db, include_details=False, join_raw_product=True, snapshot=snapshot, cutoff=cutoff)
        .where(Offer.id.in_(offer_ids))
        .options(contains_eager(Offer.shop), _slim_raw_product_option(need_description_text=need_description_text))
        .add_columns(*_raw_meta_columns(dialect_name))
    )
    return {row.Offer.id: (row.Offer, _extract_raw_meta(row)) for row in db.execute(detail_stmt).unique()}


def _literal_pattern(value: str) -> str:
    return "%" + value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"


_MAILBOX_WORDS = {
    "邮箱": "", "电子邮箱": "", "邮件": "", "电子邮件": "", "email": "", "e-mail": "", "mailbox": "",
    "icloud": "email-icloud", "google邮箱": "email-gmail", "谷歌邮件": "email-gmail",
    "microsoft邮箱": "email-outlook", "学校邮箱": "email-education",
    **{alias: slug for alias, slug in PRODUCT_ALIASES.items() if slug.startswith("email-")},
}
_FINISHED_ACCOUNT = re.compile(r"(?<![半非无])(?<!不是)(?<!不含)(?<!没有)成品(?:账号|帐号|账户|号)(?!小?店|商城)")


def _account_search_scope(stmt, query: str, scope: str):
    """Use item identity for mailbox searches and delivery type for finished accounts."""
    query, finished = _FINISHED_ACCOUNT.subn(" ", query)
    query = re.sub(r"(谷歌|google|微软|microsoft|edu|教育|学校)\s+(?=邮箱|邮件)", r"\1", query)
    words = query.split()
    mail_words = {}
    remaining = []
    for word in words:
        name = re.sub(r"(?:账号|帐号|账户)$", "", word)
        if name not in _MAILBOX_WORDS and name.endswith("邮箱"):
            prefix = name[:-2]
            if prefix in _MAILBOX_WORDS:
                name = prefix
            else:
                remaining.append(prefix)
                name = "邮箱"
        if name in _MAILBOX_WORDS:
            mail_words[word] = _MAILBOX_WORDS[name]
        else:
            remaining.append(word)
    if not (mail_words or finished):
        return stmt, words

    mailbox_scope = scope == "邮箱" or scope.startswith("email-")
    mailbox_products = select(Product.id).where(Product.platform == "邮箱").correlate(None)
    if finished:
        stmt = stmt.where(Offer.delivery_type == "finished_account")

    # An explicitly named account or service can specify its login mailbox.
    brands = {BRAND_ALIASES[word] for word in remaining if word in BRAND_ALIASES}
    if "codex" in remaining:
        brands.add("OpenAI")
    named_products = {PRODUCT_ALIASES[word] for word in remaining if word in PRODUCT_ALIASES}
    verification = any(word in {"接码", "接马", "验证码", "短信验证"} for word in remaining)
    if mail_words and not (brands or named_products or verification or (scope and not mailbox_scope)):
        stmt = stmt.where(Offer.product_id.in_(mailbox_products))
        slugs = set(mail_words.values()) - {""}
        if len(slugs) > 1:
            return stmt.where(false()), []
        if slugs:
            stmt = stmt.where(Offer.product_id.in_(select(Product.id).where(Product.slug.in_(slugs)).correlate(None)))
        return stmt, [word for word in remaining if word not in {"账号", "帐号", "账户"}]

    if verification and mail_words and not scope:
        stmt = stmt.where(Offer.product_id.in_(select(Product.id).where(Product.platform == "接码 / 验证").correlate(None)))
    elif brands:
        stmt = stmt.where(Offer.product_id.in_(select(Product.id).where(Product.platform.in_(brands)).correlate(None)))
    if (finished or named_products) and not mailbox_scope:
        stmt = stmt.where(Offer.product_id.not_in(mailbox_products))
    for word, slug in mail_words.items():
        # In an account search the provider describes delivery. A provider in
        # the shop name alone is not evidence that this account uses its mail.
        variants = [alias for alias, target in _MAILBOX_WORDS.items() if target == slug]
        stmt = stmt.where(or_(*(
            field.ilike(_literal_pattern(term), escape="\\")
            for term in {word, *variants}
            for field in (RawProduct.original_name, RawProduct.description_text)
        )))
    return stmt, remaining


_SEARCH_ALIASES: dict[str, tuple[str, ...]] = {
    "openai": ("openai", "chatgpt", "codex"),
    "gpt": ("chatgpt", "gpt"),
    "chatgpt": ("chatgpt", "gpt"),
    "claude": ("claude", "克劳德"),
    "克劳德": ("claude", "克劳德"),
    "谷歌": ("gemini", "google ai", "google one ai"),
    "谷歌ai": ("gemini", "google ai", "google one ai"),
    "google": ("gemini", "google ai", "google one ai"),
    "gemini": ("gemini", "google ai", "google one ai", "谷歌 ai", "谷歌ai"),
    "grok": ("grok", "supergrok", "xai"),
    "supergrok": ("supergrok", "super grok", "grok"),
    "cdk": ("cdk", "cdkey", "cd-key", "卡密", "兑换码", "激活码"),
    "cdkey": ("cdk", "cdkey", "cd-key", "卡密", "兑换码", "激活码"),
    "cd-key": ("cdk", "cdkey", "cd-key", "卡密", "兑换码", "激活码"),
    "卡密": ("卡密", "cdk", "cdkey", "兑换码", "激活码"),
    "兑换码": ("兑换码", "cdk", "cdkey", "卡密", "激活码"),
    "激活码": ("激活码", "cdk", "cdkey", "兑换码", "卡密"),
    "反重力": ("反重力", "antigravity"),
    "antigravity": ("antigravity", "反重力"),
    "2fa": ("2fa", "二步验证", "两步验证", "双重验证", "totp"),
    "苹果": ("苹果", "apple"),
    "apple": ("apple", "苹果"),
}
_BRAND_SEARCH_ALIASES: dict[str, str] = {"推特": "X", "twitter": "X", "xai": "Grok", "x.ai": "Grok"}
_SEARCH_SEPARATORS_RE = re.compile(r"[，。、；：！？【】（）()「」『』|/·]+")
_CJK_RE = re.compile(r"[\u4e00-\u9fff]")
_ASCII_LETTER_RE = re.compile(r"[a-z]")
_MIXED_BOUNDARY_RE = re.compile(r"(?<=[\u4e00-\u9fff])(?=[a-z0-9])|(?<=[a-z0-9])(?=[\u4e00-\u9fff])")
_MAX_SEARCH_TERMS = 8
_EXCLUDE_SPLIT_RE = re.compile(r"[,，;\n]+")


def _normalize_text_query(query: str) -> str:
    """Generic NFKC/casefold/punctuation normalization without product-alias rewrites."""
    normalized = unicodedata.normalize("NFKC", query).casefold()
    normalized = re.sub(r"[\u200b-\u200d\ufeff]", "", normalized)
    return _SEARCH_SEPARATORS_RE.sub(" ", normalized)


def _normalize_search_query(query: str) -> str:
    normalized = _normalize_text_query(query)
    # Treat a multiword brand name as one term, rather than requiring a
    # standalone "ai" match on a product whose canonical name is Gemini.
    return re.sub(r"(?<!\w)(?:谷歌\s+ai|google\s+(?:one\s+)?ai)(?!\w)", "gemini", normalized)


def _split_mixed_term(term: str) -> list[str]:
    """Split mixed CJK+ASCII terms such as '真机cdk' into ['真机', 'cdk']."""
    if (
        not term
        or term in _SEARCH_ALIASES
        or term in _BRAND_SEARCH_ALIASES
        or term in BRAND_ALIASES
        or term in PRODUCT_ALIASES
        or any(ch in term for ch in ("%", "_", "\\"))
    ):
        return [term]
    if not (_CJK_RE.search(term) and _ASCII_LETTER_RE.search(term)):
        return [term]
    raw_parts = [part for part in _MIXED_BOUNDARY_RE.split(term) if part]
    if len(raw_parts) <= 1:
        return [term]
    merged: list[str] = []
    idx = 0
    while idx < len(raw_parts):
        part = raw_parts[idx]
        if part.isdigit() and idx + 1 < len(raw_parts) and _CJK_RE.search(raw_parts[idx + 1]):
            merged.append(part + raw_parts[idx + 1])
            idx += 2
        else:
            merged.append(part)
            idx += 1
    if len(merged) <= 1:
        return [term]
    if any(not _CJK_RE.search(part) and len(part) < 2 for part in merged):
        return [term]
    return merged


def _expand_search_terms(terms: Iterable[str]) -> list[tuple[str, tuple[str, ...]]]:
    expanded: list[str] = []
    for raw_term in terms:
        for part in _split_mixed_term(raw_term):
            if part and part not in expanded:
                expanded.append(part)
            if len(expanded) >= _MAX_SEARCH_TERMS:
                break
        if len(expanded) >= _MAX_SEARCH_TERMS:
            break
    return [
        (term, tuple(dict.fromkeys((term, *_SEARCH_ALIASES.get(term, ())))))
        for term in expanded
    ]


def _search_term_conditions(term: str, variants: tuple[str, ...], *, db: Session | None = None):
    product_matches = [
        field.ilike(_literal_pattern(variant), escape="\\")
        for variant in variants for field in (Product.display_name, Product.slug, Product.platform)
    ]
    for variant in variants:
        compact = variant.replace(" ", "").replace("-", "")
        if len(compact) >= 3 and re.fullmatch(r"[a-z0-9.]+", compact):
            product_matches.extend(
                func.replace(func.replace(field, " ", ""), "-", "").ilike(_literal_pattern(compact), escape="\\")
                for field in (Product.display_name, Product.slug, Product.platform)
            )
    if term in _BRAND_SEARCH_ALIASES:
        product_matches.append(Product.platform == _BRAND_SEARCH_ALIASES[term])
    direct_clauses: list[Any] = []
    if db is not None:
        product_ids = tuple(db.scalars(select(Product.id).where(or_(*product_matches))))
        if product_ids:
            direct_clauses.append(Offer.product_id.in_(product_ids))
        shop_matches = [
            field.ilike(_literal_pattern(variant), escape="\\")
            for variant in variants for field in (Shop.name, Shop.custom_name)
        ]
        shop_ids = tuple(db.scalars(select(Shop.id).where(or_(*shop_matches))))
        if shop_ids:
            direct_clauses.append(Offer.shop_id.in_(shop_ids))
        direct_clauses.extend(
            RawProduct.original_name.ilike(_literal_pattern(variant), escape="\\")
            for variant in variants
        )
    else:
        matching_products = select(Product.id).where(or_(*product_matches)).correlate(None)
        direct_clauses.append(Offer.product_id.in_(matching_products))
        direct_clauses.extend(
            field.ilike(_literal_pattern(variant), escape="\\")
            for variant in variants for field in (RawProduct.original_name, Shop.name, Shop.custom_name)
        )
    direct_cond = or_(*direct_clauses)
    desc_cond = or_(*(
        RawProduct.description_text.ilike(_literal_pattern(variant), escape="\\")
        for variant in variants
    ))
    return direct_cond, desc_cond


def _prepare_search(stmt, query: str, scope: str = "", *, db: Session | None = None):
    normalized = _normalize_search_query(query)
    stmt, raw_terms = _account_search_scope(stmt, normalized, scope)
    term_pairs = _expand_search_terms(raw_terms)
    direct_conditions = []
    for term, variants in term_pairs:
        direct_cond, desc_cond = _search_term_conditions(term, variants, db=db)
        direct_conditions.append(direct_cond)
        stmt = stmt.where(or_(direct_cond, desc_cond))
    if not direct_conditions:
        match_rank_expr = literal(0)
    else:
        direct_hits = sum(case((cond, 1), else_=0) for cond in direct_conditions)
        match_rank_expr = case(
            (direct_hits >= len(direct_conditions), 0),
            (direct_hits > 0, 1),
            else_=2,
        )
    snippet_groups = [variants for _, variants in term_pairs]
    return stmt, match_rank_expr, snippet_groups


def _search_snippet_groups(query: str, scope: str = "") -> list[tuple[str, ...]]:
    if not query or not query.strip():
        return []
    normalized = _normalize_search_query(query)
    normalized, _ = _FINISHED_ACCOUNT.subn(" ", normalized)
    normalized = re.sub(r"(谷歌|google|微软|microsoft|edu|教育|学校)\s+(?=邮箱|邮件)", r"\1", normalized)
    return [variants for _, variants in _expand_search_terms(normalized.split())]


def _apply_search(stmt, query: str, scope: str = "", *, db: Session | None = None):
    # AND between words, OR between fields/brand aliases/description. Wildcards are literal.
    stmt, _, _ = _prepare_search(stmt, query, scope, db=db)
    return stmt


def _normalize_sort(value: str) -> str:
    cleaned = (value or "").strip().casefold()
    if cleaned in {"price", "price_asc"}:
        return "price_asc"
    if cleaned in {"price_desc", "updated", "heat", "relevance"}:
        return cleaned
    return "default"


def _apply_offer_filters(
    stmt,
    filters: OfferFilters,
    search_scope: str = "",
    *,
    apply_search: bool = True,
    db: Session | None = None,
):
    if apply_search and filters.search:
        stmt = _apply_search(stmt, filters.search, search_scope, db=db)
    if filters.source_platform:
        stmt = stmt.where(public_source_platform_column(Shop.platform, Shop.source_url).in_(source_platform_filter_values(filters.source_platform)))
    if filters.delivery_type == "account":
        stmt = stmt.where(Offer.delivery_type.in_(("finished_account", "semi_finished_account")))
    elif filters.delivery_type:
        stmt = stmt.where(Offer.delivery_type == filters.delivery_type)
    if filters.service_period:
        stmt = stmt.where(Offer.service_period == filters.service_period)
    if filters.warranty == "covered":
        stmt = stmt.where(Offer.warranty.notin_(("none", "unknown")))
    elif filters.warranty:
        stmt = stmt.where(Offer.warranty == filters.warranty)
    if filters.auto_delivery is not None:
        stmt = stmt.where(Offer.auto_delivery == filters.auto_delivery)
    if filters.updated_within_hours is not None:
        cutoff = datetime.now(timezone.utc) - timedelta(hours=filters.updated_within_hours)
        stmt = stmt.where(Offer.observed_at >= cutoff)
    if filters.comparable is not None:
        stmt = stmt.where(Offer.is_comparable == filters.comparable)
    if filters.in_stock:
        stmt = stmt.where(Offer.stock_status == "in_stock")
    if filters.min_price is not None or filters.max_price is not None:
        stmt = stmt.where(Offer.currency == PRICE_CURRENCY)
    if filters.min_price is not None:
        stmt = stmt.where(Offer.price >= filters.min_price)
    if filters.max_price is not None:
        stmt = stmt.where(Offer.price <= filters.max_price)
    exclude_terms = [value.strip() for value in _EXCLUDE_SPLIT_RE.split(filters.exclude) if value.strip()][:10]
    for term in exclude_terms:
        stmt = stmt.where(not_(RawProduct.original_name.ilike(_literal_pattern(term), escape="\\")))
    return stmt


def _offer_ordering(sort: str = "default", match_rank_expr=None):
    mode = _normalize_sort(sort)
    stock_rank = case((Offer.stock_status == "in_stock", 0), else_=1)
    currency_rank = case((Offer.currency == PRICE_CURRENCY, 0), else_=1)
    price_missing_rank = case((Offer.price.is_(None), 1), else_=0)
    if mode == "price_desc":
        return (
            stock_rank,
            currency_rank,
            Offer.currency.asc(),
            price_missing_rank,
            Offer.price.desc(),
            Offer.observed_at.desc(),
            Offer.id.asc(),
        )
    if mode == "updated":
        return (
            stock_rank,
            Offer.observed_at.desc(),
            price_missing_rank,
            Offer.price.asc(),
            Offer.id.asc(),
        )
    if mode == "heat":
        return (
            stock_rank,
            func.coalesce(Offer.click_count, 0).desc(),
            currency_rank,
            price_missing_rank,
            Offer.price.asc(),
            Offer.observed_at.desc(),
            Offer.id.asc(),
        )
    if match_rank_expr is not None and mode in {"default", "relevance"}:
        return (
            stock_rank,
            match_rank_expr,
            currency_rank,
            Offer.currency.asc(),
            price_missing_rank,
            Offer.price.asc(),
            Offer.observed_at.desc(),
            Offer.id.asc(),
        )
    return (
        stock_rank,
        currency_rank,
        Offer.currency.asc(),
        price_missing_rank,
        Offer.price.asc(),
        Offer.observed_at.desc(),
        Offer.id.asc(),
    )


def _group_offer_ordering():
    return (
        case((Offer.currency == PRICE_CURRENCY, 0), else_=1),
        Offer.currency.asc(),
        case((Offer.price.is_(None), 1), else_=0),
        Offer.price.asc(),
        case((Offer.stock_status == "in_stock", 0), else_=1),
        Offer.observed_at.desc(),
        Offer.id.asc(),
    )


def _offer_sort_key(offer: Offer | Row):
    return (
        offer.stock_status != "in_stock",
        not offer.is_comparable,
        offer.currency != PRICE_CURRENCY,
        offer.currency,
        offer.price is None,
        offer.price if offer.price is not None else Decimal("0"),
        -offer.observed_at.timestamp(),
        offer.id,
    )


def _low_price_warning(price: Decimal | None, median_price: Decimal | None, currency: str) -> str | None:
    return low_price_warning(price, median_price, currency)


def _description_images(raw_json: dict) -> list[str]:
    values = raw_json.get("description_images")
    if not isinstance(values, list):
        return []
    # Only the platform's public image CDN is supported; never render raw HTML.
    return list(dict.fromkeys(value for value in values if isinstance(value, str)
        and value.startswith("https://img.kmdian.com/") and len(value) <= 2000
        and public_https_url_or_empty(value)))[:12]


def _offer_public(
    offer: Offer,
    *,
    include_description: bool = False,
    median_price: Decimal | None = None,
    product: Product | None = None,
    search_term_groups: Sequence[tuple[str, ...]] = (),
    direct_context_extra: str = "",
    raw_meta: dict[str, Any] | None = None,
) -> OfferPublic:
    if raw_meta is not None and not include_description:
        has_text_desc = bool(raw_meta.get("has_text_desc"))
        desc_images = _description_images({"description_images": raw_meta.get("description_images")})
        goods_type_raw = raw_meta.get("goods_type")
        market_price_raw = raw_meta.get("market_price")
        description = ""
        stored_desc = (getattr(offer.raw_product, "description_text", "") or "") if (search_term_groups and has_text_desc) else ""
        raw_json: dict[str, Any] = {}
    else:
        raw_json = offer.raw_product.raw_json if isinstance(offer.raw_product.raw_json, dict) else {}
        stored_desc = getattr(offer.raw_product, "description_text", "") or ""
        raw_description = raw_json.get("description")
        raw_content = raw_json.get("content")
        description = (stored_desc or extract_raw_description(raw_json)) if include_description else ""
        has_text_desc = (
            bool(stored_desc)
            or (isinstance(raw_description, str) and bool(raw_description.strip()))
            or (isinstance(raw_content, str) and bool(raw_content.strip()))
        )
        desc_images = _description_images(raw_json)
        goods_type_raw = raw_json.get("goods_type")
        market_price_raw = raw_json.get("market_price")
    shop_display_name = offer.shop.custom_name or offer.shop.name or offer.shop.token
    match_snippet = ""
    match_terms: list[str] = []
    if search_term_groups and has_text_desc:
        desc_for_snippet = stored_desc or (extract_raw_description(raw_json) if raw_json else "")
        visible_product = product.display_name if product and product.is_visible else direct_context_extra
        direct_context = " ".join(part for part in (visible_product, offer.raw_product.original_name, shop_display_name) if part)
        match_snippet, match_terms = extract_match_snippet(
            desc_for_snippet,
            search_term_groups,
            title=direct_context,
        )
    warning = _low_price_warning(offer.price, median_price, offer.currency)
    return OfferPublic(
        id=offer.id,
        product_slug=product.slug if product and product.is_visible else "",
        product_name=product.display_name if product and product.is_visible else "",
        shop_token=offer.shop.token,
        shop_name=shop_display_name,
        source_platform=public_source_platform(offer.shop.platform, offer.shop.source_url),
        source_platform_label=source_platform_label(offer.shop.platform, offer.shop.source_url),
        source_kind=source_kind(offer.shop.platform),
        source_kind_label=source_kind_label(source_kind(offer.shop.platform)),
        original_name=offer.raw_product.original_name,
        original_category=_plain_text(offer.raw_product.original_category, 300),
        original_description=description if include_description else "",
        description_images=desc_images if include_description else [],
        description_available=has_text_desc or bool(desc_images),
        match_snippet=match_snippet,
        match_terms=match_terms,
        goods_type=_plain_text(goods_type_raw, 120),
        price=offer.price,
        market_price=_raw_decimal(market_price_raw),
        currency=offer.currency,
        stock_count=offer.stock_count,
        stock_status=offer.stock_status,
        auto_delivery=offer.auto_delivery,
        tags=offer.tags or [],
        risk_flags=offer.risk_flags or [],
        delivery_type=offer.delivery_type or "unknown",
        is_comparable=bool(offer.is_comparable),
        service_period=offer.service_period or "unknown",
        warranty=offer.warranty or "unknown",
        use_scenarios=offer.use_scenarios or [],
        item_fingerprint=offer.item_fingerprint or f"offer-{offer.id}",
        low_price_warning=warning,
        is_trusted_price=bool(offer.is_comparable) and is_trusted_price(offer.price, median_price),
        source_health=asdict(source_health(offer.shop)),
        source_url=public_https_url_or_empty(offer.source_url),
        click_count=int(getattr(offer, "click_count", 0) or 0),
        first_seen_at=offer.raw_product.first_seen_at,
        last_seen_at=offer.raw_product.last_seen_at,
        observed_at=offer.observed_at,
    )


def _median_key(offer: Offer | Row) -> tuple[int | None, str, str]:
    return offer.product_id, offer.delivery_type or "unknown", offer.currency or PRICE_CURRENCY


def _median_prices(offers: Iterable[Offer | Row], *, comparable_only: bool = False) -> dict[tuple[int | None, str, str], Decimal]:
    grouped: dict[tuple[int | None, str, str], list[Decimal]] = defaultdict(list)
    for offer in offers:
        if comparable_only and not offer.is_comparable:
            continue
        if offer.stock_status == "in_stock" and offer.price is not None and offer.price > 0:
            grouped[_median_key(offer)].append(offer.price)
    return {
        key: median_price
        for key, values in grouped.items()
        if (median_price := price_median(values)) is not None
    }


def _is_trusted_offer(offer: Offer | Row, medians: dict[tuple[int | None, str, str], Decimal]) -> bool:
    return (
        offer.stock_status == "in_stock"
        and bool(offer.is_comparable)
        and is_trusted_price(offer.price, medians.get(_median_key(offer)))
    )


def _trusted_offer_sort_key(offer: Offer | Row, medians: dict[tuple[int | None, str, str], Decimal] | None = None):
    return _offer_sort_key(offer)


def _group_offers(
    offers: Iterable[Offer | Row],
    medians: dict[tuple[int | None, str, str], Decimal] | None = None,
    *,
    sort: str = "default",
    use_relevance: bool = False,
) -> list[tuple[str, list[Offer | Row]]]:
    grouped: dict[str, list[Offer | Row]] = defaultdict(list)
    for offer in offers:
        grouped[offer.item_fingerprint or f"offer-{offer.id}"].append(offer)
    mode = _normalize_sort(sort)

    def _rep_key(offer: Offer | Row):
        rank = int(getattr(offer, "match_rank", 0) or 0) if use_relevance and mode in {"default", "relevance"} else 0
        return (
            offer.stock_status != "in_stock",
            rank,
            not offer.is_comparable,
            offer.currency != PRICE_CURRENCY,
            offer.currency,
            offer.price is None,
            offer.price if offer.price is not None else Decimal("0"),
            -offer.observed_at.timestamp(),
            offer.id,
        )

    groups = [
        (fingerprint, sorted(group, key=_rep_key))
        for fingerprint, group in grouped.items()
    ]

    def _group_sort_key(item: tuple[str, list[Offer | Row]]):
        _, group = item
        rep = group[0]
        stock_rank = rep.stock_status != "in_stock"
        comparable_rank = not rep.is_comparable
        currency_rank = rep.currency != PRICE_CURRENCY
        price_missing = rep.price is None
        price_val = rep.price if rep.price is not None else Decimal("0")
        latest_ts = max(o.observed_at.timestamp() for o in group)
        total_clicks = sum(int(getattr(o, "click_count", 0) or 0) for o in group)
        if mode == "price_desc":
            return (stock_rank, comparable_rank, currency_rank, rep.currency, price_missing, -price_val, -rep.observed_at.timestamp(), rep.id)
        if mode == "updated":
            return (stock_rank, -latest_ts, price_missing, price_val, rep.id)
        if mode == "heat":
            return (stock_rank, -total_clicks, comparable_rank, currency_rank, price_missing, price_val, -rep.observed_at.timestamp(), rep.id)
        if use_relevance and mode in {"default", "relevance"}:
            best_rank = min(int(getattr(o, "match_rank", 0) or 0) for o in group)
            return (stock_rank, best_rank, comparable_rank, currency_rank, rep.currency, price_missing, price_val, -rep.observed_at.timestamp(), rep.id)
        return _trusted_offer_sort_key(rep, medians)

    groups.sort(key=_group_sort_key)
    return groups


def _offer_statistics_query(stmt, *, match_rank_expr=None):
    """Read aggregation fields without materializing ORM graphs or descriptions."""
    columns = [
        Offer.id, Offer.product_id, Offer.shop_id, Offer.price, Offer.currency,
        Offer.stock_status, Offer.is_comparable, Offer.delivery_type,
        Offer.observed_at, Offer.item_fingerprint, Offer.click_count, Offer.tags,
    ]
    if match_rank_expr is not None:
        columns.append(match_rank_expr.label("match_rank"))
    return stmt.with_only_columns(*columns, maintain_column_froms=True)


def get_product_recommendations(
    db: Session,
    slug: str,
    *,
    snapshot: CatalogSnapshot | None = None,
    limit: int = 5,
) -> list[OfferPublic]:
    """Return trusted in-stock CNY quotes, with one representative per item."""
    product_id = db.scalar(select(Product.id).where(Product.slug == canonical_product_slug(slug), Product.is_visible.is_(True)))
    if product_id is None:
        return []
    snapshot = snapshot or get_current_snapshot(db)
    cutoff = _snapshot_cutoff(db, snapshot)
    stats_stmt = _offer_statistics_query(
        _base_public_offer_query(db, include_details=False, join_raw_product=False, snapshot=snapshot, cutoff=cutoff).where(
            Offer.product_id == product_id,
            Offer.is_comparable.is_(True),
            Offer.stock_status == "in_stock",
            Offer.currency == PRICE_CURRENCY,
            Offer.price.is_not(None),
            Offer.price > 0,
        )
    )
    offers = list(db.execute(stats_stmt))
    # Calculate trust before grouping so duplicate quotes retain the same
    # statistical weight as the product page's lowest-price calculation.
    medians = _median_prices(offers, comparable_only=True)
    trusted = [offer for offer in offers if _is_trusted_offer(offer, medians)]
    groups = _group_offers(trusted, medians)[:limit]
    rep_ids = [group[0].id for _, group in groups]
    loaded = _load_slim_offers_by_ids(db, rep_ids, snapshot=snapshot, cutoff=cutoff, need_description_text=False)
    items: list[OfferPublic] = []
    for _, group in groups:
        pair = loaded.get(group[0].id)
        if pair is None:
            continue
        rep, raw_meta = pair
        items.append(_offer_public(rep, median_price=medians.get(_median_key(rep)), raw_meta=raw_meta))
    return items


def _data_quality(offers: Sequence[Offer | Row], trusted: Sequence[Offer | Row], comparable: Sequence[Offer | Row]) -> tuple[int, str]:
    if not offers:
        return 0, "数据不足"
    source_count = len({offer.shop_id for offer in offers})
    comparable_count = len(comparable)
    trusted_ratio = len(trusted) / comparable_count if comparable_count else 0
    latest = max((offer.observed_at for offer in offers), default=None)
    freshness = 0
    if latest is not None:
        latest = latest if latest.tzinfo is not None else latest.replace(tzinfo=timezone.utc)
        age_hours = max(0.0, (datetime.now(timezone.utc) - latest).total_seconds() / 3600)
        freshness = 30 if age_hours <= 6 else 22 if age_hours <= 24 else 12 if age_hours <= 72 else 0
    score = round(45 * trusted_ratio + min(25, source_count * 5) + freshness)
    score = max(0, min(100, score))
    label = "充足" if score >= 80 else "一般" if score >= 55 else "有限"
    return score, label


class _TrendCache:
    """Thread-safe TTL + LRU cache for per-product price trend aggregation."""

    def __init__(self, *, maxsize: int = 256) -> None:
        self._maxsize = maxsize
        self._entries: OrderedDict[tuple, tuple[float, list[PriceTrendPoint]]] = OrderedDict()
        self._lock = threading.Lock()

    def get(self, key: tuple, *, ttl_seconds: float) -> list[PriceTrendPoint] | None:
        if ttl_seconds <= 0:
            return None
        moment = time.monotonic()
        with self._lock:
            entry = self._entries.get(key)
            if entry is None:
                return None
            stored_at, value = entry
            if moment - stored_at > ttl_seconds:
                del self._entries[key]
                return None
            self._entries.move_to_end(key)
            return value

    def put(self, key: tuple, value: list[PriceTrendPoint]) -> None:
        moment = time.monotonic()
        with self._lock:
            self._entries[key] = (moment, value)
            self._entries.move_to_end(key)
            while len(self._entries) > self._maxsize:
                self._entries.popitem(last=False)

    def clear(self) -> None:
        with self._lock:
            self._entries.clear()


_trend_cache = _TrendCache()


def clear_price_trend_cache() -> None:
    """Reset the in-process price trend cache (tests and admin tooling)."""
    _trend_cache.clear()


def _day_bucket_column(dialect_name: str):
    """UTC calendar-day bucketing expression usable in GROUP BY on both dialects."""
    if dialect_name == "postgresql":
        # timezone('UTC', timestamptz) renders the timestamp in UTC; date_trunc
        # then yields the UTC calendar day regardless of the session timezone.
        return func.date_trunc("day", func.timezone("UTC", OfferHistory.observed_at))
    # SQLite stores datetimes as UTC ISO text, so the date prefix is the UTC day.
    return func.substr(cast(OfferHistory.observed_at, Text), 1, 10)


def _bucket_datetime(value: Any) -> datetime:
    if isinstance(value, datetime):
        return value.astimezone(timezone.utc) if value.tzinfo else value.replace(tzinfo=timezone.utc)
    return datetime.strptime(str(value)[:10], "%Y-%m-%d").replace(tzinfo=timezone.utc)


def _weighted_median(pairs: list[tuple[Decimal, int]]) -> Decimal | None:
    """Median of a multiset given as (price, count) pairs, mirroring statistics.median."""
    ordered = sorted((price, count) for price, count in pairs if count > 0)
    total = sum(count for _, count in ordered)
    if total == 0:
        return None

    def value_at(position: int) -> Decimal:
        running = 0
        for price, count in ordered:
            running += count
            if position < running:
                return price
        return ordered[-1][0]

    if total % 2:
        return value_at(total // 2)
    return (value_at(total // 2 - 1) + value_at(total // 2)) / Decimal(2)


def _public_history_conditions(*, currency: str = PRICE_CURRENCY, source_platform: str = "") -> list[Any]:
    """Public visibility rules for offer_history reads (requires Offer, Shop and CatalogSnapshot joins)."""
    conditions: list[Any] = [
        Offer.approved.is_(True),
        or_(Offer.hidden_reason.is_(None), func.trim(Offer.hidden_reason) == ""),
        Shop.is_visible.is_(True),
        CatalogSnapshot.published_at.is_not(None),
        OfferHistory.currency == currency,
    ]
    if source_platform:
        conditions.append(public_source_platform_column(Shop.platform, Shop.source_url).in_(source_platform_filter_values(source_platform)))
    disabled_platforms = get_disabled_source_platforms()
    if disabled_platforms:
        conditions.append(Shop.platform.notin_(disabled_platforms))
    return conditions


def _comparable_price_histogram(
    db: Session,
    group_column: Any,
    conditions: Sequence[Any],
    *,
    key=lambda value: value,
    join_product: bool = False,
) -> dict[Any, dict[str, list[tuple[Decimal, int]]]]:
    """(group, delivery, price) -> count histogram of in-stock comparable history rows.

    The database collapses offer_history to one row per distinct price, so the
    Python side only sees a bounded histogram regardless of history volume.
    """
    delivery_column = func.coalesce(func.nullif(Offer.delivery_type, ""), "unknown")
    stmt = (
        select(
            group_column.label("group_key"),
            delivery_column.label("delivery_type"),
            OfferHistory.price.label("price"),
            func.count().label("price_count"),
        )
        .join(Offer, OfferHistory.offer_id == Offer.id)
        .join(Shop, Offer.shop_id == Shop.id)
        .join(CatalogSnapshot, Offer.snapshot_id == CatalogSnapshot.id)
    )
    if join_product:
        stmt = stmt.join(Product, Offer.product_id == Product.id)
    rows = db.execute(
        stmt.where(
            *conditions,
            Offer.is_comparable.is_(True),
            OfferHistory.stock_status == "in_stock",
            OfferHistory.price.is_not(None),
            OfferHistory.price > 0,
        ).group_by(group_column, delivery_column, OfferHistory.price)
    ).all()
    histogram: dict[Any, dict[str, list[tuple[Decimal, int]]]] = defaultdict(lambda: defaultdict(list))
    for row in rows:
        histogram[key(row.group_key)][row.delivery_type].append((row.price, int(row.price_count)))
    return histogram


def _trusted_lowest_and_median(
    delivery_prices: dict[str, list[tuple[Decimal, int]]],
) -> tuple[Decimal | None, Decimal | None]:
    """Trusted lowest price (per-delivery median anomaly rule) and overall median of one bucket."""
    trusted_lowest: Decimal | None = None
    for pairs in delivery_prices.values():
        delivery_median = _weighted_median(pairs)
        for price, _count in pairs:
            if is_trusted_price(price, delivery_median) and (trusted_lowest is None or price < trusted_lowest):
                trusted_lowest = price
    median_price = _weighted_median([pair for pairs in delivery_prices.values() for pair in pairs])
    return trusted_lowest, median_price


def _price_trend(
    db: Session,
    product_id: int,
    *,
    currency: str = PRICE_CURRENCY,
    source_platform: str = "",
    day_limit: int = 90,
) -> list[PriceTrendPoint]:
    """Daily price trend computed with database-side aggregation.

    offer_history grows without bound, so materializing one ORM object pair
    per record (the previous implementation) exhausted the API container's
    memory on busy days. The trend now collapses to one count row per day and
    one row per (day, delivery, price) group inside the database; the Python
    side only reconstructs medians from that bounded histogram. Results are
    cached per product and invalidated when the current snapshot changes.
    """
    snapshot = get_current_snapshot(db)
    ttl_seconds = float(get_settings().price_trend_cache_ttl_seconds)
    cache_key = (
        product_id,
        currency,
        source_platform,
        day_limit,
        snapshot.id if snapshot is not None else None,
    )
    cached = _trend_cache.get(cache_key, ttl_seconds=ttl_seconds)
    if cached is not None:
        return cached

    cutoff = datetime.now(timezone.utc) - timedelta(days=day_limit)
    conditions = [
        Offer.product_id == product_id,
        OfferHistory.observed_at >= cutoff,
        *_public_history_conditions(currency=currency, source_platform=source_platform),
    ]

    bucket = _day_bucket_column(db.get_bind().dialect.name)

    count_rows = db.execute(
        select(
            bucket.label("bucket"),
            func.count().label("observation_count"),
            func.sum(case((OfferHistory.stock_status == "in_stock", 1), else_=0)).label("in_stock_count"),
        )
        .join(Offer, OfferHistory.offer_id == Offer.id)
        .join(Shop, Offer.shop_id == Shop.id)
        .join(CatalogSnapshot, Offer.snapshot_id == CatalogSnapshot.id)
        .where(*conditions)
        .group_by(bucket)
    ).all()

    histogram = _comparable_price_histogram(db, bucket, conditions, key=_bucket_datetime)

    counts = {
        _bucket_datetime(row.bucket): (int(row.observation_count), int(row.in_stock_count or 0))
        for row in count_rows
    }

    result: list[PriceTrendPoint] = []
    for day in sorted(counts):
        observation_count, in_stock_count = counts[day]
        trusted_lowest, median_price = _trusted_lowest_and_median(histogram.get(day, {}))
        result.append(PriceTrendPoint(
            bucket_at=day,
            price_currency=currency,
            trusted_lowest_price=trusted_lowest,
            median_price=median_price,
            in_stock_count=in_stock_count,
            observation_count=observation_count,
        ))

    _trend_cache.put(cache_key, result)
    return result


def get_product_group_page(
    db: Session,
    product_id: int,
    *,
    offset: int,
    limit: int,
    filters: OfferFilters,
    snapshot: CatalogSnapshot | None = None,
    prefetched_offers: list[Row] | None = None,
    prefetched_snippet_groups: list[tuple[str, ...]] | None = None,
    prefetched_product: Product | None = None,
    cutoff: datetime | None = None,
) -> tuple[list[OfferGroupPublic], int, int]:
    product = prefetched_product if prefetched_product is not None else db.get(Product, product_id)
    if product is None:
        return [], 0, 0
    snapshot = snapshot or get_current_snapshot(db)
    cutoff = cutoff or _snapshot_cutoff(db, snapshot)
    if prefetched_offers is not None:
        offers = prefetched_offers
        snippet_groups = list(prefetched_snippet_groups or ())
    else:
        needs_raw_join = bool(filters.search or filters.exclude)
        stmt = (
            _base_public_offer_query(
                db, include_details=False, join_raw_product=needs_raw_join, snapshot=snapshot, cutoff=cutoff
            )
            .join(Product, Offer.product_id == Product.id)
            .where(Offer.product_id == product_id)
        )
        match_rank_expr = None
        snippet_groups = []
        if filters.search:
            stmt, match_rank_expr, snippet_groups = _prepare_search(stmt, filters.search, product.slug, db=db)
        stmt = _apply_offer_filters(stmt, filters, product.slug, apply_search=False)
        offers = list(db.execute(_offer_statistics_query(stmt, match_rank_expr=match_rank_expr)))
    medians = _median_prices(offers, comparable_only=True)
    grouped = _group_offers(offers, medians, sort=filters.sort, use_relevance=bool(filters.search))
    selected = grouped[offset:offset + limit]
    representative_ids = [group[0].id for _, group in selected]
    representatives = _load_slim_offers_by_ids(
        db,
        representative_ids,
        snapshot=snapshot,
        cutoff=cutoff,
        need_description_text=bool(snippet_groups),
    )
    items: list[OfferGroupPublic] = []
    for fingerprint, group in selected:
        pair = representatives.get(group[0].id)
        if pair is None:
            continue
        representative, raw_meta = pair
        in_stock = [offer for offer in group if offer.stock_status == "in_stock"]
        in_stock_prices = [
            offer.price
            for offer in in_stock
            if offer.currency == PRICE_CURRENCY and offer.price is not None
        ]
        all_prices = [
            offer.price
            for offer in group
            if offer.currency == PRICE_CURRENCY and offer.price is not None
        ]
        prices = in_stock_prices or all_prices
        items.append(OfferGroupPublic(
            product_slug=product.slug,
            product_name=product.display_name,
            fingerprint=fingerprint,
            representative=_offer_public(
                representative,
                median_price=medians.get(_median_key(representative)),
                search_term_groups=snippet_groups,
                direct_context_extra=product.display_name,
                raw_meta=raw_meta,
            ),
            offer_count=len(group),
            shop_count=len({offer.shop_id for offer in group}),
            in_stock_count=len(in_stock),
            price_currency=PRICE_CURRENCY,
            lowest_price=min(prices, default=None),
            highest_price=max(prices, default=None),
            click_count=sum(int(getattr(offer, "click_count", 0) or 0) for offer in group),
            latest_observed_at=max((offer.observed_at for offer in group), default=None),
        ))
    return items, len(grouped), len(offers)


def get_catalog_group_page(
    db: Session,
    *,
    q: str = "",
    platform: str = "",
    product_slug: str = "",
    offset: int,
    limit: int,
    filters: OfferFilters,
    snapshot: CatalogSnapshot | None = None,
) -> tuple[list[OfferGroupPublic], int, int, int, int, int, datetime | None]:
    snapshot = snapshot or get_current_snapshot(db)
    ttl_seconds = float(get_settings().public_read_cache_ttl_seconds)
    cacheable = ttl_seconds > 0 and offset <= 300 and len(q) <= 80 and len(filters.search) <= 80
    cache_key: tuple | None = None
    cache_generation: int | None = None
    if cacheable:
        cache_key = (
            _engine_cache_key(db),
            snapshot.id if snapshot is not None else None,
            frozenset(get_disabled_source_platforms()),
            q,
            platform,
            canonical_product_slug(product_slug) if product_slug else "",
            offset,
            limit,
            filters,
        )
        cached, cache_generation = _catalog_groups_cache.get(cache_key, ttl_seconds=ttl_seconds)
        if cached is not None:
            return cached

    cutoff = _snapshot_cutoff(db, snapshot)
    effective_search = q or filters.search
    needs_raw_join = bool(effective_search or filters.exclude)
    stmt = (
        _base_public_offer_query(
            db, include_details=False, join_raw_product=needs_raw_join, snapshot=snapshot, cutoff=cutoff
        )
        .join(Product, Offer.product_id == Product.id)
        .where(Product.is_visible.is_(True))
    )
    if platform:
        stmt = stmt.where(Product.platform == platform)
    match_rank_expr = literal(0)
    snippet_groups: list[tuple[str, ...]] = []
    if effective_search:
        stmt, match_rank_expr, snippet_groups = _prepare_search(stmt, effective_search, product_slug or platform, db=db)
    if product_slug:
        stmt = stmt.where(Product.slug == canonical_product_slug(product_slug))
    filtered_stmt = _apply_offer_filters(stmt, filters, product_slug or platform, apply_search=False)
    sort_mode = _normalize_sort(filters.sort)
    use_relevance = bool(effective_search) and sort_mode in {"default", "relevance"}

    if needs_raw_join:
        # Execute search/exclude predicates once against raw_products instead of
        # scanning the TOASTed text columns three separate times (selected,
        # medians, metrics).
        matched_rows = list(db.execute(_offer_statistics_query(filtered_stmt, match_rank_expr=match_rank_expr)))
        offer_total = len(matched_rows)
        in_stock_total = 0
        comparable_total = 0
        last_updated_at: datetime | None = None
        median_values: dict[tuple[int, str, str], list[Decimal]] = defaultdict(list)
        grouped_rows: dict[tuple[int, str], list[Any]] = defaultdict(list)

        for row in matched_rows:
            is_in_stock = row.stock_status == "in_stock"
            if is_in_stock:
                in_stock_total += 1
            if row.is_comparable:
                comparable_total += 1
            if row.observed_at is not None and (last_updated_at is None or row.observed_at > last_updated_at):
                last_updated_at = row.observed_at
            if is_in_stock and row.is_comparable and row.price is not None and row.price > 0:
                median_values[(int(row.product_id), row.delivery_type or "unknown", row.currency)].append(row.price)
            fp = row.item_fingerprint or f"offer-{row.id}"
            grouped_rows[(int(row.product_id), fp)].append(row)

        def _observed_ts(dt: datetime | None) -> float:
            if dt is None:
                return 0.0
            return dt.replace(tzinfo=timezone.utc).timestamp() if dt.tzinfo is None else dt.timestamp()

        def _rep_sort_key(o: Any):
            rank = int(getattr(o, "match_rank", 0) or 0) if use_relevance else 0
            return (
                o.stock_status != "in_stock",
                rank,
                not o.is_comparable,
                o.currency != PRICE_CURRENCY,
                o.currency,
                o.price is None,
                o.price if o.price is not None else Decimal("0"),
                -_observed_ts(o.observed_at),
                o.id,
            )

        group_summaries: list[dict[str, Any]] = []
        for (pid, fp), group in grouped_rows.items():
            group.sort(key=_rep_sort_key)
            rep = group[0]
            cny_prices = [o.price for o in group if o.currency == PRICE_CURRENCY and o.price is not None]
            in_stock_cny = [
                o.price for o in group
                if o.stock_status == "in_stock" and o.currency == PRICE_CURRENCY and o.price is not None
            ]
            price_pool = in_stock_cny or cny_prices
            latest_obs = max((o.observed_at for o in group if o.observed_at is not None), default=None)
            group_summaries.append({
                "product_id": pid,
                "fingerprint": fp,
                "representative_id": int(rep.id),
                "representative_stock_rank": 0 if rep.stock_status == "in_stock" else 1,
                "representative_comparable_rank": 0 if rep.is_comparable else 1,
                "representative_currency_rank": 0 if rep.currency == PRICE_CURRENCY else 1,
                "representative_currency": rep.currency,
                "representative_price_missing_rank": 1 if rep.price is None else 0,
                "representative_price": rep.price,
                "representative_observed_at": rep.observed_at,
                "best_match_rank": min(int(getattr(o, "match_rank", 0) or 0) for o in group),
                "offer_count": len(group),
                "shop_count": len({o.shop_id for o in group}),
                "in_stock_count": sum(1 for o in group if o.stock_status == "in_stock"),
                "lowest_price": min(price_pool) if price_pool else None,
                "highest_price": max(price_pool) if price_pool else None,
                "click_count": sum(int(getattr(o, "click_count", 0) or 0) for o in group),
                "latest_observed_at": latest_obs,
            })

        def _summary_sort_key(item: dict[str, Any]):
            price_val = item["representative_price"] if item["representative_price"] is not None else Decimal("0")
            if sort_mode == "price_desc":
                return (
                    item["representative_stock_rank"],
                    item["representative_comparable_rank"],
                    item["representative_currency_rank"],
                    item["representative_currency"],
                    item["representative_price_missing_rank"],
                    -price_val,
                    -_observed_ts(item["representative_observed_at"]),
                    item["representative_id"],
                )
            if sort_mode == "updated":
                return (
                    item["representative_stock_rank"],
                    -_observed_ts(item["latest_observed_at"]),
                    item["representative_price_missing_rank"],
                    price_val,
                    item["representative_id"],
                )
            if sort_mode == "heat":
                return (
                    item["representative_stock_rank"],
                    -item["click_count"],
                    item["representative_comparable_rank"],
                    item["representative_currency_rank"],
                    item["representative_price_missing_rank"],
                    price_val,
                    -_observed_ts(item["representative_observed_at"]),
                    item["representative_id"],
                )
            if use_relevance:
                return (
                    item["representative_stock_rank"],
                    item["best_match_rank"],
                    item["representative_comparable_rank"],
                    item["representative_currency_rank"],
                    item["representative_currency"],
                    item["representative_price_missing_rank"],
                    price_val,
                    -_observed_ts(item["representative_observed_at"]),
                    item["representative_id"],
                )
            return (
                item["representative_stock_rank"],
                item["representative_comparable_rank"],
                item["representative_currency_rank"],
                item["representative_currency"],
                item["representative_price_missing_rank"],
                price_val,
                -_observed_ts(item["representative_observed_at"]),
                item["representative_id"],
            )

        group_summaries.sort(key=_summary_sort_key)
        total_groups = len(group_summaries)
        selected = group_summaries[offset : offset + limit]
    else:
        fingerprint = func.coalesce(
            func.nullif(Offer.item_fingerprint, ""),
            literal("offer-") + cast(Offer.id, Text),
        )
        stock_rank = case((Offer.stock_status == "in_stock", 0), else_=1)
        comparable_rank = case((Offer.is_comparable.is_(True), 0), else_=1)
        currency_rank = case((Offer.currency == PRICE_CURRENCY, 0), else_=1)
        price_missing_rank = case((Offer.price.is_(None), 1), else_=0)
        representative_order = (
            (
                stock_rank,
                match_rank_expr,
                comparable_rank,
                currency_rank,
                Offer.currency.asc(),
                price_missing_rank,
                Offer.price.asc(),
                Offer.observed_at.desc(),
                Offer.id.asc(),
            )
            if use_relevance
            else (
                stock_rank,
                comparable_rank,
                currency_rank,
                Offer.currency.asc(),
                price_missing_rank,
                Offer.price.asc(),
                Offer.observed_at.desc(),
                Offer.id.asc(),
            )
        )
        ranked = filtered_stmt.with_only_columns(
            Offer.id.label("offer_id"),
            Offer.product_id.label("product_id"),
            fingerprint.label("fingerprint"),
            Offer.shop_id.label("shop_id"),
            Offer.stock_status.label("stock_status"),
            Offer.currency.label("currency"),
            Offer.price.label("price"),
            Offer.click_count.label("click_count"),
            Offer.observed_at.label("observed_at"),
            Offer.is_comparable.label("is_comparable"),
            func.coalesce(Offer.delivery_type, "unknown").label("delivery_type"),
            stock_rank.label("stock_rank"),
            comparable_rank.label("comparable_rank"),
            currency_rank.label("currency_rank"),
            price_missing_rank.label("price_missing_rank"),
            match_rank_expr.label("match_rank"),
            func.row_number().over(
                partition_by=(Offer.product_id, fingerprint),
                order_by=representative_order,
            ).label("representative_rank"),
            maintain_column_froms=True,
        ).subquery()

        representative_value = lambda column: func.max(
            case((ranked.c.representative_rank == 1, column), else_=None)
        )
        in_stock = ranked.c.stock_status == "in_stock"
        cny_price = and_(ranked.c.currency == PRICE_CURRENCY, ranked.c.price.is_not(None))
        in_stock_cny = and_(in_stock, cny_price)
        grouped = select(
            ranked.c.product_id,
            ranked.c.fingerprint,
            representative_value(ranked.c.offer_id).label("representative_id"),
            representative_value(ranked.c.stock_rank).label("representative_stock_rank"),
            representative_value(ranked.c.comparable_rank).label("representative_comparable_rank"),
            representative_value(ranked.c.currency_rank).label("representative_currency_rank"),
            representative_value(ranked.c.currency).label("representative_currency"),
            representative_value(ranked.c.price_missing_rank).label("representative_price_missing_rank"),
            representative_value(ranked.c.price).label("representative_price"),
            representative_value(ranked.c.observed_at).label("representative_observed_at"),
            func.min(ranked.c.match_rank).label("best_match_rank"),
            func.count().label("offer_count"),
            func.count(func.distinct(ranked.c.shop_id)).label("shop_count"),
            func.sum(case((in_stock, 1), else_=0)).label("in_stock_count"),
            func.coalesce(
                func.min(case((in_stock_cny, ranked.c.price), else_=None)),
                func.min(case((cny_price, ranked.c.price), else_=None)),
            ).label("lowest_price"),
            func.coalesce(
                func.max(case((in_stock_cny, ranked.c.price), else_=None)),
                func.max(case((cny_price, ranked.c.price), else_=None)),
            ).label("highest_price"),
            func.sum(func.coalesce(ranked.c.click_count, 0)).label("click_count"),
            func.max(ranked.c.observed_at).label("latest_observed_at"),
        ).group_by(ranked.c.product_id, ranked.c.fingerprint).subquery()

        if sort_mode == "price_desc":
            group_order = (
                grouped.c.representative_stock_rank,
                grouped.c.representative_comparable_rank,
                grouped.c.representative_currency_rank,
                grouped.c.representative_currency,
                grouped.c.representative_price_missing_rank,
                grouped.c.representative_price.desc(),
                grouped.c.representative_observed_at.desc(),
                grouped.c.representative_id,
            )
        elif sort_mode == "updated":
            group_order = (
                grouped.c.representative_stock_rank,
                grouped.c.latest_observed_at.desc(),
                grouped.c.representative_price_missing_rank,
                grouped.c.representative_price,
                grouped.c.representative_id,
            )
        elif sort_mode == "heat":
            group_order = (
                grouped.c.representative_stock_rank,
                grouped.c.click_count.desc(),
                grouped.c.representative_comparable_rank,
                grouped.c.representative_currency_rank,
                grouped.c.representative_price_missing_rank,
                grouped.c.representative_price,
                grouped.c.representative_observed_at.desc(),
                grouped.c.representative_id,
            )
        elif use_relevance:
            group_order = (
                grouped.c.representative_stock_rank,
                grouped.c.best_match_rank,
                grouped.c.representative_comparable_rank,
                grouped.c.representative_currency_rank,
                grouped.c.representative_currency,
                grouped.c.representative_price_missing_rank,
                grouped.c.representative_price,
                grouped.c.representative_observed_at.desc(),
                grouped.c.representative_id,
            )
        else:
            group_order = (
                grouped.c.representative_stock_rank,
                grouped.c.representative_comparable_rank,
                grouped.c.representative_currency_rank,
                grouped.c.representative_currency,
                grouped.c.representative_price_missing_rank,
                grouped.c.representative_price,
                grouped.c.representative_observed_at.desc(),
                grouped.c.representative_id,
            )

        selected = list(db.execute(
            select(grouped, func.count().over().label("_total_groups"))
            .order_by(*group_order)
            .offset(offset)
            .limit(limit)
        ).mappings())
        if selected:
            total_groups = int(selected[0]["_total_groups"] or 0)
        elif offset > 0:
            total_groups = int(db.scalar(select(func.count()).select_from(grouped)) or 0)
        else:
            total_groups = 0

        # Compute medians and aggregate metrics directly from filtered_stmt so
        # PostgreSQL skips two redundant ROW_NUMBER() window sorts.
        median_values = defaultdict(list)
        for row in db.execute(
            filtered_stmt.with_only_columns(
                Offer.product_id.label("product_id"),
                func.coalesce(Offer.delivery_type, "unknown").label("delivery_type"),
                Offer.currency.label("currency"),
                Offer.price.label("price"),
                maintain_column_froms=True,
            ).where(
                Offer.stock_status == "in_stock",
                Offer.is_comparable.is_(True),
                Offer.price.is_not(None),
                Offer.price > 0,
            )
        ):
            median_values[(int(row.product_id), row.delivery_type, row.currency)].append(row.price)
        metrics = db.execute(
            filtered_stmt.with_only_columns(
                func.count().label("offer_total"),
                func.sum(case((Offer.stock_status == "in_stock", 1), else_=0)).label("in_stock_count"),
                func.sum(case((Offer.is_comparable.is_(True), 1), else_=0)).label("comparable_count"),
                func.max(Offer.observed_at).label("last_updated_at"),
                maintain_column_froms=True,
            )
        ).one()
        offer_total = int(metrics.offer_total or 0)
        in_stock_total = int(metrics.in_stock_count or 0)
        comparable_total = int(metrics.comparable_count or 0)
        last_updated_at = metrics.last_updated_at

    representative_ids = [int(row["representative_id"]) for row in selected]
    representatives = _load_slim_offers_by_ids(
        db,
        representative_ids,
        snapshot=snapshot,
        cutoff=cutoff,
        need_description_text=bool(snippet_groups),
    )
    product_ids = {int(row["product_id"]) for row in selected}
    products = {
        product.id: product
        for product in db.scalars(select(Product).where(Product.id.in_(product_ids)))
    } if product_ids else {}

    medians = {
        key: median_price
        for key, prices in median_values.items()
        if (median_price := price_median(prices)) is not None
    }
    trusted_count = sum(
        1
        for key, prices in median_values.items()
        if key[2] == PRICE_CURRENCY
        for price in prices
        if is_trusted_price(price, medians.get(key))
    )

    items: list[OfferGroupPublic] = []
    for row in selected:
        product_id = int(row["product_id"])
        product = products.get(product_id)
        pair = representatives.get(int(row["representative_id"]))
        if product is None or pair is None:
            continue
        representative, raw_meta = pair
        items.append(OfferGroupPublic(
            product_slug=product.slug,
            product_name=product.display_name,
            fingerprint=str(row["fingerprint"]),
            representative=_offer_public(
                representative,
                median_price=medians.get(_median_key(representative)),
                search_term_groups=snippet_groups,
                direct_context_extra=product.display_name,
                raw_meta=raw_meta,
            ),
            offer_count=int(row["offer_count"] or 0),
            shop_count=int(row["shop_count"] or 0),
            in_stock_count=int(row["in_stock_count"] or 0),
            price_currency=PRICE_CURRENCY,
            lowest_price=row["lowest_price"],
            highest_price=row["highest_price"],
            click_count=int(row["click_count"] or 0),
            latest_observed_at=row["latest_observed_at"],
        ))

    result = (
        items,
        total_groups,
        offer_total,
        in_stock_total,
        comparable_total,
        trusted_count,
        last_updated_at,
    )
    if cache_key is not None:
        _catalog_groups_cache.put(cache_key, result, expected_generation=cache_generation)
    return result


def _product_card_scope(
    db: Session,
    *,
    q: str = "",
    platform: str = "",
    product_slug: str = "",
    product_slugs: tuple[str, ...] = (),
    product_type: str = "",
    tag: str = "",
    filters: OfferFilters = OfferFilters(),
    snapshot_id: int | None = None,
) -> tuple[CatalogSnapshot | None, object]:
    snapshot = _snapshot_for_query(db, snapshot_id)
    stmt = (
        _base_public_offer_query(db, include_details=False, snapshot=snapshot)
        .join(Product, Offer.product_id == Product.id)
        .where(Product.is_visible.is_(True))
    )
    stmt = _apply_offer_filters(stmt, filters, product_slug or platform, db=db)
    if platform:
        stmt = stmt.where(Product.platform == platform)
    if product_slug:
        stmt = stmt.where(Product.slug == canonical_product_slug(product_slug))
    if product_slugs:
        stmt = stmt.where(Product.slug.in_(tuple(dict.fromkeys(canonical_product_slug(value) for value in product_slugs))))
    if product_type:
        stmt = stmt.where(Product.product_type == product_type)
    if q:
        stmt = _apply_search(stmt, q, product_slug or platform, db=db)
    if tag:
        escaped = tag.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        stmt = stmt.where(cast(Offer.tags, Text).like(f'%"{escaped}"%', escape="\\"))
    return snapshot, stmt


def _has_offer_filters(filters: OfferFilters) -> bool:
    return any([
        filters.search,
        filters.source_platform,
        filters.delivery_type,
        filters.service_period,
        filters.warranty,
        filters.auto_delivery is not None,
        filters.updated_within_hours is not None,
        filters.comparable is not None,
        filters.exclude,
        filters.in_stock,
        filters.min_price is not None,
        filters.max_price is not None,
    ])


def count_product_cards(
    db: Session,
    *,
    q: str = "",
    platform: str = "",
    product_slug: str = "",
    product_slugs: tuple[str, ...] = (),
    product_type: str = "",
    tag: str = "",
    filters: OfferFilters = OfferFilters(),
    snapshot_id: int | None = None,
) -> int:
    if (product_slug or product_slugs) and not _has_offer_filters(filters) and not q and not tag:
        product_stmt = select(func.count(Product.id)).where(Product.is_visible.is_(True))
        if platform:
            product_stmt = product_stmt.where(Product.platform == platform)
        if product_slug:
            product_stmt = product_stmt.where(Product.slug == canonical_product_slug(product_slug))
        if product_slugs:
            product_stmt = product_stmt.where(Product.slug.in_(tuple(dict.fromkeys(canonical_product_slug(value) for value in product_slugs))))
        if product_type:
            product_stmt = product_stmt.where(Product.product_type == product_type)
        return int(db.scalar(product_stmt) or 0)
    _, stmt = _product_card_scope(
        db,
        q=q,
        platform=platform,
        product_slug=product_slug,
        product_slugs=product_slugs,
        product_type=product_type,
        tag=tag,
        filters=filters,
        snapshot_id=snapshot_id,
    )
    product_ids = stmt.with_only_columns(Product.id).distinct().order_by(None).subquery()
    return int(db.scalar(select(func.count()).select_from(product_ids)) or 0)


def _product_card_page_ids(db: Session, stmt, *, sort: str, offset: int, limit: int) -> list[int]:
    in_stock = and_(Offer.stock_status == "in_stock", Offer.price.is_not(None), Offer.price > 0)
    comparable = and_(in_stock, Offer.currency == PRICE_CURRENCY, Offer.is_comparable.is_(True))
    trusted_candidate = and_(comparable, Offer.price >= MIN_TRUSTED_PRICE)
    offer_count = func.count(Offer.id)
    in_stock_count = func.sum(case((in_stock, 1), else_=0))
    comparable_count = func.sum(case((comparable, 1), else_=0))
    trusted_count = func.sum(case((trusted_candidate, 1), else_=0))
    source_count = func.count(func.distinct(Offer.shop_id))
    latest = func.max(Offer.observed_at)
    lowest_price = func.min(case((trusted_candidate, Offer.price), else_=None))
    trusted_ratio = cast(trusted_count, Float) / func.nullif(cast(comparable_count, Float), 0.0)
    source_points = case((source_count >= 5, 25), else_=source_count * 5)
    now = datetime.now(timezone.utc)
    freshness = case(
        (latest >= now - timedelta(hours=6), 30),
        (latest >= now - timedelta(hours=24), 22),
        (latest >= now - timedelta(hours=72), 12),
        else_=0,
    )
    quality_score = func.coalesce(trusted_ratio, 0.0) * 45 + source_points + freshness

    if sort == "updated":
        ordering = (latest.desc(), Product.id.asc())
    elif sort == "offers":
        ordering = (in_stock_count.desc(), offer_count.desc(), Product.id.asc())
    elif sort == "price_desc":
        ordering = (case((lowest_price.is_(None), 1), else_=0), lowest_price.desc(), in_stock_count.desc(), Product.id.asc())
    elif sort == "price":
        ordering = (case((lowest_price.is_(None), 1), else_=0), lowest_price.asc(), in_stock_count.desc(), Product.id.asc())
    else:
        ordering = (
            quality_score.desc(),
            trusted_count.desc(),
            source_count.desc(),
            case((lowest_price.is_(None), 1), else_=0),
            lowest_price.asc(),
            Product.id.asc(),
        )

    page_stmt = (
        stmt.with_only_columns(Product.id.label("product_id"))
        .group_by(Product.id)
        .order_by(*ordering)
        .offset(offset)
        .limit(limit)
    )
    return [int(row.product_id) for row in db.execute(page_stmt)]


def list_product_cards(
    db: Session,
    *,
    q: str = "",
    platform: str = "",
    product_slug: str = "",
    product_slugs: tuple[str, ...] = (),
    product_type: str = "",
    tag: str = "",
    filters: OfferFilters = OfferFilters(),
    sort: str = "quality",
    snapshot_id: int | None = None,
    offset: int = 0,
    limit: int | None = None,
) -> list[ProductCard]:
    _, stmt = _product_card_scope(
        db,
        q=q,
        platform=platform,
        product_slug=product_slug,
        product_slugs=product_slugs,
        product_type=product_type,
        tag=tag,
        filters=filters,
        snapshot_id=snapshot_id,
    )
    page_ids: list[int] | None = None
    if limit is not None and not (product_slug or product_slugs):
        page_ids = _product_card_page_ids(db, stmt, sort=sort, offset=offset, limit=limit)
        if not page_ids:
            return []
        stmt = stmt.where(Product.id.in_(page_ids))

    offers = list(db.execute(_offer_statistics_query(stmt).add_columns(Product).options(
        load_only(Product.id, Product.slug, Product.platform, Product.display_name, Product.subtitle, Product.product_type),
    )))
    grouped: dict[int, list[Row]] = defaultdict(list)
    for offer in offers:
        if offer.product_id is None:
            continue
        grouped[offer.product_id].append(offer)

    cards: list[ProductCard] = []
    card_product_ids: dict[str, int] = {}
    for group in grouped.values():
        product = group[0].Product
        if product is None:
            continue
        card_product_ids[product.slug] = product.id
        in_stock = [x for x in group if x.stock_status == "in_stock" and x.price is not None and x.price > 0]
        price_scope = [x for x in in_stock if x.currency == PRICE_CURRENCY]
        comparable = [x for x in price_scope if x.is_comparable]
        medians = _median_prices(comparable, comparable_only=True)
        trusted = [x for x in comparable if _is_trusted_offer(x, medians)]
        median_price = price_median(x.price for x in comparable)
        all_tags = sorted({tag_value for offer in group for tag_value in (offer.tags or [])})
        quality_score, quality_label = _data_quality(group, trusted, comparable)
        cards.append(ProductCard(
            slug=product.slug,
            platform=product.platform,
            brand=product.platform,
            display_name=product.display_name,
            subtitle=product.subtitle,
            product_type=product.product_type,
            price_currency=PRICE_CURRENCY,
            lowest_price=min((x.price for x in trusted), default=None),
            related_lowest_price=min((x.price for x in price_scope), default=None),
            offer_count=len(group),
            in_stock_count=len(in_stock),
            comparable_offer_count=sum(1 for x in group if x.is_comparable),
            trusted_offer_count=len(trusted),
            median_price=median_price,
            source_count=len({x.shop_id for x in group}),
            data_quality_score=quality_score,
            data_quality_label=quality_label,
            official_reference=asdict(reference) if (reference := official_reference_for(product.slug)) else None,
            last_updated_at=max((x.observed_at for x in group), default=None),
            tags=all_tags[:8],
        ))

    existing_product_slugs = {c.slug for c in cards}
    has_offer_filters = _has_offer_filters(filters)
    # Supplement zero-offer product cards only when no query/filter narrows the
    # result set. A tag filter is applied per-offer below, so a product with no
    # matching offers must not reappear here as a zero-offer card.
    if (product_slug or product_slugs) and not has_offer_filters and not q and not tag:
        product_query = select(Product).where(Product.is_visible.is_(True))
        if platform:
            product_query = product_query.where(Product.platform == platform)
        if product_slug:
            product_query = product_query.where(Product.slug == canonical_product_slug(product_slug))
        if product_slugs:
            product_query = product_query.where(Product.slug.in_(tuple(dict.fromkeys(canonical_product_slug(value) for value in product_slugs))))
        if product_type:
            product_query = product_query.where(Product.product_type == product_type)
        for prod in db.scalars(product_query):
            if prod.slug not in existing_product_slugs:
                cards.append(ProductCard(
                    slug=prod.slug,
                    platform=prod.platform,
                    brand=prod.platform,
                    display_name=prod.display_name,
                    subtitle=prod.subtitle,
                    product_type=prod.product_type,
                    price_currency=PRICE_CURRENCY,
                    lowest_price=None,
                    related_lowest_price=None,
                    offer_count=0,
                    in_stock_count=0,
                    comparable_offer_count=0,
                    trusted_offer_count=0,
                    median_price=None,
                    source_count=0,
                    data_quality_score=0,
                    data_quality_label="暂无报价",
                    official_reference=asdict(reference) if (reference := official_reference_for(prod.slug)) else None,
                    last_updated_at=None,
                    tags=[],
                ))

    if page_ids is not None:
        page_order = {product_id: index for index, product_id in enumerate(page_ids)}
        cards.sort(key=lambda card: page_order.get(card_product_ids.get(card.slug, -1), len(page_order)))
    elif sort == "quality":
        cards.sort(key=lambda x: (x.data_quality_score, x.trusted_offer_count, x.source_count, -(x.lowest_price or Decimal("999999"))), reverse=True)
    elif sort == "updated":
        cards.sort(key=lambda x: x.last_updated_at or datetime.min.replace(tzinfo=timezone.utc), reverse=True)
    elif sort == "offers":
        cards.sort(key=lambda x: (x.in_stock_count, x.offer_count), reverse=True)
    elif sort == "price_desc":
        cards.sort(key=lambda x: (x.lowest_price is None, -(x.lowest_price or Decimal("0")), -x.in_stock_count))
    else:
        cards.sort(key=lambda x: (x.lowest_price is None, x.lowest_price or Decimal("999999"), -x.in_stock_count))
    if page_ids is None and limit is not None:
        cards = cards[offset:offset + limit]
    return cards


def get_product_detail(
    db: Session,
    slug: str,
    *,
    filters: OfferFilters = OfferFilters(comparable=True),
    snapshot_id: int | None = None,
) -> ProductDetail | None:
    canonical_slug = canonical_product_slug(slug)
    snapshot = _snapshot_for_query(db, snapshot_id)
    ttl_seconds = float(get_settings().public_read_cache_ttl_seconds)
    cacheable = ttl_seconds > 0 and len(filters.search) <= 80
    cache_key: tuple | None = None
    cache_generation: int | None = None
    if cacheable:
        cache_key = (
            _engine_cache_key(db),
            snapshot.id if snapshot is not None else None,
            frozenset(get_disabled_source_platforms()),
            canonical_slug,
            filters,
        )
        cached, cache_generation = _product_detail_cache.get(cache_key, ttl_seconds=ttl_seconds)
        if cached is not None:
            return cached

    product = db.scalar(select(Product).where(Product.slug == canonical_slug, Product.is_visible.is_(True)))
    if product is None:
        return None
    cutoff = _snapshot_cutoff(db, snapshot)
    needs_raw_join = bool(filters.search or filters.exclude)
    stmt = (
        _base_public_offer_query(
            db, include_details=False, join_raw_product=needs_raw_join, snapshot=snapshot, cutoff=cutoff
        )
        .join(Product, Offer.product_id == Product.id)
        .where(Offer.product_id == product.id)
    )
    match_rank_expr = None
    snippet_groups: list[tuple[str, ...]] = []
    if filters.search:
        stmt, match_rank_expr, snippet_groups = _prepare_search(stmt, filters.search, product.slug, db=db)
    stmt = _apply_offer_filters(stmt, filters, product.slug, apply_search=False)
    offers = list(db.execute(_offer_statistics_query(stmt, match_rank_expr=match_rank_expr)))
    in_stock = [x for x in offers if x.stock_status == "in_stock" and x.price is not None and x.price > 0]
    price_scope = [x for x in in_stock if x.currency == PRICE_CURRENCY]
    comparable_in_stock = [x for x in price_scope if x.is_comparable]
    medians = _median_prices(comparable_in_stock, comparable_only=True)
    trusted_in_stock = [x for x in comparable_in_stock if _is_trusted_offer(x, medians)]
    median_price = price_median(x.price for x in comparable_in_stock)

    all_tags = sorted({tag for offer in offers for tag in (offer.tags or [])})

    breakdown: list[DeliveryPriceSummary] = []
    delivery_groups: dict[str, list[Row]] = defaultdict(list)
    for offer in offers:
        delivery_groups[offer.delivery_type or "unknown"].append(offer)
    for delivery_type, group in delivery_groups.items():
        group_stock = [x for x in group if x.stock_status == "in_stock" and x.price is not None and x.price > 0]
        group_comparable = [x for x in group_stock if x.currency == PRICE_CURRENCY and x.is_comparable]
        group_median = price_median(x.price for x in group_comparable)
        group_trusted = [x for x in group_comparable if is_trusted_price(x.price, group_median)]
        breakdown.append(DeliveryPriceSummary(
            delivery_type=delivery_type,
            price_currency=PRICE_CURRENCY,
            lowest_price=min((x.price for x in group_trusted), default=None),
            offer_count=len(group),
            in_stock_count=len(group_stock),
        ))
    breakdown.sort(key=lambda item: (item.lowest_price is None, item.lowest_price or Decimal("999999")))

    offer_groups, group_count, _ = get_product_group_page(
        db,
        product.id,
        offset=0,
        limit=DEFAULT_OFFER_PAGE_SIZE,
        filters=filters,
        snapshot=snapshot,
        prefetched_offers=offers,
        prefetched_snippet_groups=snippet_groups,
        prefetched_product=product,
        cutoff=cutoff,
    )
    quality_score, quality_label = _data_quality(offers, trusted_in_stock, comparable_in_stock)
    detail = ProductDetail(
        slug=product.slug,
        platform=product.platform,
        brand=product.platform,
        display_name=product.display_name,
        subtitle=product.subtitle,
        description=product.description,
        product_type=product.product_type,
        price_currency=PRICE_CURRENCY,
        lowest_price=min((x.price for x in trusted_in_stock), default=None),
        related_lowest_price=min((x.price for x in price_scope), default=None),
        highest_price=max((x.price for x in trusted_in_stock), default=None),
        offer_count=len(offers),
        in_stock_count=len(in_stock),
        comparable_offer_count=sum(1 for x in offers if x.is_comparable),
        trusted_offer_count=len(trusted_in_stock),
        median_price=median_price,
        source_count=len({x.shop_id for x in offers}),
        data_quality_score=quality_score,
        data_quality_label=quality_label,
        official_reference=asdict(reference) if (reference := official_reference_for(product.slug)) else None,
        offer_group_count=group_count,
        last_updated_at=max((x.observed_at for x in offers), default=None),
        tags=all_tags,
        price_breakdown=breakdown,
        snapshot_id=snapshot.id if snapshot else None,
        snapshot_at=snapshot.published_at if snapshot else None,
        offer_groups=offer_groups,
        history=[],
        trend=[],
    )
    if cache_key is not None:
        _product_detail_cache.put(cache_key, detail, expected_generation=cache_generation)
    return detail


def _product_trend(
    db: Session,
    product_id: int,
    *,
    source_platform: str = "",
) -> list[PriceTrendPoint]:
    return _price_trend(db, product_id, currency=PRICE_CURRENCY, source_platform=source_platform)


def get_product_history(
    db: Session,
    slug: str,
    *,
    source_platform: str = "",
) -> ProductHistoryResponse | None:
    product = db.scalar(select(Product).where(Product.slug == canonical_product_slug(slug), Product.is_visible.is_(True)))
    if product is None:
        return None
    trend = _product_trend(db, product.id, source_platform=source_platform)
    return ProductHistoryResponse(trend=trend)


def get_product_offer_page(
    db: Session,
    slug: str,
    *,
    offset: int,
    limit: int,
    filters: OfferFilters = OfferFilters(),
    snapshot_id: int | None = None,
) -> list[OfferPublic] | None:
    product = db.scalar(select(Product).where(Product.slug == canonical_product_slug(slug), Product.is_visible.is_(True)))
    if product is None:
        return None
    product_id = product.id
    snapshot = _snapshot_for_query(db, snapshot_id)
    dialect_name = db.get_bind().dialect.name
    needs_raw_join = bool(filters.search or filters.exclude)
    scope = (
        _base_public_offer_query(db, include_details=False, join_raw_product=needs_raw_join, snapshot=snapshot)
        .join(Product, Offer.product_id == Product.id)
        .where(Offer.product_id == product_id)
    )
    match_rank_expr = None
    snippet_groups: list[tuple[str, ...]] = []
    if filters.search:
        scope, match_rank_expr, snippet_groups = _prepare_search(scope, filters.search, slug, db=db)
    scope = _apply_offer_filters(scope, filters, slug, apply_search=False)
    # One SQL statement keeps prices and details in the same read view even
    # when publication moves offers to a new snapshot. Only page rows join
    # lightweight scalar metadata; large raw_json blobs are deferred.
    ranked = scope.with_only_columns(
        Offer.id.label("quote_id"),
        Offer.product_id, Offer.delivery_type, Offer.currency,
        Offer.stock_status, Offer.price, Offer.is_comparable,
        func.row_number().over(order_by=_offer_ordering(filters.sort, match_rank_expr)).label("position"),
        maintain_column_froms=True,
    ).subquery("ranked_offer_prices")
    page = (
        select(ranked, Offer, *_raw_meta_columns(dialect_name)).select_from(ranked)
        .outerjoin(Offer, and_(Offer.id == ranked.c.quote_id, ranked.c.position > offset, ranked.c.position <= offset + limit))
        .outerjoin(Shop, Offer.shop_id == Shop.id)
        .outerjoin(RawProduct, Offer.raw_product_id == RawProduct.id)
        .options(contains_eager(Offer.shop), _slim_raw_product_option(need_description_text=bool(snippet_groups)))
        .order_by(ranked.c.position)
    )
    rows = list(db.execute(page).unique())
    medians = _median_prices(rows, comparable_only=True)
    return [
        _offer_public(
            row.Offer,
            median_price=medians.get(_median_key(row.Offer)),
            search_term_groups=snippet_groups,
            direct_context_extra=product.display_name,
            raw_meta=_extract_raw_meta(row),
        )
        for row in rows if row.Offer is not None
    ]


def get_group_offers(
    db: Session,
    slug: str,
    fingerprint: str,
    *,
    currency: str = "",
    filters: OfferFilters = OfferFilters(),
    snapshot_id: int | None = None,
) -> list[OfferPublic] | None:
    product = db.scalar(select(Product).where(Product.slug == canonical_product_slug(slug), Product.is_visible.is_(True)))
    if product is None:
        return None
    product_id = product.id
    snapshot = _snapshot_for_query(db, snapshot_id) if snapshot_id is not None else None
    fingerprint_condition = Offer.item_fingerprint == fingerprint
    if fingerprint.startswith("offer-") and fingerprint[6:].isdigit():
        fingerprint_condition = or_(
            fingerprint_condition,
            and_(Offer.item_fingerprint == "", Offer.id == int(fingerprint[6:])),
        )
    dialect_name = db.get_bind().dialect.name
    snippet_groups = _search_snippet_groups(filters.search, slug) if filters.search else []
    stmt = _apply_offer_filters(
        _base_public_offer_query(db, include_details=False, join_raw_product=True, snapshot=snapshot)
        .join(Product, Offer.product_id == Product.id)
        .where(
            Offer.product_id == product_id,
            fingerprint_condition,
        ),
        filters, slug,
        db=db,
    )
    if currency:
        stmt = stmt.where(Offer.currency == currency.upper())
    rows = list(db.execute(
        stmt
        .options(contains_eager(Offer.shop), _slim_raw_product_option(need_description_text=bool(snippet_groups)))
        .add_columns(*_raw_meta_columns(dialect_name))
        .order_by(*_group_offer_ordering())
    ).unique())
    offers = [row.Offer for row in rows]
    medians = _median_prices(offers, comparable_only=True)
    return [
        _offer_public(
            row.Offer,
            median_price=medians.get(_median_key(row.Offer)),
            search_term_groups=snippet_groups,
            direct_context_extra=product.display_name,
            raw_meta=_extract_raw_meta(row),
        )
        for row in rows
    ]


def get_offer_detail(db: Session, offer_id: int) -> OfferPublic | None:
    cutoff = _fresh_cutoff()
    delivery = func.coalesce(func.nullif(Offer.delivery_type, ""), "unknown")
    currency = func.coalesce(func.nullif(Offer.currency, ""), PRICE_CURRENCY)
    target = (
        select(Offer.product_id, delivery.label("delivery"), currency.label("currency"))
        .where(Offer.id == offer_id).cte("target_offer")
    )
    peers = (
        _base_public_offer_query(db, include_details=False, cutoff=cutoff)
        .join(target, and_(Offer.product_id == target.c.product_id, delivery == target.c.delivery, currency == target.c.currency))
        .where(
            Shop.status != "closed",
            Offer.is_comparable.is_(True),
            Offer.stock_status == "in_stock",
            Offer.price > 0,
        )
        .with_only_columns(
            Offer.price,
            func.row_number().over(order_by=Offer.price).label("position"),
            func.count().over().label("total"),
            maintain_column_froms=True,
        ).subquery()
    )
    # One SQL statement keeps the selected quote and its median on the same
    # database snapshot, even when a publication commits during this request.
    median = (
        select(cast(func.avg(peers.c.price), Numeric(13, 3)))
        .where(peers.c.position * 2 >= peers.c.total, peers.c.position * 2 <= peers.c.total + 2)
        .scalar_subquery()
    )
    row = db.execute(
        _base_public_offer_query(db, cutoff=cutoff)
        .join(Product, Offer.product_id == Product.id)
        .where(Offer.id == offer_id, Product.is_visible.is_(True), Shop.status != "closed")
        .options(contains_eager(Offer.product))
        .add_columns(median)
    ).one_or_none()
    if row is None:
        return None
    offer, median_price = row
    return _offer_public(offer, include_description=True, product=offer.product, median_price=median_price)


def get_offer_description(db: Session, offer_id: int) -> dict | None:
    offer = db.scalar(
        _base_public_offer_query(db)
        .join(Product, Offer.product_id == Product.id)
        .where(Offer.id == offer_id, Product.is_visible.is_(True))
    )
    if offer is None:
        return None
    raw_json = offer.raw_product.raw_json if isinstance(offer.raw_product.raw_json, dict) else {}
    stored = getattr(offer.raw_product, "description_text", "") or ""
    return {
        "original_description": stored or extract_raw_description(raw_json),
        "description_images": _description_images(raw_json),
    }


def get_shop_detail(
    db: Session,
    token: str,
    *,
    offer_offset: int = 0,
    offer_limit: int = DEFAULT_OFFER_PAGE_SIZE,
) -> ShopDetail | None:
    disabled_platforms = get_disabled_source_platforms()
    snapshot = get_current_snapshot(db)
    cst = timezone(timedelta(hours=8))
    now_cst = datetime.now(cst)
    ttl_seconds = float(get_settings().public_read_cache_ttl_seconds)
    cacheable = ttl_seconds > 0 and offer_offset <= 200
    cache_key: tuple | None = None
    cache_generation: int | None = None
    if cacheable:
        cache_key = (
            _engine_cache_key(db),
            snapshot.id if snapshot is not None else None,
            frozenset(disabled_platforms),
            now_cst.date().isoformat(),
            token,
            offer_offset,
            offer_limit,
        )
        cached, cache_generation = _shop_detail_cache.get(cache_key, ttl_seconds=ttl_seconds)
        if cached is not None:
            return cached

    shop_conditions = [Shop.token == token, Shop.is_visible.is_(True)]
    if disabled_platforms:
        shop_conditions.append(Shop.platform.notin_(disabled_platforms))
    shop = db.scalar(select(Shop).where(*shop_conditions))
    if shop is None:
        return None
    dialect_name = db.get_bind().dialect.name
    offer_stmt = (
        _base_public_offer_query(db, include_details=False, join_raw_product=False, snapshot=snapshot)
        .join(Product, Offer.product_id == Product.id)
        .where(Offer.shop_id == shop.id, Product.is_visible.is_(True))
    )
    offer_count = int(db.scalar(
        offer_stmt.with_only_columns(func.count(Offer.id)).order_by(None)
    ) or 0)
    offer_rows = list(db.execute(
        offer_stmt
        .join(RawProduct, Offer.raw_product_id == RawProduct.id)
        .options(
            contains_eager(Offer.shop),
            _slim_raw_product_option(need_description_text=False),
            selectinload(Offer.product),
        )
        .add_columns(*_raw_meta_columns(dialect_name))
        .order_by(*_offer_ordering())
        .offset(offer_offset)
        .limit(offer_limit)
    ).unique())
    offers = [row.Offer for row in offer_rows]
    medians = _median_prices(offers, comparable_only=True)
    product_conditions = [
        Offer.shop_id == shop.id,
        Offer.active.is_(True),
        Offer.approved.is_(True),
        or_(Offer.hidden_reason.is_(None), func.trim(Offer.hidden_reason) == ""),
        Offer.product_id.is_not(None),
        or_(Offer.price.is_(None), Offer.price > 0),
        Product.is_visible.is_(True),
        Offer.observed_at >= _fresh_cutoff(),
    ]
    if disabled_platforms:
        product_conditions.append(Shop.platform.notin_(disabled_platforms))
    product_stmt = (
        select(
            Product.slug,
            Product.display_name,
            func.count(Offer.id).label("offer_count"),
            func.sum(
                case((or_(Offer.stock_count > 0, Offer.stock_status == "in_stock"), 1), else_=0)
            ).label("in_stock_count"),
        )
        .join(Offer, Offer.product_id == Product.id)
        .join(Shop, Offer.shop_id == Shop.id)
        .where(*product_conditions)
        .group_by(Product.id)
        .order_by(Product.display_name.asc(), Product.slug.asc())
    )
    product_stmt = product_stmt.where(Offer.snapshot_id == snapshot.id if snapshot is not None else false())
    products = [
        ShopProduct(
            slug=slug,
            display_name=display_name,
            offer_count=offer_count or 0,
            in_stock_count=int(in_stock_count or 0),
        )
        for slug, display_name, offer_count, in_stock_count in db.execute(product_stmt)
    ]
    today_start_cst = datetime(now_cst.year, now_cst.month, now_cst.day, tzinfo=cst)
    today_start_utc = today_start_cst.astimezone(timezone.utc)

    click_row = db.execute(
        select(
            func.count(OfferClick.id).label("total_clicks"),
            func.sum(case((OfferClick.created_at >= today_start_utc, 1), else_=0)).label("today_clicks"),
        ).where(OfferClick.shop_id == shop.id)
    ).one()
    total_clicks = int(click_row.total_clicks or 0)
    today_clicks = int(click_row.today_clicks or 0)

    from .shop_signals import get_shop_trust_signals

    trust_signals = get_shop_trust_signals(db, shop, snapshot=snapshot)

    detail = ShopDetail(
        token=shop.token,
        name=shop.custom_name or shop.name or shop.token,
        description=shop.description or "",
        source_url=public_https_url_or_empty(shop.source_url),
        platform=public_source_platform(shop.platform, shop.source_url),
        source_platform=public_source_platform(shop.platform, shop.source_url),
        source_platform_label=source_platform_label(shop.platform, shop.source_url),
        source_kind=source_kind(shop.platform),
        source_kind_label=source_kind_label(source_kind(shop.platform)),
        status=shop.status,
        first_seen_at=shop.first_seen_at,
        last_success_at=shop.last_success_at,
        last_seen_at=shop.last_seen_at,
        consecutive_failures=shop.consecutive_failures,
        source_health=asdict(source_health(shop)),
        offer_count=offer_count,
        today_clicks=today_clicks,
        total_clicks=total_clicks,
        products=products,
        trust_signals=trust_signals,
        offers=[
            _offer_public(
                row.Offer,
                median_price=medians.get(_median_key(row.Offer)),
                product=row.Offer.product,
                raw_meta=_extract_raw_meta(row),
            )
            for row in offer_rows
        ],
    )
    if cache_key is not None:
        _shop_detail_cache.put(cache_key, detail, expected_generation=cache_generation)
    return detail


def list_public_shop_tokens(db: Session) -> list[str]:
    """Return shop tokens that have at least one currently public offer."""
    snapshot = get_current_snapshot(db)
    disabled_platforms = get_disabled_source_platforms()
    conditions = [
        Shop.is_visible.is_(True),
        Product.is_visible.is_(True),
        Offer.active.is_(True),
        Offer.approved.is_(True),
        or_(Offer.hidden_reason.is_(None), func.trim(Offer.hidden_reason) == ""),
        or_(Offer.price.is_(None), Offer.price > 0),
        Offer.observed_at >= _fresh_cutoff(),
    ]
    if disabled_platforms:
        conditions.append(Shop.platform.notin_(disabled_platforms))
    stmt = (
        select(Shop.token)
        .join(Offer, Offer.shop_id == Shop.id)
        .join(Product, Offer.product_id == Product.id)
        .where(*conditions)
        .distinct()
        .order_by(Shop.token.asc())
    )
    stmt = stmt.where(Offer.snapshot_id == snapshot.id if snapshot is not None else false())
    return list(db.scalars(stmt))


def list_public_shops(
    db: Session,
    *,
    source_platform: str = "",
    q: str = "",
    offset: int = 0,
    limit: int = 50,
    sort: str = "offer_count",
) -> "ShopListResponse":
    """Return paginated ShopCard summaries for shops with public offers.

    Only shops that are visible and have at least one currently active,
    approved, non-stale offer linked to a visible product are included.
    """
    from sqlalchemy import func as sqlfunc

    from ..schemas import ShopCard, ShopListResponse
    from .source_platform import canonical_source_platform

    snapshot = get_current_snapshot(db)
    cutoff = _fresh_cutoff()
    platform_filter = canonical_source_platform(source_platform) if source_platform else ""
    disabled_platforms = get_disabled_source_platforms()

    conditions = [
        Shop.is_visible.is_(True),
        Product.is_visible.is_(True),
        Offer.active.is_(True),
        Offer.approved.is_(True),
        or_(Offer.hidden_reason.is_(None), func.trim(Offer.hidden_reason) == ""),
        or_(Offer.price.is_(None), Offer.price > 0),
        Offer.observed_at >= cutoff,
    ]
    if disabled_platforms:
        conditions.append(Shop.platform.notin_(disabled_platforms))

    base = (
        select(
            Shop,
            sqlfunc.count(Offer.id.distinct()).label("offer_count"),
            sqlfunc.sum(
                case((or_(Offer.stock_count > 0, Offer.stock_status == "in_stock"), 1), else_=0)
            ).label("in_stock_count"),
            sqlfunc.count(Offer.product_id.distinct()).label("product_count"),
        )
        .join(Offer, Offer.shop_id == Shop.id)
        .join(Product, Offer.product_id == Product.id)
        .where(*conditions)
        .group_by(Shop.id)
    )

    base = base.where(Offer.snapshot_id == snapshot.id if snapshot is not None else false())

    if platform_filter:
        base = base.where(public_source_platform_column(Shop.platform, Shop.source_url).in_(source_platform_filter_values(platform_filter)))

    if q:
        normalized_q = _normalize_text_query(q)
        for term in dict.fromkeys(normalized_q.split()):
            pattern = _literal_pattern(term)
            base = base.where(or_(
                Shop.name.ilike(pattern, escape="\\"),
                Shop.custom_name.ilike(pattern, escape="\\"),
                Shop.description.ilike(pattern, escape="\\"),
            ))

    # Count total before pagination
    count_stmt = select(sqlfunc.count()).select_from(base.subquery())
    total: int = db.scalar(count_stmt) or 0

    # Sorting
    offer_count = sqlfunc.count(Offer.id.distinct())
    display_shop_name = func.coalesce(func.nullif(Shop.custom_name, ""), Shop.name)
    sort_columns = {
        "offer_count": [offer_count.desc(), display_shop_name.asc().nulls_last(), Shop.token.asc()],
        "name": [display_shop_name.asc().nulls_last(), Shop.token.asc()],
        "last_seen": [Shop.last_seen_at.desc().nulls_last(), Shop.token.asc()],
    }.get(sort, [offer_count.desc(), display_shop_name.asc().nulls_last(), Shop.token.asc()])
    base = base.order_by(*sort_columns).offset(offset).limit(limit)

    rows = db.execute(base).all()

    # Fetch product slugs per shop (separate query to avoid N+1 on large sets)
    shop_ids = [row.Shop.id for row in rows]
    slugs_by_shop: dict[int, list[str]] = defaultdict(list)
    if shop_ids:
        slug_stmt = (
            select(Offer.shop_id, Product.slug)
            .join(Product, Offer.product_id == Product.id)
            .where(
                Offer.shop_id.in_(shop_ids),
                Offer.active.is_(True),
                Offer.approved.is_(True),
                or_(Offer.hidden_reason.is_(None), func.trim(Offer.hidden_reason) == ""),
                or_(Offer.price.is_(None), Offer.price > 0),
                Offer.observed_at >= cutoff,
                Product.is_visible.is_(True),
            )
            .distinct()
            .order_by(Offer.shop_id.asc(), Product.slug.asc())
        )
        if snapshot is not None:
            slug_stmt = slug_stmt.where(Offer.snapshot_id == snapshot.id)
        for shop_id, slug in db.execute(slug_stmt):
            slugs_by_shop[shop_id].append(slug)

    items = [
        ShopCard(
            token=row.Shop.token,
            name=row.Shop.custom_name or row.Shop.name or row.Shop.token,
            source_url=public_https_url_or_empty(row.Shop.source_url),
            source_platform=public_source_platform(row.Shop.platform, row.Shop.source_url),
            source_platform_label=source_platform_label(row.Shop.platform, row.Shop.source_url),
            offer_count=row.offer_count or 0,
            in_stock_count=int(row.in_stock_count or 0),
            product_count=row.product_count or 0,
            first_seen_at=row.Shop.first_seen_at,
            last_seen_at=row.Shop.last_seen_at,
            last_success_at=row.Shop.last_success_at,
            product_slugs=slugs_by_shop.get(row.Shop.id, []),
        )
        for row in rows
    ]
    return ShopListResponse(items=items, total=total)
