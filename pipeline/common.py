from __future__ import annotations

import json
import hashlib
import logging
import re
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
import sys
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit, urlunsplit

ROOT_DIR = Path(__file__).resolve().parents[1]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))
APPS_API_DIR = ROOT_DIR / "apps" / "api"
if str(APPS_API_DIR) not in sys.path:
    sys.path.insert(0, str(APPS_API_DIR))

from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, JSON, Numeric, String, Text, UniqueConstraint, create_engine, select, text, tuple_
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, defer, mapped_column, sessionmaker

from currencies import normalize_currency
from app.services.account_plans import merge_legacy_plan_offers, product_definitions
from app.services.classifier import classify_product
from app.services.offer_text import extract_raw_description


class Base(DeclarativeBase):
    pass


class ImportLockUnavailable(RuntimeError):
    pass


@contextmanager
def import_lock(db: Session, *, wait: bool = False):
    """Serialize import transactions that target the same PostgreSQL database."""
    if db.get_bind().dialect.name != "postgresql":
        yield
        return
    acquired = db.execute(
        text("SELECT pg_advisory_xact_lock(:key)" if wait else "SELECT pg_try_advisory_xact_lock(:key)"),
        {"key": 0x415052494D504F52},
    ).scalar_one()
    if not wait and not acquired:
        raise ImportLockUnavailable("another catalog import is already running")
    yield


@contextmanager
def publication_lock(db: Session, *, wait: bool = True):
    """Hold the publication mutex across commit and file export on one connection."""
    if db.get_bind().dialect.name != "postgresql" or db.info.get("publication_locked"):
        yield lambda: None
        return
    if db.new or db.dirty or db.deleted:
        raise ValueError("commit pending changes before taking the publication lock")
    if db.in_transaction():
        raise ValueError("end the current transaction before taking the publication lock")
    original_bind = db.bind
    from sqlalchemy.engine import Connection
    bind = db.get_bind()
    owns_connection = not isinstance(bind, Connection)
    connection = bind.connect() if owns_connection else bind
    if connection.in_transaction():
        raise ValueError("publication requires an idle connection")
    db.bind = connection
    locked = False
    def release():
        nonlocal locked
        if locked:
            db.rollback()
            connection.execute(text("SELECT pg_advisory_unlock(:key)"), {"key": 0x415052494D504F52})
            connection.commit()
            locked = False
            db.info.pop("publication_locked", None)
    try:
        acquired = connection.execute(text("SELECT pg_advisory_lock(:key)" if wait else "SELECT pg_try_advisory_lock(:key)"),
                                      {"key": 0x415052494D504F52}).scalar_one()
        connection.commit()
        if not wait and not acquired:
            raise ImportLockUnavailable("another catalog import is already running")
        locked = True
        db.info["publication_locked"] = True
        yield release
    finally:
        try:
            db.rollback()
            release()
        except Exception:
            connection.invalidate()
            raise
        finally:
            db.info.pop("publication_locked", None)
            db.bind = original_bind
            if owns_connection:
                connection.close()


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Shop(Base):
    __tablename__ = "shops"
    id: Mapped[int] = mapped_column(primary_key=True)
    token: Mapped[str] = mapped_column(String(128), unique=True, index=True)
    name: Mapped[str] = mapped_column(Text, default="")
    custom_name: Mapped[str] = mapped_column(Text, default="", server_default="")
    description: Mapped[str] = mapped_column(Text, default="", server_default="")
    source_url: Mapped[str] = mapped_column(Text)
    platform: Mapped[str] = mapped_column(String(50), default="ldxp")
    source_score: Mapped[int] = mapped_column(Integer, default=0)
    status: Mapped[str] = mapped_column(String(40), default="unknown")
    consecutive_failures: Mapped[int] = mapped_column(Integer, default=0)
    is_visible: Mapped[bool] = mapped_column(Boolean, default=True)
    first_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    last_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_success_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class Product(Base):
    __tablename__ = "products"
    id: Mapped[int] = mapped_column(primary_key=True)
    slug: Mapped[str] = mapped_column(String(160), unique=True)
    platform: Mapped[str] = mapped_column(String(50))
    display_name: Mapped[str] = mapped_column(Text)
    subtitle: Mapped[str] = mapped_column(Text, default="")
    description: Mapped[str] = mapped_column(Text, default="")
    product_type: Mapped[str] = mapped_column(String(60), default="other")
    search_keywords: Mapped[list[str]] = mapped_column(JSON, default=list)
    is_visible: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class CatalogSnapshot(Base):
    __tablename__ = "catalog_snapshots"
    id: Mapped[int] = mapped_column(primary_key=True)
    source: Mapped[str] = mapped_column(String(80), default="import")
    offer_count: Mapped[int] = mapped_column(Integer, default=0)
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class RawProduct(Base):
    __tablename__ = "raw_products"
    __table_args__ = (UniqueConstraint("shop_id", "source_product_key", name="uq_raw_shop_key"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    shop_id: Mapped[int] = mapped_column(ForeignKey("shops.id", ondelete="CASCADE"))
    source_product_key: Mapped[str] = mapped_column(String(300))
    original_name: Mapped[str] = mapped_column(Text)
    original_category: Mapped[str] = mapped_column(Text, default="")
    source_url: Mapped[str] = mapped_column(Text, default="")
    raw_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    description_text: Mapped[str] = mapped_column(Text, default="", server_default="")
    first_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class Offer(Base):
    __tablename__ = "offers"
    id: Mapped[int] = mapped_column(primary_key=True)
    raw_product_id: Mapped[int] = mapped_column(ForeignKey("raw_products.id", ondelete="CASCADE"), unique=True)
    product_id: Mapped[int | None] = mapped_column(ForeignKey("products.id", ondelete="SET NULL"), nullable=True)
    shop_id: Mapped[int] = mapped_column(ForeignKey("shops.id", ondelete="CASCADE"))
    price: Mapped[Decimal | None] = mapped_column(Numeric(12, 2), nullable=True)
    currency: Mapped[str] = mapped_column(String(10), default="CNY")
    stock_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    stock_status: Mapped[str] = mapped_column(String(30), default="unknown")
    auto_delivery: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    tags: Mapped[list[str]] = mapped_column(JSON, default=list)
    risk_flags: Mapped[list[str]] = mapped_column(JSON, default=list)
    classification_confidence: Mapped[int] = mapped_column(Integer, default=0)
    delivery_type: Mapped[str] = mapped_column(String(40), default="unknown")
    is_comparable: Mapped[bool] = mapped_column(Boolean, default=False)
    service_period: Mapped[str] = mapped_column(String(40), default="unknown")
    warranty: Mapped[str] = mapped_column(String(40), default="unknown")
    use_scenarios: Mapped[list[str]] = mapped_column(JSON, default=list)
    item_fingerprint: Mapped[str] = mapped_column(String(64), default="")
    snapshot_id: Mapped[int | None] = mapped_column(ForeignKey("catalog_snapshots.id", ondelete="SET NULL"), nullable=True)
    source_url: Mapped[str] = mapped_column(Text, default="")
    observed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    approved: Mapped[bool] = mapped_column(Boolean, default=True)
    hidden_reason: Mapped[str] = mapped_column(Text, default="")
    click_count: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class OfferHistory(Base):
    __tablename__ = "offer_history"
    id: Mapped[int] = mapped_column(primary_key=True)
    offer_id: Mapped[int] = mapped_column(ForeignKey("offers.id", ondelete="CASCADE"))
    price: Mapped[Decimal | None] = mapped_column(Numeric(12, 2), nullable=True)
    currency: Mapped[str] = mapped_column(String(10), default="CNY")
    stock_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    stock_status: Mapped[str] = mapped_column(String(30), default="unknown")
    observed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


PLATFORM_16688 = "16688"


@dataclass(slots=True)
class Classification:
    slug: str | None
    tags: list[str]
    risks: list[str]
    confidence: int
    delivery_type: str
    is_comparable: bool
    service_period: str
    warranty: str
    use_scenarios: list[str]
    item_fingerprint: str
    review_reasons: list[str] = field(default_factory=list)


def norm(text: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[\s_\-—|/\\]+", " ", (str(text or "")).casefold())).strip()


def classify_identity(
    title_text: str,
    category_text: str,
    description_text: str = "",
    source_platform: str = "",
) -> tuple[str | None, bool]:
    from app.services.classifier import _classify_identity

    return _classify_identity(title_text, category_text, description_text, source_platform)


def classify(
    title: str,
    category: str = "",
    raw: dict[str, Any] | None = None,
    *,
    source_platform: str = "",
    price: float | str | Decimal | None = None,
    currency: str = "CNY",
) -> Classification:
    raw = raw or {}
    source_platform = source_platform or str(raw.get("source_platform") or "")
    if price is None and raw:
        price = raw.get("listed_price") if raw.get("listed_price") not in (None, "") else raw.get("price")
    description_values = [raw.get("description", "")]
    category_values = [category]
    if source_platform.strip().casefold() == PLATFORM_16688:
        description_values.extend(raw.get(key, "") for key in ("content", "instruction", "remark"))
        category_value = raw.get("sourceCategory") or raw.get("source_category")
        if isinstance(category_value, dict):
            category_values.append(category_value.get("name", ""))
        elif category_value:
            category_values.append(str(category_value))
    # Import and admin repair must use the same delivery evidence and precedence;
    # otherwise the next refresh silently undoes reviewed classifications.
    result = classify_product(
        title,
        " ".join(str(value or "") for value in category_values),
        " ".join(str(value or "") for value in description_values),
        source_platform=source_platform,
        price=price,
        currency=currency,
    )
    return Classification(
        slug=result.slug,
        tags=result.tags,
        risks=result.risk_flags,
        confidence=result.confidence,
        delivery_type=result.delivery_type,
        is_comparable=result.is_comparable,
        service_period=result.service_period,
        warranty=result.warranty,
        use_scenarios=result.use_scenarios,
        item_fingerprint=result.item_fingerprint,
        review_reasons=result.review_reasons,
    )


def parse_dt(value: Any) -> datetime:
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    text = str(value or "").strip().replace("Z", "+00:00")
    try:
        result = datetime.fromisoformat(text)
        return result if result.tzinfo else result.replace(tzinfo=timezone.utc)
    except ValueError:
        return utcnow()


def parse_decimal(value: Any) -> Decimal | None:
    if value is None or str(value).strip() == "":
        return None
    try:
        amount = Decimal(str(value))
        if not amount.is_finite():
            return None
        return amount.quantize(Decimal("0.01"))
    except (InvalidOperation, ValueError):
        return None


def parse_json(value: Any) -> dict[str, Any]:
    if value is None or (isinstance(value, str) and not value.strip()):
        return {}
    if isinstance(value, dict):
        return value
    try:
        parsed = json.loads(value)
    except (TypeError, json.JSONDecodeError) as exc:
        raise ValueError("raw_json must be a JSON object") from exc
    if not isinstance(parsed, dict):
        raise ValueError("raw_json must be a JSON object")
    return parsed


def stock_status(value: str, count: int | None) -> str:
    from app.services.classifier import normalize_stock

    return normalize_stock(value, count)


RETIRED_PRODUCT_SLUGS = ("zhipu-qingyan-vip", "zhipu-api-credit", "zhipu-account")


def ensure_products(db: Session) -> dict[str, Product]:
    definitions = [
        ("chatgpt-account", "OpenAI", "ChatGPT Free", "Free 普号与基础账号", "account", "聚合公开售卖的 ChatGPT Free 普号和基础账号。"),
        ("chatgpt-plus", "OpenAI", "ChatGPT Plus", "Plus 订阅、代充与成品号", "subscription", "聚合 ChatGPT Plus 的代充、直充、月付与成品号报价。"),
        ("chatgpt-go", "OpenAI", "ChatGPT Go", "Go 订阅、充值与成品号", "subscription", "聚合标题明确标注为 ChatGPT Go 的订阅、充值与成品号公开报价。"),
        ("chatgpt-pro-5x", "OpenAI", "ChatGPT Pro 5x", "Pro 5x 订阅与成品号", "subscription", "聚合明确标注为 ChatGPT Pro 5x 的公开报价。"),
        ("chatgpt-pro-20x", "OpenAI", "ChatGPT Pro 20x", "Pro 20x 订阅与成品号", "subscription", "聚合明确标注为 ChatGPT Pro 20x 的公开报价。"),
        ("chatgpt-pro", "OpenAI", "ChatGPT Pro", "未注明 5x 或 20x 的 Pro", "subscription", "聚合未明确标注 5x 或 20x 倍率的 ChatGPT Pro 公开报价。"),
        ("openai-api-credit", "OpenAI", "OpenAI API 额度", "API Key 与额度商品", "api", "聚合 OpenAI API 额度、余额和 Key 类商品。"),
        ("chatgpt-access-service", "手机接码", "手机接码", "适用于 ChatGPT / OpenAI 的注册验证、手机号接码与开通服务", "service", "聚合明确用于 ChatGPT 或 OpenAI 的手机接码、验证与开通服务公开报价。"),
        ("codex-access", "OpenAI", "Codex 账号与访问", "账号、订阅与访问类商品", "account", "已合并至 ChatGPT Plus。"),
        ("claude-team", "Claude", "Claude Team", "Team 团队版席位与组织号", "subscription", "聚合 Claude Team 团队版席位、拼车与独享组织公开报价。"),
        ("claude-account", "Claude", "Claude 账号", "基础账号与访问类商品", "account", "聚合 Claude 基础账号与访问类公开报价。"),
        ("claude-api-access", "Claude", "Claude API", "API Key、Token 与额度商品", "api", "聚合 Claude API Key、Token 与额度类公开报价。"),
        ("gemini-account", "Gemini", "Gemini 账号", "基础账号与访问类商品", "account", "聚合 Gemini 基础账号与访问类公开报价。"),
        ("gemini-api-access", "Gemini", "Gemini API", "API Key、Token 与额度商品", "api", "聚合 Gemini API Key、Token 与额度类公开报价。"),
        ("grok-super", "Grok", "SuperGrok", "SuperGrok 订阅与代充", "subscription", "聚合 SuperGrok 订阅与代充公开报价。"),
        ("grok-account", "Grok", "Grok 账号", "基础账号与访问类商品", "account", "聚合 Grok 基础账号与访问类公开报价。"),
        ("grok-api-access", "Grok", "Grok API", "API Key、Token 与额度商品", "api", "聚合 Grok API Key、Token 与额度类公开报价。"),
        ("x-account", "X", "X 基础账号", "普通账号与成品号", "account", "聚合公开售卖的 X / Twitter 普通账号与成品号，不包含 Premium 会员权益。"),
        ("x-premium-basic", "X", "X Premium Basic", "Basic 订阅与充值", "subscription", "聚合 X Premium Basic 订阅与充值公开报价。"),
        ("x-premium", "X", "X Premium", "Premium 订阅与充值", "subscription", "聚合 X Premium 订阅与充值公开报价。"),
        ("x-premium-plus", "X", "X Premium+", "Premium+ 订阅与充值", "subscription", "聚合 X Premium+ 订阅与充值公开报价。"),
        ("cursor-pro", "Cursor", "Cursor Pro", "Pro 个人会员订阅", "subscription", "聚合 Cursor Pro 个人订阅与代充公开报价。"),
        ("cursor-business", "Cursor", "Cursor Business", "Business 团队席位", "subscription", "聚合 Cursor Business 商业版与团队席位公开报价。"),
        ("cursor-account", "Cursor", "Cursor 账号", "基础账号与访问类商品", "account", "聚合 Cursor 基础账号与新号公开报价。"),
    ]
    existing = {x.slug: x for x in db.scalars(select(Product))}
    for slug, platform, name, subtitle, product_type, description in product_definitions(definitions):
        item = existing.get(slug)
        if item is None:
            item = Product(slug=slug)
            db.add(item)
            existing[slug] = item
        item.platform = platform
        item.display_name = name
        item.subtitle = subtitle
        item.description = description
        item.product_type = product_type
        item.search_keywords = [name, platform, product_type]
        if slug == "chatgpt-pro":
            item.is_visible = True
    legacy_team = existing.get("chatgpt-team-business")
    if legacy_team is not None:
        legacy_team.is_visible = False
    # 智谱 (Zhipu / GLM) was retired from the public catalog; keep historical
    # rows for audit but never surface them again.
    for retired_slug in RETIRED_PRODUCT_SLUGS:
        retired = existing.get(retired_slug)
        if retired is not None:
            retired.is_visible = False
    merge_legacy_plan_offers(db, existing, Offer)
    return existing


def session_for(url: str):
    from app.services.db_migration import ensure_classification_decisions

    engine = create_engine(url, pool_pre_ping=True)
    Base.metadata.create_all(engine)
    with engine.begin() as conn:
        ensure_classification_decisions(conn)
    return sessionmaker(bind=engine, expire_on_commit=False)()


def begin_snapshot(db: Session, source: str) -> CatalogSnapshot:
    snapshot = CatalogSnapshot(source=source)
    db.add(snapshot)
    db.flush()
    return snapshot


def _record_identity(record: dict[str, Any]) -> tuple[str, str]:
    token = str(record.get("token") or "").strip()
    key = str(record.get("product_key") or record.get("source_product_key") or record.get("product_url") or record.get("product_name") or "").strip()
    return token, key


class OfferBatch:
    """Short-lived identity maps for a single source, inside its savepoint."""

    def __init__(
        self,
        db: Session,
        records: list[dict[str, Any]],
        *,
        decisions: dict[str, Any] | None = None,
        min_llm_confidence: int = 85,
    ):
        self.decisions = decisions
        self.min_llm_confidence = min_llm_confidence
        identities = {_record_identity(row) for row in records}
        tokens = {token for token, _ in identities}
        # Each existing row is about to be updated. Read its latest custom name
        # under NO KEY UPDATE, allowing FK checks while serializing renames.
        shops = (select(Shop).where(Shop.token.in_(tokens)).order_by(Shop.id)
                 .with_for_update(key_share=True).execution_options(populate_existing=True))
        self.shops = {s.token: s for s in db.scalars(shops)}
        pairs = [(self.shops[token].id, key) for token, key in identities if token in self.shops]
        self.products: dict[tuple[int, str], tuple[RawProduct, Offer | None]] = {}
        if pairs:
            rows = db.execute(
                select(RawProduct, Offer)
                .options(defer(RawProduct.raw_json))
                .outerjoin(Offer, Offer.raw_product_id == RawProduct.id)
                .where(tuple_(RawProduct.shop_id, RawProduct.source_product_key).in_(pairs))
            )
            for raw, offer in rows:
                self.products[(raw.shop_id, raw.source_product_key)] = raw, offer


def upsert_offer(
    db: Session,
    record: dict[str, Any],
    products: dict[str, Product],
    snapshot_id: int | None = None,
    *,
    collected_offer_ids: set[int] | None = None,
    collected_new_shop_tokens: set[str] | None = None,
    collected_price_changes: list[Any] | None = None,
    batch: OfferBatch | None = None,
) -> tuple[bool, bool]:
    token, key = _record_identity(record)
    if not token:
        raise ValueError("missing shop token")
    if not key:
        raise ValueError("missing product key")
    if len(key) > 300:
        raise ValueError("product key must be at most 300 characters")
    raw_json = parse_json(record.get("raw_json"))
    shop = batch.shops.get(token) if batch is not None else db.scalar(select(Shop).where(Shop.token == token))
    incoming_platform = str(record.get("source_platform") or "ldxp").strip().casefold().replace("-", "_")
    if shop is not None:
        existing_platform = str(shop.platform or "").strip().casefold().replace("-", "_")
        if existing_platform and existing_platform != incoming_platform:
            raise ValueError(
                f"source token {token!r} belongs to platform {existing_platform!r}, "
                f"cannot import it as {incoming_platform!r}"
            )
    observed_at = parse_dt(record.get("observed_at") or record.get("collected_at") or record.get("scanned_at"))
    if shop is None:
        shop = Shop(token=token, name=str(record.get("shop_name") or token), source_url=str(record.get("shop_url") or ""), platform=incoming_platform)
        db.add(shop); db.flush()
        if batch is not None:
            batch.shops[token] = shop
        if collected_new_shop_tokens is not None:
            collected_new_shop_tokens.add(token)
    if not (shop.custom_name or "").strip():
        shop.name = str(record.get("shop_name") or shop.name or token)
    incoming_shop_url = str(record.get("shop_url") or shop.source_url)
    # Keep a verified official domain/vanity link for this same shop identity.
    # Collector manifests retain their canonical URLs for identity validation.
    official_shop_url = r"https://(?:www\.)?16688\.(?:store|com\.cn)/shop/([A-Za-z0-9._~-]{1,128})"
    current_link = re.fullmatch(official_shop_url, shop.source_url or "")
    incoming_link = re.fullmatch(official_shop_url, incoming_shop_url)
    preserve_official_link = (
        incoming_platform == "16688"
        and current_link is not None
        and incoming_link is not None
        and re.fullmatch(r"S[0-9]+", incoming_link[1]) is not None
        and token == "16688-" + incoming_link[1]
        and re.search(r"[A-Za-z0-9]", current_link[1]) is not None
        and (current_link[1] == incoming_link[1] or re.fullmatch(r"S[0-9]+", current_link[1]) is None)
    )
    if not preserve_official_link:
        shop.source_url = incoming_shop_url
    shop.platform = incoming_platform
    shop.source_score = int(record.get("source_score") or shop.source_score or 0)
    shop.status = str(record.get("shop_status") or "success")
    shop.consecutive_failures = int(record.get("consecutive_failures") or 0)
    success_at = parse_dt(record.get("last_success_at")) if record.get("last_success_at") else observed_at
    if incoming_platform != "ldxp" or not shop.last_seen_at or parse_dt(shop.last_seen_at) < observed_at:
        shop.last_seen_at = observed_at
    if incoming_platform != "ldxp" or not shop.last_success_at or parse_dt(shop.last_success_at) < success_at:
        shop.last_success_at = success_at

    if batch is not None:
        raw, offer = batch.products.get((shop.id, key), (None, None))
    else:
        raw = db.scalar(select(RawProduct).where(RawProduct.shop_id == shop.id, RawProduct.source_product_key == key))
        offer = db.scalar(select(Offer).where(Offer.raw_product_id == raw.id)) if raw is not None else None
    # Checkpoints may already have delivered a later observation before
    # staging began. Carry the row forward without replaying stale metadata.
    if incoming_platform == "ldxp" and offer is not None and parse_dt(offer.observed_at) > observed_at:
        if snapshot_id is not None:
            offer.snapshot_id = snapshot_id
        if collected_offer_ids is not None:
            collected_offer_ids.add(offer.id)
        return False, False
    created = raw is None
    if raw is None:
        raw = RawProduct(shop_id=shop.id, source_product_key=key, original_name=str(record.get("product_name") or ""), first_seen_at=observed_at)
        db.add(raw); db.flush()
    raw.original_name = str(record.get("product_name") or raw.original_name)
    raw.original_category = str(record.get("category_name") or "")
    raw.source_url = str(record.get("product_url") or "")
    if preserve_official_link and re.fullmatch(
        r"https://(?:www\.)?16688\.(?:store|com\.cn)/goods/[A-Za-z0-9._~-]{1,128}", raw.source_url,
    ):
        goods_link = urlsplit(raw.source_url)
        raw.source_url = urlunsplit(goods_link._replace(netloc=urlsplit(shop.source_url).netloc))
    raw.raw_json = raw_json
    raw.description_text = extract_raw_description(raw_json)
    raw.last_seen_at = observed_at

    price = parse_decimal(record.get("listed_price") if record.get("listed_price") not in (None, "") else record.get("price"))
    currency = normalize_currency(record.get("currency"))
    effective_platform = str(record.get("source_platform") or shop.platform or "")
    result = classify(
        raw.original_name,
        raw.original_category,
        raw_json,
        source_platform=effective_platform,
        price=price,
        currency=currency,
    )
    min_llm_confidence = batch.min_llm_confidence if batch is not None else 85
    try:
        from app.services.classification_ai_settings import get_min_auto_approve_confidence
        from app.services.classification_arbiter import (
            CachedDecisionSummary,
            apply_cached_decision,
            compute_classification_hash,
            enqueue_gray_zone_decision,
            lookup_cached_decision,
            should_enqueue_for_arbitration,
        )
        from app.services.classifier import Classification as _ApiClassification

        if batch is None:
            min_llm_confidence = get_min_auto_approve_confidence(db)
        desc_parts = [str(raw_json.get("description") or "")]
        cat_parts = [str(raw.original_category or "")]
        if effective_platform.strip().casefold() == PLATFORM_16688:
            cat_val = raw_json.get("sourceCategory") or raw_json.get("source_category")
            if isinstance(cat_val, dict):
                cat_parts.append(str(cat_val.get("name") or ""))
            elif cat_val:
                cat_parts.append(str(cat_val))
            desc_parts.extend(str(raw_json.get(k) or "") for k in ("content", "instruction", "remark"))
        joined_cat = " ".join(cat_parts)
        joined_desc = " ".join(desc_parts)
        content_hash = compute_classification_hash(
            raw.original_name, joined_cat, joined_desc, price, effective_platform,
        )
        if batch is not None and batch.decisions is not None:
            cached_decision = batch.decisions.get(content_hash)
        else:
            cached_decision = lookup_cached_decision(db, content_hash)
        if cached_decision is not None and cached_decision.status == "resolved":
            api_result = _ApiClassification(
                slug=result.slug,
                tags=result.tags,
                risk_flags=result.risks,
                confidence=result.confidence,
                delivery_type=result.delivery_type,
                is_comparable=result.is_comparable,
                service_period=result.service_period,
                warranty=result.warranty,
                use_scenarios=result.use_scenarios,
                item_fingerprint=result.item_fingerprint,
                review_reasons=result.review_reasons,
            )
            resolved = apply_cached_decision(
                title=raw.original_name,
                category=joined_cat,
                description=joined_desc,
                rule_result=api_result,
                decision=cached_decision,
                min_llm_confidence=min_llm_confidence,
            )
            result = Classification(
                slug=resolved.slug,
                tags=resolved.tags,
                risks=resolved.risk_flags,
                confidence=resolved.confidence,
                delivery_type=resolved.delivery_type,
                is_comparable=resolved.is_comparable,
                service_period=resolved.service_period,
                warranty=resolved.warranty,
                use_scenarios=resolved.use_scenarios,
                item_fingerprint=resolved.item_fingerprint,
                review_reasons=resolved.review_reasons,
            )
        elif cached_decision is None and should_enqueue_for_arbitration(
            slug=result.slug,
            confidence=result.confidence,
            review_reasons=result.review_reasons,
        ):
            enqueued = enqueue_gray_zone_decision(
                db,
                content_hash=content_hash,
                title=raw.original_name,
                category=joined_cat,
                description=joined_desc,
                price=price,
                source_platform=effective_platform,
                rule_slug=result.slug,
                review_reasons=result.review_reasons,
            )
            if enqueued is not None and batch is not None and batch.decisions is not None:
                batch.decisions[content_hash] = CachedDecisionSummary(
                    content_hash=enqueued.content_hash,
                    status=enqueued.status,
                    source_kind=enqueued.source_kind,
                    product_slug=enqueued.product_slug,
                    delivery_type=enqueued.delivery_type,
                    confidence=int(enqueued.confidence or 0),
                )
    except ImportError:
        pass
    except Exception:
        logging.getLogger(__name__).warning("classification_arbiter hook failed during upsert_offer; holding offer for review", exc_info=True)
        result.confidence = min(result.confidence, 65)
    count_raw = record.get("stock_count")
    try: count = int(float(count_raw)) if count_raw not in (None, "") else None
    except (TypeError, ValueError): count = None
    status = stock_status(str(record.get("product_status") or record.get("stock_status") or ""), count)
    changed = False
    is_new_offer = offer is None
    if offer is None:
        offer = Offer(raw_product_id=raw.id, shop_id=shop.id)
        db.add(offer); db.flush()
        if batch is not None:
            batch.products[(shop.id, key)] = raw, offer
        changed = True
    elif offer.price != price or offer.currency != currency or offer.stock_count != count or offer.stock_status != status:
        if (
            collected_price_changes is not None
            and offer.price is not None
            and price is not None
            and offer.price > 0
            and price > 0
            and offer.price != price
        ):
            try:
                from app.services.notification_hub import create_price_change_event
                evt = create_price_change_event(
                    offer_id=offer.id,
                    product_name=raw.original_name,
                    shop_name=shop.name,
                    source_platform=shop.platform,
                    old_price=offer.price,
                    new_price=price,
                    old_currency=offer.currency,
                    currency=currency,
                    product_url=raw.source_url,
                )
                if evt is not None:
                    collected_price_changes.append(evt)
            except Exception:
                pass
        changed = True
    existing_tags = list(offer.tags or [])
    is_manually_locked = (not is_new_offer) and (("manual_override" in existing_tags) or (offer.classification_confidence == 100))
    is_manually_unapproved = (not is_new_offer) and ("manual_unapproved" in existing_tags)
    was_unclassified = offer.product_id is None
    previous_confidence = offer.classification_confidence or 0
    if not is_manually_locked:
        offer.product_id = products[result.slug].id if result.slug and result.slug in products else None
    offer.price = price
    offer.currency = currency
    offer.stock_count = count
    offer.stock_status = status
    raw_delivery = record.get("auto_delivery")
    if isinstance(raw_delivery, bool):
        offer.auto_delivery = raw_delivery
    else:
        delivery = str(raw_delivery or "").strip().casefold()
        offer.auto_delivery = True if delivery in {"是", "true", "1"} else False if delivery in {"否", "false", "0"} else None
    if not is_manually_locked:
        new_tags = list(result.tags)
        if is_manually_unapproved and "manual_unapproved" not in new_tags:
            new_tags.append("manual_unapproved")
        offer.tags = new_tags
        offer.risk_flags = result.risks
        offer.classification_confidence = result.confidence
        offer.delivery_type = result.delivery_type
        offer.is_comparable = result.is_comparable
        offer.service_period = result.service_period
        offer.warranty = result.warranty
        offer.use_scenarios = result.use_scenarios
        offer.item_fingerprint = result.item_fingerprint
    else:
        current_tags = list(offer.tags or [])
        if "manual_override" not in current_tags:
            current_tags.append("manual_override")
        offer.tags = current_tags
    if snapshot_id is not None:
        offer.snapshot_id = snapshot_id
    offer.source_url = raw.source_url
    offer.observed_at = observed_at
    llm_approved = "llm_verified" in (result.tags or []) and result.confidence >= min_llm_confidence
    meets_confidence = result.confidence >= 80 or llm_approved
    if is_new_offer:
        offer.active = True
        offer.approved = result.slug is not None and meets_confidence
    elif not is_manually_locked:
        if offer.product_id is None or not meets_confidence:
            # Demote non-locked offers that dropped to unclassified or low confidence
            # (fixes the one-way approval ratchet where stale misclassifications stayed public).
            offer.approved = False
        elif (
            not is_manually_unapproved
            and (was_unclassified or previous_confidence < 80 or llm_approved)
            and offer.active
            and not str(offer.hidden_reason or "").strip()
        ):
            # Previously unsupported brands or low-confidence offers already have
            # raw rows. A later sync must publish newly recognized high-confidence
            # offers without reviving manually hidden or withdrawn ones.
            offer.approved = True
    offer.updated_at = utcnow()
    if changed:
        db.add(OfferHistory(offer_id=offer.id, price=price, currency=currency, stock_count=count, stock_status=status, observed_at=observed_at))
    if collected_offer_ids is not None:
        collected_offer_ids.add(offer.id)
    return created, changed
