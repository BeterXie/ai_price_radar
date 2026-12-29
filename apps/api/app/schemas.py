from __future__ import annotations

from datetime import date, datetime, timezone
from decimal import Decimal
from typing import Any, Literal

import base64
import binascii
import json
import re
import urllib.parse

from pydantic import BaseModel, ConfigDict, Field, HttpUrl, SecretStr, field_validator, model_validator

from .core.email import normalize_email
from .services.source_platform import normalize_public_https_url


def _normalize_skill_https_url(value: str | None) -> str | None:
    if value is None:
        return None
    cleaned = value.strip()
    if not cleaned:
        return ""
    if re.search(r"[\x00-\x20\x7f]", cleaned):
        raise ValueError("skill URL contains invalid whitespace or control characters")
    parsed = urllib.parse.urlsplit(cleaned)
    if parsed.scheme.casefold() != "https" or not parsed.hostname or parsed.username or parsed.password:
        raise ValueError("skill URL must be an HTTPS URL without credentials")
    return cleaned


def _normalize_skill_demo_url(value: str | None) -> str | None:
    if value is None:
        return None
    cleaned = value.strip()
    if not cleaned:
        return ""
    if re.search(r"[\x00-\x20\x7f\\]", cleaned):
        raise ValueError("demo URL contains invalid characters")
    parsed = urllib.parse.urlsplit(cleaned)
    decoded_path = urllib.parse.unquote(parsed.path)
    segments = decoded_path.split("/")
    if (
        parsed.scheme
        or parsed.netloc
        or parsed.query
        or parsed.fragment
        or not decoded_path.startswith("/demos/")
        or not decoded_path.endswith(".html")
        or any(segment in {".", ".."} for segment in segments)
    ):
        raise ValueError("demo URL must be a local /demos/*.html path")
    return cleaned


class OfficialPriceReferencePublic(BaseModel):
    provider: str
    plan: str
    price: Decimal | None
    currency: str
    billing_period: str
    url: str
    checked_at: date
    note: str


class SourceHealthPublic(BaseModel):
    score: int = Field(ge=0, le=100)
    label: str
    reasons: list[str]


class PriceTrendPoint(BaseModel):
    bucket_at: datetime
    price_currency: str
    trusted_lowest_price: Decimal | None
    median_price: Decimal | None
    in_stock_count: int
    observation_count: int


class OfferPublic(BaseModel):
    id: int
    product_slug: str = ""
    product_name: str = ""
    shop_token: str
    shop_name: str
    source_platform: str
    source_platform_label: str
    source_kind: str
    source_kind_label: str
    original_name: str
    original_category: str
    original_description: str = ""
    description_images: list[str] = Field(default_factory=list)
    description_available: bool = False
    match_snippet: str = ""
    match_terms: list[str] = Field(default_factory=list)
    goods_type: str
    price: Decimal | None
    market_price: Decimal | None
    currency: str
    stock_count: int | None
    stock_status: str
    # stock_status is the shop's last report; stock_state adds freshness:
    # "in_stock" (confirmed), "unconfirmed" (库存待确认: in_stock but older than
    # STOCK_CONFIRM_HOURS) or the original non-stock status.
    stock_state: str = "unknown"
    stock_confirmed: bool = False
    auto_delivery: bool | None
    tags: list[str]
    risk_flags: list[str]
    delivery_type: str
    is_comparable: bool
    service_period: str
    warranty: str
    use_scenarios: list[str]
    item_fingerprint: str
    low_price_warning: str | None = None
    is_trusted_price: bool = False
    source_health: SourceHealthPublic
    source_url: str
    click_count: int = 0
    first_seen_at: datetime
    last_seen_at: datetime
    observed_at: datetime


class ProductCard(BaseModel):
    slug: str
    platform: str
    brand: str
    display_name: str
    subtitle: str
    product_type: str
    price_currency: str
    lowest_price: Decimal | None
    related_lowest_price: Decimal | None
    offer_count: int
    in_stock_count: int
    comparable_offer_count: int
    trusted_offer_count: int = 0
    median_price: Decimal | None = None
    source_count: int = 0
    data_quality_score: int = Field(default=0, ge=0, le=100)
    data_quality_label: str = "数据不足"
    official_reference: OfficialPriceReferencePublic | None = None
    last_updated_at: datetime | None
    tags: list[str]


class PricePoint(BaseModel):
    observed_at: datetime
    price: Decimal | None
    currency: str
    stock_status: str


class DeliveryPriceSummary(BaseModel):
    delivery_type: str
    price_currency: str
    lowest_price: Decimal | None
    offer_count: int
    in_stock_count: int


class OfferGroupPublic(BaseModel):
    product_slug: str
    product_name: str
    fingerprint: str
    representative: OfferPublic
    offer_count: int
    shop_count: int
    in_stock_count: int
    price_currency: str
    lowest_price: Decimal | None
    highest_price: Decimal | None
    click_count: int = 0
    latest_observed_at: datetime | None
    # Observation time of the representative offer shown on the group row.
    representative_observed_at: datetime | None = None


class ProductActivityPublic(BaseModel):
    product_slug: str
    click_count: int


class CatalogActivityResponse(BaseModel):
    window_days: int
    start_at: datetime
    end_at: datetime
    items: list[ProductActivityPublic]


class QuoteActivityPublic(BaseModel):
    offer_id: int
    click_count: int


class QuoteActivityResponse(BaseModel):
    window_days: int
    start_at: datetime
    end_at: datetime
    items: list[QuoteActivityPublic]


class ProductDetail(ProductCard):
    description: str
    highest_price: Decimal | None
    offer_group_count: int
    price_breakdown: list[DeliveryPriceSummary]
    snapshot_id: int | None
    snapshot_at: datetime | None
    offers: list[OfferPublic] = Field(default_factory=list)
    offer_groups: list[OfferGroupPublic] = Field(default_factory=list)
    history: list[PricePoint] = Field(default_factory=list)
    trend: list[PriceTrendPoint] = Field(default_factory=list)


class ProductHistoryResponse(BaseModel):
    trend: list[PriceTrendPoint] = Field(default_factory=list)
    generated_at: datetime | None = None
    snapshot_id: int | None = None


class OfferPageResponse(BaseModel):
    items: list[OfferPublic]


class OfferGroupPageResponse(BaseModel):
    items: list[OfferGroupPublic]
    total: int
    offer_total: int
    snapshot_id: int | None


class CatalogOfferGroupPageResponse(OfferGroupPageResponse):
    in_stock_count: int
    comparable_offer_count: int = 0
    trusted_offer_count: int = 0
    metrics_note: str = "统计范围为当前筛选条件、当前已发布快照和有效时间窗口。"
    last_updated_at: datetime | None
    snapshot_at: datetime | None


class GroupOffersResponse(BaseModel):
    items: list[OfferPublic]


class OfferDescriptionResponse(BaseModel):
    offer_id: int
    original_description: str
    description_images: list[str] = Field(default_factory=list)


class ShopProduct(BaseModel):
    """A standard product represented by a shop's current public offers."""

    slug: str
    display_name: str
    offer_count: int
    in_stock_count: int


class ShopOfferLifetimeSignal(BaseModel):
    window_days: int
    median_days: float | None
    sample_size: int


class ShopChurnSignal(BaseModel):
    window_days: int
    new_count: int | None
    gone_count: int | None
    sample_size: int


class ShopPriceChangeSignal(BaseModel):
    window_days: int
    change_count: int | None
    per_offer: float | None
    offer_sample_size: int


class ShopLowPriceSignal(BaseModel):
    flagged_count: int
    share: float | None
    sample_size: int


class ShopWarrantyCount(BaseModel):
    warranty: str
    count: int


class ShopAutoDeliverySignal(BaseModel):
    auto_count: int
    manual_count: int
    unknown_count: int
    share: float | None
    sample_size: int


class ShopCorrectionSignal(BaseModel):
    total: int
    resolved: int
    merchant_responded: int


class ShopTrustSignals(BaseModel):
    """Observed shop facts, each with its own sample; never a composite score."""

    computed_at: datetime
    listed_days: int | None
    offer_lifetime: ShopOfferLifetimeSignal
    churn: ShopChurnSignal
    price_changes: ShopPriceChangeSignal
    low_price: ShopLowPriceSignal
    warranty_mix: list[ShopWarrantyCount] = Field(default_factory=list)
    warranty_sample_size: int = 0
    auto_delivery: ShopAutoDeliverySignal
    corrections: ShopCorrectionSignal


class OfferDetailPublic(OfferPublic):
    shop_signals: ShopTrustSignals | None = None


class ShopDetail(BaseModel):
    token: str
    name: str
    description: str = ""
    source_url: str
    platform: str
    source_platform: str
    source_platform_label: str
    source_kind: str
    source_kind_label: str
    status: str
    first_seen_at: datetime
    last_success_at: datetime | None
    last_seen_at: datetime | None
    consecutive_failures: int
    source_health: SourceHealthPublic
    offer_count: int
    today_clicks: int = 0
    total_clicks: int = 0
    products: list[ShopProduct] = Field(default_factory=list)
    trust_signals: ShopTrustSignals | None = None
    offers: list[OfferPublic]


class OfferClickResponse(BaseModel):
    success: bool = True
    recorded: bool = True
    click_count: int = 0


class ShopCard(BaseModel):
    """Lightweight shop summary for directory listings and SEO pages."""

    token: str
    name: str
    source_url: str
    source_platform: str
    source_platform_label: str
    offer_count: int
    in_stock_count: int
    product_count: int
    first_seen_at: datetime
    last_seen_at: datetime | None
    last_success_at: datetime | None
    product_slugs: list[str] = Field(default_factory=list)


class ShopListResponse(BaseModel):
    items: list[ShopCard]
    total: int


class CatalogResponse(BaseModel):
    items: list[ProductCard]
    total: int
    offer_count: int
    in_stock_count: int
    comparable_offer_count: int = 0
    trusted_offer_count: int = 0
    metrics_note: str = "统计范围为当前筛选条件、当前已发布快照和有效时间窗口。"
    snapshot_id: int | None
    snapshot_at: datetime | None


class CatalogSnapshotPublic(BaseModel):
    id: int | None
    published_at: datetime | None


class SitemapSource(BaseModel):
    offer_count: int
    last_updated_at: datetime


class SitemapProduct(BaseModel):
    slug: str
    brand: str
    last_updated_at: datetime
    comparable_offer_count: int = 0
    sources: dict[str, SitemapSource] = Field(default_factory=dict)


class CatalogSitemap(BaseModel):
    snapshot_id: int | None
    snapshot_at: datetime | None
    items: list[SitemapProduct]
    shop_tokens: list[str]


class SourcePlatformMeta(BaseModel):
    id: str
    label: str


class SiteNoticeOut(BaseModel):
    enabled: bool = True
    badge: str = "最新动态"
    title: str = ""
    content: str = ""
    link_text: str = ""
    link_url: str = ""


class CommunityNoticeOut(BaseModel):
    enabled: bool = True
    title: str = "加入 AI 比价交流群"
    desc: str = "第一时间获取各大卡网最新特价、库存补货、封号避坑与 API 渠道动态。"
    qq_group: str = "938741334"
    qq_url: str = ""
    btn_text: str = "一键加入 QQ 群"


class AlipayPacket(BaseModel):
    enabled: bool = False
    title: str = Field(default="支付宝红包", min_length=1, max_length=12)
    badge: str = Field(default="官方立减", max_length=8)
    headline: str = Field(default="先扫码领红包，再购买更省钱", min_length=1, max_length=32)
    description: str = Field(
        default="支付宝官方消费红包，扫码领取立减金额，随后使用支付宝支付即可自动抵扣。",
        min_length=1, max_length=100,
    )
    model_config = ConfigDict(str_strip_whitespace=True)


class AlipayPacketContent(AlipayPacket):
    png: str


class MetaResponse(BaseModel):
    platforms: list[str]
    brands: list[str]
    source_platforms: list[SourcePlatformMeta]
    product_types: list[str]
    tags: list[str]
    advertise_enabled: bool = False
    ad_slots_enabled: bool = True
    relay_hub_enabled: bool = True
    relay_station_count: int = 0
    bot_enabled: bool = True
    site_notice: SiteNoticeOut | None = None
    community_notice: CommunityNoticeOut | None = None
    alipay_packet_enabled: bool = False


class ReportCreate(BaseModel):
    offer_id: int | None = None
    product_slug: str | None = Field(default=None, max_length=160, pattern=r"^[a-z0-9][a-z0-9-]*$")
    kind: Literal["correction", "unavailable", "misclassified", "fraud_concern", "shop_request", "other"] = "correction"
    message: str = Field(min_length=10, max_length=2000)
    contact: str = Field(default="", max_length=200)


class ReportOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    offer_id: int | None
    product_slug: str | None
    kind: str
    message: str
    contact: str
    status: str
    public_summary: str = ""
    merchant_response: str = ""
    resolved_at: datetime | None = None
    created_at: datetime


class ShopRequestCreate(BaseModel):
    source_type: Literal[
        "auto", "ldxp", "dujiao_next", "merchant_json", "merchant_feed", "16688",
        "woocommerce", "kmdian", "schema_org", "acg_faka", "other", "independent",
    ] = "auto"
    declared_platform: Literal[
        "auto", "ldxp", "dujiao_next", "merchant_json", "merchant_feed", "16688",
        "woocommerce", "kmdian", "schema_org", "acg_faka", "other", "independent",
    ] | None = None
    shop_url: HttpUrl
    shop_name: str = Field(default="", max_length=120)
    contact: str = Field(min_length=3, max_length=200)
    note: str = Field(default="", max_length=1000)
    authorization_confirmed: Literal[True]
    consent_version: Literal["shop-source-submission-v1"]

    @field_validator("contact")
    @classmethod
    def validate_contact_email(cls, value: str) -> str:
        return normalize_email(value)

    @field_validator("shop_name")
    @classmethod
    def validate_shop_name(cls, value: str) -> str:
        cleaned = re.sub(r"[\r\n\t\x00-\x1f\x7f]+", " ", str(value or "")).strip()
        cleaned = cleaned.replace("<", "").replace(">", "").strip()
        cleaned = re.sub(r" +", " ", cleaned)
        return cleaned

    @field_validator("note")
    @classmethod
    def validate_note(cls, value: str) -> str:
        cleaned = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]+", "", str(value or "")).strip()
        cleaned = re.sub(r"\n{3,}", "\n\n", cleaned)
        return cleaned



class ShopRequestOut(BaseModel):
    source_type: str
    declared_platform: str
    detected_platform: str
    detection_message: str = ""
    workflow_status: str
    status: Literal["submitted", "already_pending", "already_known"]
    request_id: int | None = None
    shop_token: str


class SourceIntakeOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    report_id: int | None
    source_type: str
    declared_platform: str
    detected_platform: str
    workflow_status: str
    source_key: str
    source_url: str
    shop_name: str
    contact_email: str
    note: str
    origin: str
    status: str
    decision_note: str
    failure_reason: str
    attempt_count: int
    product_count: int
    lease_expires_at: datetime | None
    approved_at: datetime | None
    started_at: datetime | None
    finished_at: datetime | None
    created_at: datetime
    updated_at: datetime
    email_status: dict[str, str] = Field(default_factory=dict)


class SourceIntakeReject(BaseModel):
    reason: str = Field(min_length=1, max_length=500)

    @field_validator("reason")
    @classmethod
    def validate_reason(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("rejection reason is required")
        return value


class SourceIntakeUpdatePlatform(BaseModel):
    platform: Literal["ldxp", "dujiao_next", "woocommerce", "16688", "kmdian", "merchant_json", "schema_org", "acg_faka", "other"]


class SourceIntakeApprove(BaseModel):
    platform: Literal["ldxp", "dujiao_next", "woocommerce", "16688", "kmdian", "merchant_json", "schema_org", "acg_faka", "other"] | None = None



class SourceIntakeClaimRequest(BaseModel):
    limit: int = Field(default=20, ge=1, le=100)
    lease_seconds: int = Field(default=900, ge=60, le=24 * 60 * 60)


class SourceDetectionClaimRequest(BaseModel):
    limit: int = Field(default=20, ge=1, le=100)
    lease_seconds: int = Field(default=300, ge=30, le=30 * 60)
    scope: Literal["all", "16688", "other"] = "all"


class SourceDetectionClaimOut(BaseModel):
    intake_id: int
    source_url: str
    declared_platform: str
    attempt_count: int
    lease_expires_at: datetime


class SourceDetectionResult(BaseModel):
    status: Literal["pending_review", "validation_failed"]
    attempt_count: int = Field(ge=1)
    detected_platform: Literal[
        "ldxp", "dujiao_next", "merchant_json", "woocommerce", "16688", "schema_org", "acg_faka", "other", "unknown",
    ] = "unknown"
    source_url: str = Field(default="", max_length=2000)
    source_key: str = Field(default="", max_length=300)
    shop_name: str = Field(default="", max_length=120)
    product_count: int = Field(default=0, ge=0)
    failure_reason: str = Field(default="", max_length=500)


class SourceIntakeClaimOut(BaseModel):
    intake_id: int
    source_type: Literal["ldxp"]
    source_key: str
    source_url: str
    shop_name: str
    attempt_count: int
    lease_expires_at: datetime


class SourceIntakeResult(BaseModel):
    status: Literal["validated", "no_products", "validation_failed", "onboarded"]
    attempt_count: int = Field(ge=1)
    product_count: int = Field(default=0, ge=0)
    failure_reason: str = Field(default="", max_length=500)
    published: bool = False

    @field_validator("failure_reason")
    @classmethod
    def normalize_failure_reason(cls, value: str) -> str:
        return " ".join(value.split())[:500]


class DiscoveryRunCreate(BaseModel):
    trigger: Literal["scheduled", "manual", "deploy"] = "scheduled"
    adapters: list[str] = Field(default_factory=list, max_length=20)


class DiscoveryRunFinish(BaseModel):
    status: Literal["succeeded", "partial", "failed"]
    discovered_raw_count: int = Field(default=0, ge=0)
    normalized_count: int = Field(default=0, ge=0)
    duplicate_count: int = Field(default=0, ge=0)
    new_candidate_count: int = Field(default=0, ge=0)
    reverified_count: int = Field(default=0, ge=0)
    detected_count: int = Field(default=0, ge=0)
    ai_matched_count: int = Field(default=0, ge=0)
    auto_approved_count: int = Field(default=0, ge=0)
    pending_review_count: int = Field(default=0, ge=0)
    validation_failed_count: int = Field(default=0, ge=0)
    promoted_intake_count: int = Field(default=0, ge=0)
    adapter_stats: dict[str, int] = Field(default_factory=dict)
    platform_stats: dict[str, int] = Field(default_factory=dict)
    failure_stats: dict[str, int] = Field(default_factory=dict)
    note: str = Field(default="", max_length=2000)


class DiscoveryCandidateUpsert(BaseModel):
    run_id: int | None = None
    discovered_url: str = Field(min_length=1, max_length=2000)
    platform_hint: str = Field(default="unknown", max_length=30)
    discovered_by: str = Field(min_length=1, max_length=100)
    matched_query: str = Field(default="", max_length=300)


class DiscoveryCandidateBatch(BaseModel):
    items: list[DiscoveryCandidateUpsert] = Field(min_length=1, max_length=100)


class DiscoveryCandidateClaimRequest(BaseModel):
    limit: int = Field(default=20, ge=1, le=100)
    lease_seconds: int = Field(default=900, ge=60, le=24 * 60 * 60)
    scope: Literal["all", "16688", "other"] = "all"


class DiscoveryCandidateClaimOut(BaseModel):
    candidate_id: int
    candidate_key: str
    canonical_url: str
    platform_hint: str
    attempt_count: int
    lease_expires_at: datetime


class DiscoveryCandidateResult(BaseModel):
    status: Literal["detected", "no_match", "validation_failed"]
    attempt_count: int = Field(ge=1)
    detected_platform: str = Field(default="unknown", max_length=30)
    detected_source_key: str = Field(default="", max_length=300)
    detected_source_url: str = Field(default="", max_length=2000)
    total_product_count: int = Field(default=0, ge=0)
    ai_product_count: int = Field(default=0, ge=0)
    sample_products: list[dict[str, object]] = Field(default_factory=list, max_length=5)
    fingerprints: list[str] = Field(default_factory=list, max_length=50)
    confidence_score: int = Field(default=0, ge=0, le=100)
    failure_reason: str = Field(default="", max_length=500)


class SourceCandidateOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    candidate_key: str
    canonical_origin: str
    discovered_url: str
    canonical_url: str
    platform_hint: str
    detected_platform: str
    detected_source_key: str
    detected_source_url: str
    discovery_sources: list[str]
    matched_queries: list[str]
    fingerprints: list[str]
    sample_products: list[dict[str, object]]
    total_product_count: int
    ai_product_count: int
    confidence_score: int
    status: str
    failure_reason: str
    decision_note: str
    attempt_count: int
    first_seen_at: datetime
    last_seen_at: datetime
    last_verified_at: datetime | None
    next_verify_at: datetime | None
    lease_expires_at: datetime | None
    promoted_intake_id: int | None
    discovery_run_id: int | None
    created_at: datetime
    updated_at: datetime


class SourceDiscoveryRunOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    trigger: str
    adapters: list[str]
    status: str
    started_at: datetime
    finished_at: datetime | None
    discovered_raw_count: int
    normalized_count: int
    duplicate_count: int
    new_candidate_count: int
    reverified_count: int
    detected_count: int
    ai_matched_count: int
    auto_approved_count: int
    pending_review_count: int
    validation_failed_count: int
    promoted_intake_count: int
    adapter_stats: dict[str, int]
    platform_stats: dict[str, int]
    failure_stats: dict[str, int]
    note: str
    created_at: datetime


class SourceCandidateAction(BaseModel):
    reason: str = Field(default="", max_length=500)


class SourceCandidateCleanupRequest(BaseModel):
    statuses: list[str] = Field(
        default_factory=lambda: ["no_match", "validation_failed", "disabled"]
    )


class SourceCandidateCleanupOut(BaseModel):
    deleted_count: int
    statuses: list[str]


class NotificationOutboxOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    event_type: str
    recipient: str
    subject: str
    status: str
    attempt_count: int
    next_attempt_at: datetime
    last_error: str
    dedupe_key: str
    created_at: datetime
    sent_at: datetime | None


class PublicCorrection(BaseModel):
    id: int
    offer_id: int | None
    kind: str
    public_summary: str
    merchant_response: str
    resolved_at: datetime | None
    created_at: datetime


class PublicCorrectionPage(BaseModel):
    items: list[PublicCorrection]
    total: int


class WeeklyReportSummary(BaseModel):
    week: str
    year: int
    week_number: int
    starts_at: datetime
    ends_at: datetime
    headline: str


class WeeklyReportListOut(BaseModel):
    items: list[WeeklyReportSummary]


class WeeklyReportPriceChange(BaseModel):
    slug: str
    display_name: str
    brand: str
    price_currency: str
    trusted_lowest_price: Decimal | None
    previous_trusted_lowest_price: Decimal | None
    change_percent: float | None
    observation_count: int


class WeeklyReportShop(BaseModel):
    token: str
    name: str


class WeeklyReportShopBlock(BaseModel):
    count: int
    items: list[WeeklyReportShop]


class WeeklyReportRelay(BaseModel):
    id: int
    name: str
    sample_count: int
    success_rate: float | None
    candy_sample_count: int
    candy_pass_rate: float | None


class WeeklyReportOut(WeeklyReportSummary):
    price_currency: str
    products: list[WeeklyReportPriceChange]
    drops: list[WeeklyReportPriceChange]
    rises: list[WeeklyReportPriceChange]
    new_shops: WeeklyReportShopBlock
    stopped_shops: WeeklyReportShopBlock
    relays: list[WeeklyReportRelay] | None
    corrections_resolved: int
    previous_week: str | None
    next_week: str | None
    generated_at: datetime



class AdminOfferUpdate(BaseModel):
    approved: bool | None = None
    active: bool | None = None
    product_slug: str | None = None
    hidden_reason: str | None = Field(default=None, max_length=500)
    apply_to_similar: bool = False

    @field_validator("approved", "active")
    @classmethod
    def reject_null_flags(cls, value: bool | None) -> bool:
        if value is None:
            raise ValueError("offer flags cannot be null")
        return value

    @field_validator("hidden_reason")
    @classmethod
    def clear_hidden_reason(cls, value: str | None) -> str:
        return value or ""


class AdminReportUpdate(BaseModel):
    status: Literal["open", "reviewing", "resolved", "rejected"]
    public_summary: str | None = Field(default=None, max_length=500)
    merchant_response: str | None = Field(default=None, max_length=1000)


class AdminStats(BaseModel):
    shops: int
    products: int
    offers: int
    public_offers: int
    restricted_offers: int = 0
    unclassified_offers: int = 0
    open_corrections: int
    pending_source_intakes: int
    # Backward-compatible alias; the UI uses the explicit fields above.
    open_reports: int
    total_users: int = 0
    last_scan_at: datetime | None
    product_counts: dict[str, int] = Field(default_factory=dict)
    brand_counts: dict[str, int] = Field(default_factory=dict)


class BotAISettings(BaseModel):
    model_config = ConfigDict(extra="forbid")
    enabled: bool = False
    base_url: str = Field(default="", max_length=500)
    model: str = Field(default="", max_length=150)
    api_style: Literal["chat_completions", "responses"] = "chat_completions"

    @field_validator("base_url")
    @classmethod
    def validate_base_url(cls, value: str) -> str:
        value = value.strip().rstrip("/")
        if not value:
            return value
        parsed = urllib.parse.urlsplit(value)
        if re.search(r"[\x00-\x20\x7f\\\\]", value) or not parsed.hostname or parsed.username or parsed.password or parsed.query or parsed.fragment:
            raise ValueError("接口地址不能包含密钥、查询参数或空白字符")
        if parsed.scheme != "https" and not (parsed.scheme == "http" and parsed.hostname in {"localhost", "127.0.0.1", "::1"}):
            raise ValueError("接口地址须使用 HTTPS；本地调试可使用 HTTP")
        if parsed.path.endswith(("/chat/completions", "/responses")):
            raise ValueError("请填写 API 基础地址，不包含 /chat/completions 或 /responses")
        # Accessing port also rejects malformed or out-of-range port numbers.
        parsed.port
        return value

    @field_validator("model")
    @classmethod
    def validate_model(cls, value: str) -> str:
        value = value.strip()
        if re.search(r"[\x00-\x1f\x7f]", value):
            raise ValueError("模型名不能包含控制字符")
        return value


class BotAISettingsUpdate(BotAISettings):
    api_key: SecretStr | None = Field(default=None, max_length=4096)
    clear_api_key: bool = False


class BotAISettingsOut(BotAISettings):
    api_key_configured: bool = False


class ClassificationAISettings(BotAISettings):
    enabled: bool = True
    use_bot_ai_fallback: bool = True
    daily_limit: int = Field(default=300, ge=10, le=5000)
    min_auto_approve_confidence: int = Field(default=85, ge=70, le=100)


class ClassificationAISettingsUpdate(ClassificationAISettings):
    api_key: SecretStr | None = Field(default=None, max_length=4096)
    clear_api_key: bool = False


class ClassificationAISettingsOut(ClassificationAISettings):
    api_key_configured: bool = False
    bot_ai_fallback_available: bool = False
    effective_source: Literal["dedicated", "bot_ai", "disabled"] = "disabled"
    effective_model: str = ""
    pending_count: int = 0
    needs_manual_count: int = 0
    resolved_count: int = 0


class ClassificationDecisionOut(BaseModel):
    id: int
    content_hash: str
    source_kind: str
    status: str
    product_slug: str | None = None
    delivery_type: str | None = None
    confidence: int = 0
    reason: str = ""
    sample_title: str = ""
    sample_category: str = ""
    sample_price: Decimal | None = None
    source_platform: str = ""
    rule_slug: str | None = None
    review_reasons: list[str] = Field(default_factory=list)
    model_version: str = ""
    prompt_version: str = ""
    attempts: int = 0
    last_error: str = ""
    created_at: datetime
    updated_at: datetime


class ClassificationDecisionResolve(BaseModel):
    product_slug: str = ""
    reason: str = Field(default="管理员人工确认分类模式", max_length=300)


class OfferProbeClaimRequest(BaseModel):
    platform: Literal["16688"] = "16688"
    limit: int = Field(default=5, ge=1, le=20)
    lease_seconds: int = Field(default=60, ge=15, le=300)


class OfferProbeClaimOut(BaseModel):
    probe_id: int
    offer_id: int
    platform: str
    target_key: str
    priority: int
    lease_expires_at: datetime


class OfferProbeResultIn(BaseModel):
    status: Literal["done", "failed"] = "done"
    stock_status: Literal["in_stock", "out_of_stock", "unavailable", "unknown"] | None = None
    stock_count: int | None = Field(default=None, ge=0, le=10_000_000)
    price: Decimal | None = Field(default=None, ge=0, le=1_000_000)
    error: str = Field(default="", max_length=300)
    lease_expires_at: datetime | None = None


class AdminSettingsOut(BaseModel):
    alipay_packet: AlipayPacket = Field(default_factory=AlipayPacket)
    alipay_packet_png: str = ""
    advertise_enabled: bool = False
    ad_slots_enabled: bool = True
    relay_hub_enabled: bool = True
    bot_enabled: bool = True
    site_notice_enabled: bool = True
    site_notice_badge: str = "最新动态"
    site_notice_title: str = ""
    site_notice_content: str = ""
    site_notice_link_text: str = ""
    site_notice_link_url: str = ""
    community_enabled: bool = True
    community_title: str = "加入 AI 比价交流群"
    community_desc: str = "第一时间获取各大卡网最新特价、库存补货、封号避坑与 API 渠道动态。"
    community_qq_group: str = "938741334"
    community_qq_url: str = ""
    community_btn_text: str = "一键加入 QQ 群"


class AdminSettingsUpdate(BaseModel):
    alipay_packet: AlipayPacket | None = None
    alipay_packet_png: str | None = Field(default=None, min_length=1, max_length=400_000)
    advertise_enabled: bool | None = None
    ad_slots_enabled: bool | None = None
    relay_hub_enabled: bool | None = None
    bot_enabled: bool | None = None
    site_notice_enabled: bool | None = None
    site_notice_badge: str | None = None
    site_notice_title: str | None = None
    site_notice_content: str | None = None
    site_notice_link_text: str | None = None
    site_notice_link_url: str | None = None
    community_enabled: bool | None = None
    community_title: str | None = None
    community_desc: str | None = None
    community_qq_group: str | None = None
    community_qq_url: str | None = None
    community_btn_text: str | None = None

    @field_validator("alipay_packet_png")
    @classmethod
    def validate_packet_png(cls, value: str | None) -> str | None:
        if not value:
            return value
        try:
            data = base64.b64decode(value, validate=True)
        except (ValueError, binascii.Error):
            raise ValueError("Invalid QR image encoding") from None
        # The admin cropper always exports a 384 × 384 PNG with a white quiet zone.
        if (not data.startswith(b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x01\x80\x00\x00\x01\x80")
                or not data.endswith(b"\x00\x00\x00\x00IEND\xaeB`\x82")):
            raise ValueError("Expected a 384 × 384 PNG")
        return value

    @field_validator("site_notice_link_url", "community_qq_url")
    @classmethod
    def validate_public_link(cls, value: str | None, info) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        if not cleaned:
            return ""
        if re.search(r"[\x00-\x20\x7f]", cleaned):
            raise ValueError("link URL contains invalid whitespace or control characters")
        if info.field_name == "site_notice_link_url":
            if not cleaned.startswith("/") or cleaned.startswith("//"):
                raise ValueError("site notice link must be an internal path")
            decoded = urllib.parse.unquote(cleaned)
            path = decoded.split("?", 1)[0].split("#", 1)[0]
            if "\\" in decoded or any(segment in {".", ".."} for segment in path.split("/")):
                raise ValueError("internal link URL is invalid")
            parsed_internal = urllib.parse.urlsplit(cleaned)
            if parsed_internal.scheme or parsed_internal.netloc:
                raise ValueError("site notice link must be an internal path")
            return cleaned
        parsed = urllib.parse.urlsplit(cleaned)
        if parsed.scheme.casefold() != "https" or not parsed.hostname or parsed.username or parsed.password:
            raise ValueError("link URL must be an internal path or public HTTPS URL")
        return cleaned


class CommunitySkillSummaryOut(BaseModel):
    id: int
    slug: str
    kind: str
    title: str
    cover_url: str = ""
    subtitle: str = ""
    summary: str = ""
    author_name: str = ""
    author_url: str = ""
    repo_url: str = ""
    stars_count: int = 0
    install_command: str = ""
    prompt_template: str = ""
    demo_url: str = ""
    demo_type: str = "none"

    tags: list[str] = Field(default_factory=list)
    target_models: list[str] = Field(default_factory=list)
    related_product_slug: str | None = None
    is_pinned: bool = False
    is_visible: bool = True
    sort_order: int = 0
    view_count: int = 0
    copy_count: int = 0
    created_at: datetime
    updated_at: datetime


class RelatedProductSummary(BaseModel):
    slug: str
    platform: str
    display_name: str
    subtitle: str = ""
    product_type: str = "other"


class CommunitySkillDetailOut(CommunitySkillSummaryOut):
    content_markdown: str = ""
    prompt_template: str = ""
    related_product: RelatedProductSummary | None = None



class CommunitySkillPageOut(BaseModel):
    items: list[CommunitySkillSummaryOut]
    total: int
    page: int
    page_size: int
    kinds: list[str] = Field(default_factory=list)
    all_tags: list[str] = Field(default_factory=list)


class AdminCommunitySkillCreate(BaseModel):
    slug: str = Field(min_length=1, max_length=160)
    kind: str = Field(default="skill", max_length=40)
    title: str = Field(min_length=1, max_length=200)
    subtitle: str = Field(default="", max_length=200)
    summary: str = Field(default="", max_length=1000)
    content_markdown: str = Field(default="")
    prompt_template: str = Field(default="")
    author_name: str = Field(default="", max_length=100)
    author_url: str = Field(default="", max_length=500)
    repo_url: str = Field(default="", max_length=500)
    stars_count: int = Field(default=0, ge=0)
    install_command: str = Field(default="", max_length=1000)
    demo_url: str = Field(default="", max_length=500)
    demo_type: str = Field(default="none", max_length=40)
    tags: list[str] = Field(default_factory=list)
    target_models: list[str] = Field(default_factory=list)
    related_product_slug: str | None = Field(default=None, max_length=160)
    is_pinned: bool = False
    is_visible: bool = True
    sort_order: int = 0

    @field_validator("slug")
    @classmethod
    def validate_slug(cls, value: str) -> str:
        cleaned = value.strip().casefold()
        if re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", cleaned) is None:
            raise ValueError("slug must contain lowercase letters, numbers, and single hyphens only")
        return cleaned

    @field_validator("author_url", "repo_url")
    @classmethod
    def validate_https_urls(cls, value: str) -> str:
        return _normalize_skill_https_url(value) or ""

    @field_validator("demo_url")
    @classmethod
    def validate_demo_url(cls, value: str) -> str:
        return _normalize_skill_demo_url(value) or ""


class AdminCommunitySkillUpdate(BaseModel):
    slug: str | None = Field(default=None, min_length=1, max_length=160)
    kind: str | None = Field(default=None, max_length=40)
    title: str | None = Field(default=None, min_length=1, max_length=200)
    subtitle: str | None = Field(default=None, max_length=200)
    summary: str | None = Field(default=None, max_length=1000)
    content_markdown: str | None = None
    prompt_template: str | None = None
    author_name: str | None = Field(default=None, max_length=100)
    author_url: str | None = Field(default=None, max_length=500)
    repo_url: str | None = Field(default=None, max_length=500)
    stars_count: int | None = Field(default=None, ge=0)
    install_command: str | None = Field(default=None, max_length=1000)
    demo_url: str | None = Field(default=None, max_length=500)
    demo_type: str | None = Field(default=None, max_length=40)
    tags: list[str] | None = None
    target_models: list[str] | None = None
    related_product_slug: str | None = Field(default=None, max_length=160)
    is_pinned: bool | None = None
    is_visible: bool | None = None
    sort_order: int | None = None

    @field_validator("slug")
    @classmethod
    def validate_slug(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip().casefold()
        if re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", cleaned) is None:
            raise ValueError("slug must contain lowercase letters, numbers, and single hyphens only")
        return cleaned

    @field_validator("author_url", "repo_url")
    @classmethod
    def validate_https_urls(cls, value: str | None) -> str | None:
        return _normalize_skill_https_url(value)

    @field_validator("demo_url")
    @classmethod
    def validate_demo_url(cls, value: str | None) -> str | None:
        return _normalize_skill_demo_url(value)

    @field_validator(
        "kind",
        "title",
        "subtitle",
        "summary",
        "content_markdown",
        "prompt_template",
        "author_name",
        "author_url",
        "repo_url",
        "stars_count",
        "install_command",
        "demo_url",
        "demo_type",
        "tags",
        "target_models",
        "is_pinned",
        "is_visible",
        "sort_order",
    )
    @classmethod
    def reject_null_non_nullable_fields(cls, value: Any) -> Any:
        if value is None:
            raise ValueError("field cannot be null")
        return value


class UserRead(BaseModel):
    id: int
    email: str | None = None
    nickname: str = ""
    avatar_url: str = ""
    has_qq_bound: bool = False
    has_password: bool = False
    created_at: datetime


class EmailCodeRequest(BaseModel):
    email: str = Field(min_length=3, max_length=200)
    scene: str | None = None

    @field_validator("email")
    @classmethod
    def normalize_email_address(cls, value: str) -> str:
        return normalize_email(value)


class EmailCodeResponse(BaseModel):
    success: bool
    retry_after: int = 60
    message: str


class EmailVerifyRequest(BaseModel):
    email: str = Field(min_length=3, max_length=200)
    code: str = Field(pattern=r"^\d{6}$")

    @field_validator("email")
    @classmethod
    def normalize_email_address(cls, value: str) -> str:
        return normalize_email(value)


class AuthSessionResponse(BaseModel):
    authenticated: bool
    user: UserRead | None = None


class PasswordLoginRequest(BaseModel):
    email: str = Field(min_length=3, max_length=200)
    # Deliberately permissive bounds: the authoritative policy lives in
    # services.password_auth and only applies when *setting* a password. A
    # stricter login-side pattern would answer 422 (schema) instead of the
    # generic 400 and leak which credentials can exist.
    password: str = Field(min_length=1, max_length=128)

    @field_validator("email")
    @classmethod
    def normalize_email_address(cls, value: str) -> str:
        return normalize_email(value)


class SetPasswordRequest(BaseModel):
    password: str = Field(min_length=1, max_length=128)
    # Required only when the account already has a password (change flow);
    # the router enforces that conditionally.
    current_password: str | None = Field(default=None, max_length=128)


class PasswordUpdateResponse(BaseModel):
    success: bool
    message: str
    has_password: bool = True


class UserBotBindingRead(BaseModel):
    id: int
    channel: str
    target_id: str
    is_active: bool
    notify_price_drop: bool
    notify_price_hike: bool
    created_at: datetime


class UserBotBindingUpdate(BaseModel):
    is_active: bool | None = None
    notify_price_drop: bool | None = None
    notify_price_hike: bool | None = None


class QQBotBindingStartResponse(BaseModel):
    session_id: str
    bind_code: str
    qrcode_url: str = ""
    expires_in_seconds: int = 300
    instruction: str = "请使用手机 QQ 扫描二维码进行授权绑定"


class BotCommandRequest(BaseModel):
    text: str = Field(min_length=1, max_length=500)
    channel: str = Field(default="qq", max_length=30)
    sender_id: str = Field(default="", max_length=100)


class BotCommandResponse(BaseModel):
    reply: str


class UserSubscriptionRead(BaseModel):
    id: int
    product_slug: str
    product_name: str
    platform: str
    target_price: Decimal | None = None
    current_min_price: Decimal | None = None
    current_currency: str = "CNY"
    stock_count: int = 0
    notify_email: bool
    notify_bot: bool
    created_at: datetime
    updated_at: datetime


class UserSubscriptionCreateOrUpdate(BaseModel):
    product_slug: str = Field(min_length=1, max_length=120)
    create_only: bool = False
    target_price: Decimal | None = Field(default=None, ge=0, le=Decimal("99999999.99"), max_digits=10, decimal_places=2)
    notify_email: bool = True
    notify_bot: bool = True


class UserSubscriptionPatch(BaseModel):
    target_price: Decimal | None = Field(default=None, ge=0, le=Decimal("99999999.99"), max_digits=10, decimal_places=2)
    notify_email: bool | None = None
    notify_bot: bool | None = None


class UserSubscriptionListOut(BaseModel):
    items: list[UserSubscriptionRead]
    count: int
    email_bound: bool
    bot_bound: bool


class CouponRead(BaseModel):
    id: int
    reward_type: str = "coupon"
    name: str
    code: str
    usage_note: str = ""
    allow_lucky_drop: bool = True
    discount_amount: Decimal
    min_spend: Decimal
    shop_name: str
    shop_url: str
    shop_id: int | None = None
    is_assigned: bool
    assigned_at: datetime | None = None
    expires_at: datetime
    is_used: bool = False
    created_at: datetime
    coupon_batch_id: int = 0
    campaign_id: int | None = None


class UserCouponListOut(BaseModel):
    items: list[CouponRead]
    count: int


class CouponRedeemRequest(BaseModel):
    code: str = Field(min_length=1, max_length=1000)

    @field_validator("code")
    @classmethod
    def validate_code_bytes(cls, value: str) -> str:
        if len(value.strip().encode("utf-8")) > 1500:
            raise ValueError("code exceeds maximum UTF-8 byte length (1500 bytes)")
        return value


class CouponClaimResponse(BaseModel):
    success: bool
    message: str
    coupon: CouponRead | None = None


class CampaignRead(BaseModel):
    id: int
    campaign_code: str
    title: str
    reward_type: str = "coupon"
    coupon_batch_id: int
    shop_id: int | None = None
    shop_url: str | None = None
    shop_name: str | None = None
    max_per_user: int
    total_quota: int
    claimed_count: int
    is_active: bool
    expires_at: datetime
    created_at: datetime


class CouponDropStatus(BaseModel):
    enabled: bool
    probability: int
    has_stock: bool
    remaining_stock: int
    has_coupon_stock: bool = False
    has_account_stock: bool = False
    eligible_for_account: bool = False
    account_min_age_minutes: int = 5


class CouponDropQualificationResponse(BaseModel):
    success: bool = True
    eligible: bool = False
    claim_token: str = ""


class CouponDropClaimRequest(BaseModel):
    claim_token: str = Field(min_length=20, max_length=2000)


class CouponDropTrackRequest(BaseModel):
    page: str = Field(default="", max_length=200)
    extra_data: dict[str, Any] = Field(default_factory=dict)

    @field_validator("extra_data")
    @classmethod
    def validate_extra_data(cls, value: dict[str, Any]) -> dict[str, Any]:
        if len(value) > 20:
            raise ValueError("extra_data contains too many keys")
        encoded = json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        if len(encoded) > 4096:
            raise ValueError("extra_data is too large")
        return value


class AdminCouponStats(BaseModel):
    total_coupons: int
    assigned_coupons: int
    unassigned_coupons: int
    unassigned_coupon_rewards: int = 0
    unassigned_account_rewards: int = 0
    used_coupons: int
    total_campaigns: int
    drop_enabled: bool
    drop_probability: int
    dynamic_drop: bool
    daily_drop_limit: int
    account_drop_share: int = 15
    account_daily_drop_limit: int = 3
    account_cooldown_days: int = 7
    max_account_cooldown_days: int = 90
    account_min_register_minutes: int = 5
    drop_trigger_count: int = 0
    expired_unassigned_coupons: int = 0


class AdminCouponCleanupExpiredOut(BaseModel):
    deleted_count: int
    message: str


class AdminCouponSettingsUpdate(BaseModel):
    drop_enabled: bool | None = None
    drop_probability: int | None = Field(default=None, ge=0, le=100)
    dynamic_drop: bool | None = None
    daily_drop_limit: int | None = Field(default=None, ge=1, le=1000)
    account_drop_share: int | None = Field(default=None, ge=0, le=100)
    account_daily_drop_limit: int | None = Field(default=None, ge=0, le=1000)
    account_cooldown_days: int | None = Field(default=None, ge=1, le=90)
    account_min_register_minutes: int | None = Field(default=None, ge=0, le=10080)


class AdminCouponImportRequest(BaseModel):
    reward_type: Literal["coupon", "account"] = "coupon"
    name: str = Field(default="专享立减券", min_length=1, max_length=120)
    discount_amount: Decimal = Field(default=Decimal("5.00"), ge=0, max_digits=10, decimal_places=2)
    min_spend: Decimal = Field(default=Decimal("15.00"), ge=0, max_digits=10, decimal_places=2)
    expires_at: datetime | None = None
    shop_name: str = Field(default="", max_length=100)
    shop_url: str = ""
    shop_id: int | None = None
    usage_note: str = Field(default="", max_length=500)
    allow_lucky_drop: bool = True
    coupon_batch_id: int = 0
    codes_text: str = Field(min_length=1)

    @field_validator("shop_url")
    @classmethod
    def validate_shop_url(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            return ""
        try:
            return normalize_public_https_url(cleaned)
        except ValueError as exc:
            raise ValueError("shop_url must be a public HTTPS URL") from exc

    @field_validator("expires_at")
    @classmethod
    def validate_future_expiry(cls, value: datetime | None) -> datetime | None:
        if value is None:
            return None
        normalized = value if value.tzinfo is not None else value.replace(tzinfo=timezone.utc)
        if normalized.astimezone(timezone.utc) <= datetime.now(timezone.utc):
            raise ValueError("expires_at must be in the future")
        return normalized

    @model_validator(mode="after")
    def validate_reward_fields(self) -> AdminCouponImportRequest:
        if self.reward_type == "coupon" and self.discount_amount <= 0:
            raise ValueError("discount_amount must be greater than 0 for shop coupons")
        return self


class AdminCouponSyncRequest(BaseModel):
    # Merchant API token; sent in the body (not the URL) so it never lands in
    # access logs or reverse-proxy logs.
    token: str = Field(default="", max_length=200)


class AdminCouponImportResponse(BaseModel):
    success: bool
    imported_count: int
    skipped_count: int
    message: str


class AdminCouponPageOut(BaseModel):
    items: list[CouponRead]
    total: int
    page: int
    page_size: int


class AdminCampaignCreate(BaseModel):
    campaign_code: str = Field(min_length=2, max_length=64)
    title: str = Field(min_length=2, max_length=120)
    reward_type: Literal["coupon", "account"] = "coupon"
    coupon_batch_id: int = 0
    shop_id: int | None = None
    shop_url: str | None = None
    shop_name: str | None = None
    max_per_user: int = Field(default=1, ge=1)
    total_quota: int = Field(default=100, ge=1)
    expires_at: datetime | None = None

    @field_validator("shop_url")
    @classmethod
    def validate_shop_url(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        if not cleaned:
            return None
        try:
            return normalize_public_https_url(cleaned)
        except ValueError as exc:
            raise ValueError("shop_url must be a public HTTPS URL") from exc

    @field_validator("expires_at")
    @classmethod
    def validate_future_expiry(cls, value: datetime | None) -> datetime | None:
        if value is None:
            return None
        normalized = value if value.tzinfo is not None else value.replace(tzinfo=timezone.utc)
        if normalized.astimezone(timezone.utc) <= datetime.now(timezone.utc):
            raise ValueError("expires_at must be in the future")
        return normalized


class AdminUserItem(BaseModel):
    id: int
    email: str | None = None
    nickname: str = ""
    avatar_url: str = ""
    has_qq_bound: bool = False
    has_bot_bound: bool = False
    bot_channel: str | None = None
    bot_target_id: str | None = None
    bot_active: bool = False
    is_active: bool = True
    created_at: datetime
    last_login_at: datetime | None = None
    last_login_ip: str = ""
    last_active_at: datetime | None = None
    session_duration_seconds: int = 0
    total_duration_seconds: int = 0
    is_online: bool = False
    button_click_count: int = 0
    coupon_count: int = 0
    active_coupon_count: int = 0
    used_coupon_count: int = 0


class AdminUserPageOut(BaseModel):
    items: list[AdminUserItem]
    total: int
    page: int
    limit: int


class AdminUserStatsOut(BaseModel):
    total_users: int = 0
    active_today: int = 0
    active_7d: int = 0
    online_now: int = 0
    total_clicks: int = 0
    total_coupons_held: int = 0


class AdminUserSessionItem(BaseModel):
    token: str
    ip_address: str = ""
    user_agent: str = ""
    created_at: datetime
    last_active_at: datetime | None = None
    duration_seconds: int = 0
    is_active: bool = False


class AdminUserActionLogItem(BaseModel):
    id: int
    action_type: str
    action_name: str
    target_id: str = ""
    page: str = ""
    ip_address: str = ""
    extra_data: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime


class AdminUserDetailOut(BaseModel):
    user: AdminUserItem
    sessions: list[AdminUserSessionItem] = Field(default_factory=list)
    coupons: list[CouponRead] = Field(default_factory=list)
    action_logs: list[AdminUserActionLogItem] = Field(default_factory=list)
    bot_bindings: list[UserBotBindingRead] = Field(default_factory=list)
    subscription_count: int = 0


class AdminBroadcastCreate(BaseModel):
    operation_key: str = Field(min_length=16, max_length=64, pattern=r"^[A-Za-z0-9._:-]+$")
    title: str = Field(min_length=1, max_length=200)
    content: str = Field(min_length=1, max_length=5000)
    channels: list[Literal["email", "bot"]] = Field(
        default_factory=lambda: ["email", "bot"], min_length=1, max_length=2
    )

    @field_validator("title", "content")
    @classmethod
    def validate_non_blank_text(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("broadcast text must not be blank")
        return cleaned

    @field_validator("channels")
    @classmethod
    def validate_unique_channels(cls, value: list[str]) -> list[str]:
        if len(set(value)) != len(value):
            raise ValueError("broadcast channels must be unique")
        return value


class AdminUserStatusUpdate(BaseModel):
    is_active: bool = Field(strict=True)


class AdminBroadcastItem(BaseModel):
    id: int
    operation_key: str
    title: str
    content: str
    channels: list[str] = Field(default_factory=list)
    target_user_count: int = 0
    email_sent_count: int = 0
    bot_sent_count: int = 0
    status: str = "sent"
    created_by: str = "admin"
    created_at: datetime


class AdminBroadcastAudienceOut(BaseModel):
    total_users: int = 0
    email_users: int = 0
    bot_users: int = 0
    total_reach: int = 0


class UserTrackClickRequest(BaseModel):
    button_name: str = Field(min_length=1, max_length=100)
    button_id: str = Field(default="", max_length=100)
    page: str = Field(default="", max_length=200)
    target_url: str = Field(default="", max_length=500)
    extra_data: dict[str, Any] = Field(default_factory=dict)

    @field_validator("extra_data")
    @classmethod
    def validate_extra_data(cls, value: dict[str, Any]) -> dict[str, Any]:
        if len(value) > 20:
            raise ValueError("extra_data contains too many keys")
        encoded = json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        if len(encoded) > 4096:
            raise ValueError("extra_data is too large")
        return value


class UserHeartbeatResponse(BaseModel):
    status: str = "ok"
    online_seconds: int = 0
    is_online: bool = True


# ---------------------------------------------------------------------------
# Ad slots (广告栏位) and relay stations (中转站)
# ---------------------------------------------------------------------------

AD_PLACEMENTS = ("home_hero", "catalog_top", "product_offers", "relay_hub", "claude_feed", "claude_detail", "openai_feed", "openai_detail", "gemini_feed", "gemini_detail", "shop_submit", "sidebar")
AdPlacement = Literal["home_hero", "catalog_top", "product_offers", "relay_hub", "claude_feed", "claude_detail", "openai_feed", "openai_detail", "gemini_feed", "gemini_detail", "shop_submit", "sidebar"]


def _clean_public_link(value: str | None, *, allow_internal: bool = True) -> str | None:
    """Accept an internal path or a public HTTPS URL; reject anything else."""
    if value is None:
        return None
    cleaned = value.strip()
    if not cleaned:
        return ""
    if re.search(r"[\x00-\x20\x7f]", cleaned):
        raise ValueError("链接包含非法空白或控制字符")
    if allow_internal and cleaned.startswith("/") and not cleaned.startswith("//"):
        decoded = urllib.parse.unquote(cleaned)
        path = decoded.split("?", 1)[0].split("#", 1)[0]
        if "\\" in decoded or any(segment in {".", ".."} for segment in path.split("/")):
            raise ValueError("站内链接无效")
        parsed_internal = urllib.parse.urlsplit(cleaned)
        if parsed_internal.scheme or parsed_internal.netloc:
            raise ValueError("站内链接无效")
        return cleaned
    return normalize_public_https_url(cleaned)


def _clean_string_list(value: list[str] | None, *, max_items: int, max_length: int) -> list[str] | None:
    if value is None:
        return None
    cleaned: list[str] = []
    for item in value:
        text = str(item or "").strip()
        if not text:
            continue
        if len(text) > max_length:
            raise ValueError(f"条目长度不能超过 {max_length} 个字符")
        if text not in cleaned:
            cleaned.append(text)
    if len(cleaned) > max_items:
        raise ValueError(f"最多只能填写 {max_items} 个条目")
    return cleaned


class AdSlotBase(BaseModel):
    placement: AdPlacement = "catalog_top"
    title: str = Field(min_length=1, max_length=120)
    description: str = Field(default="", max_length=600)
    sponsor_name: str = Field(default="", max_length=100)
    badge: str = Field(default="广告", max_length=20)
    cta_text: str = Field(default="了解详情", max_length=40)
    link_url: str = Field(default="", max_length=1000)
    image_url: str = Field(default="", max_length=1000)
    sort_order: int = Field(default=100, ge=0, le=100000)
    is_enabled: bool = True
    starts_at: datetime | None = None
    ends_at: datetime | None = None

    @field_validator("title", "description", "sponsor_name", "badge", "cta_text")
    @classmethod
    def strip_text(cls, value: str) -> str:
        return value.strip()

    @field_validator("link_url")
    @classmethod
    def validate_link_url(cls, value: str) -> str:
        return _clean_public_link(value) or ""

    @field_validator("image_url")
    @classmethod
    def validate_image_url(cls, value: str) -> str:
        return _clean_public_link(value, allow_internal=True) or ""


class AdSlotCreate(AdSlotBase):
    pass


class AdSlotUpdate(BaseModel):
    placement: AdPlacement | None = None
    title: str | None = Field(default=None, min_length=1, max_length=120)
    description: str | None = Field(default=None, max_length=600)
    sponsor_name: str | None = Field(default=None, max_length=100)
    badge: str | None = Field(default=None, max_length=20)
    cta_text: str | None = Field(default=None, max_length=40)
    link_url: str | None = Field(default=None, max_length=1000)
    image_url: str | None = Field(default=None, max_length=1000)
    sort_order: int | None = Field(default=None, ge=0, le=100000)
    is_enabled: bool | None = None
    starts_at: datetime | None = None
    ends_at: datetime | None = None
    clear_schedule: bool = False

    @field_validator("title", "description", "sponsor_name", "badge", "cta_text")
    @classmethod
    def strip_text(cls, value: str | None) -> str | None:
        return value.strip() if value is not None else None

    @field_validator("link_url", "image_url")
    @classmethod
    def validate_links(cls, value: str | None) -> str | None:
        return _clean_public_link(value)


class AdSlotOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    placement: str
    title: str
    description: str = ""
    sponsor_name: str = ""
    badge: str = "广告"
    cta_text: str = "了解详情"
    link_url: str = ""
    image_url: str = ""
    sort_order: int = 100
    is_enabled: bool = True
    starts_at: datetime | None = None
    ends_at: datetime | None = None
    click_count: int = 0
    created_at: datetime | None = None
    updated_at: datetime | None = None


class AdSlotPublic(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    placement: str
    title: str
    description: str = ""
    sponsor_name: str = ""
    badge: str = "广告"
    cta_text: str = "了解详情"
    link_url: str = ""
    image_url: str = ""


class AdSlotListOut(BaseModel):
    items: list[AdSlotPublic]
    enabled: bool = True


class RelayMonitoringConfig(BaseModel):
    base_url: str = Field(default="", max_length=1000)
    api_key: SecretStr | None = Field(default=None, max_length=1000)
    probe_protocol: Literal["openai", "anthropic", "gemini"] = "openai"
    probe_model: str = Field(default="", max_length=120)
    monitor_enabled: bool = False

    @field_validator("base_url")
    @classmethod
    def validate_base_url(cls, value: str) -> str:
        if not value.strip():
            return ""
        cleaned = normalize_public_https_url(value.strip())
        parsed = urllib.parse.urlsplit(cleaned)
        if parsed.query or parsed.fragment or parsed.port not in (None, 443):
            raise ValueError("Base URL 必须是无查询参数的公开 HTTPS 地址，仅支持 443 端口")
        return cleaned.rstrip("/")

    @field_validator("probe_model")
    @classmethod
    def clean_probe_model(cls, value: str) -> str:
        value = value.strip()
        if value and not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._:/@+\-]{0,119}", value):
            raise ValueError("检测模型必须是接口使用的模型 ID")
        return value

    @field_validator("api_key")
    @classmethod
    def clean_api_key(cls, value: SecretStr | None) -> SecretStr | None:
        if value is None:
            return None
        raw = value.get_secret_value().strip()
        if raw and (not raw.isascii() or any(ord(ch) < 33 or ord(ch) == 127 for ch in raw)):
            raise ValueError("密钥格式无效")
        return SecretStr(raw)


class RelayGroup(BaseModel):
    id: str = Field(min_length=1, max_length=120)
    name: str = Field(min_length=1, max_length=120)
    ratio: float | None = Field(default=None, ge=0, allow_inf_nan=False)
    effective_ratio: float | None = Field(default=None, ge=0, allow_inf_nan=False)
    description: str = Field(default="", max_length=500)
    # None means the upstream has not disclosed the group/model relation.
    models: list[str] | None = Field(default=None, max_length=2000)

    @field_validator("id", "name", "description")
    @classmethod
    def clean_group_text(cls, value: str) -> str:
        return value.strip()

    @field_validator("id", "name")
    @classmethod
    def require_group_name(cls, value: str) -> str:
        if not value:
            raise ValueError("分组标识和名称不能为空")
        return value

    @field_validator("models")
    @classmethod
    def clean_group_models(cls, value: list[str] | None) -> list[str] | None:
        if value is None:
            return None
        if any(not item.strip() or len(item) > 200 for item in value):
            raise ValueError("分组模型 ID 无效")
        return list(dict.fromkeys(item.strip() for item in value))


class RelayGroupConfig(BaseModel):
    groups: list[RelayGroup] = Field(default_factory=list, max_length=100)

    @field_validator("groups")
    @classmethod
    def unique_group_ids(cls, value: list[RelayGroup]) -> list[RelayGroup]:
        if len({group.id for group in value}) != len(value):
            raise ValueError("分组标识不能重复")
        return value


class RelayStationBase(RelayMonitoringConfig, RelayGroupConfig):
    name: str = Field(min_length=1, max_length=100)
    url: str = Field(default="", max_length=1000)
    tagline: str = Field(default="", max_length=160)
    description: str = Field(default="", max_length=2000)
    supported_models: list[str] = Field(default_factory=list)
    price_note: str = Field(default="", max_length=200)
    billing_note: str = Field(default="", max_length=120)
    tags: list[str] = Field(default_factory=list)
    is_sponsored: bool = False
    is_enabled: bool = True
    sort_order: int = Field(default=100, ge=0, le=100000)

    @field_validator("name", "tagline", "description", "price_note", "billing_note")
    @classmethod
    def strip_text(cls, value: str) -> str:
        return value.strip()

    @field_validator("url")
    @classmethod
    def validate_url(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            return ""
        return normalize_public_https_url(cleaned)

    @field_validator("supported_models")
    @classmethod
    def validate_models(cls, value: list[str]) -> list[str]:
        return _clean_string_list(value, max_items=40, max_length=60) or []

    @field_validator("tags")
    @classmethod
    def validate_tags(cls, value: list[str]) -> list[str]:
        return _clean_string_list(value, max_items=12, max_length=30) or []


class RelayStationCreate(RelayStationBase):
    pass


class RelayStationUpdate(RelayMonitoringConfig, RelayGroupConfig):
    review_status: Literal["approved", "rejected"] | None = None
    name: str | None = Field(default=None, min_length=1, max_length=100)
    url: str | None = Field(default=None, max_length=1000)
    tagline: str | None = Field(default=None, max_length=160)
    description: str | None = Field(default=None, max_length=2000)
    supported_models: list[str] | None = None
    price_note: str | None = Field(default=None, max_length=200)
    billing_note: str | None = Field(default=None, max_length=120)
    tags: list[str] | None = None
    is_sponsored: bool | None = None
    is_enabled: bool | None = None
    sort_order: int | None = Field(default=None, ge=0, le=100000)

    @field_validator("name", "tagline", "description", "price_note", "billing_note")
    @classmethod
    def strip_text(cls, value: str | None) -> str | None:
        return value.strip() if value is not None else None

    @field_validator("url")
    @classmethod
    def validate_url(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        if not cleaned:
            return ""
        return normalize_public_https_url(cleaned)

    @field_validator("supported_models")
    @classmethod
    def validate_models(cls, value: list[str] | None) -> list[str] | None:
        return _clean_string_list(value, max_items=40, max_length=60)

    @field_validator("tags")
    @classmethod
    def validate_tags(cls, value: list[str] | None) -> list[str] | None:
        return _clean_string_list(value, max_items=12, max_length=30)


class RelayProbeSampleOut(BaseModel):
    checked_at: datetime
    status: str
    latency_ms: int


class RelayPelicanArtworkSummary(BaseModel):
    id: int
    checked_at: datetime
    latency_ms: int
    first_token_ms: int | None = None
    probe_model: str = ""


class RelayPelicanArtworkOut(RelayPelicanArtworkSummary):
    station_id: int
    prompt: str = ""
    response_html: str = ""


class RelayHealthOut(BaseModel):
    status: str = "not_checked"
    checked_at: datetime | None = None
    probe_model: str = ""
    probe_protocol: str = "openai"
    latency_ms: int | None = None
    connect_latency_ms: int | None = None
    availability_7d: float | None = None
    sample_count_7d: int = 0
    diagnostic_count_7d: int = 0
    cache_hit_rate_24h: float | None = Field(default=None, description="近 24 小时逐次缓存率先排除零命中，再各去掉一个最高值和最低值后的算术平均（百分数）；不足 3 个非零有效样本时为 null。")
    cache_sample_count_24h: int = Field(default=0, description="近 24 小时排除零命中后、去除极值前的有效缓存样本数；极值并列时也仅各去掉一条。")
    cache_attempt_count_24h: int = 0
    cache_probe_status: str | None = None
    first_token_p50_ms: int | None = None
    first_token_sample_count_24h: int = 0
    success_rate_24h: float | None = None
    sample_count_24h: int = 0
    diagnostic_count_24h: int = 0
    p95_latency_ms: int | None = None
    recent_samples: list[RelayProbeSampleOut] = Field(default_factory=list)
    pelican_artworks: list[RelayPelicanArtworkSummary] = Field(default_factory=list)
    pelican_latest_status: str | None = None
    pelican_latest_error: str | None = None
    pelican_latest_at: datetime | None = None
    pelican_sample_count: int = 0


class RelayHistoryDayOut(BaseModel):
    date: str = Field(description="Asia/Shanghai calendar day (YYYY-MM-DD).")
    sample_count: int = Field(default=0, description="Probes of the current monitor revision, excluding configuration diagnostics.")
    success_count: int = 0
    diagnostic_count: int = 0
    availability: float | None = None
    candy_passed_count: int = 0
    candy_failed_count: int = 0
    candy_pass_rate: float | None = None
    latency_p50_ms: int | None = None
    first_token_p50_ms: int | None = None


class RelayIncidentOut(BaseModel):
    kind: Literal["outage", "candy_degradation"]
    started_at: datetime
    last_failed_at: datetime
    ended_at: datetime | None = Field(default=None, description="First recovering probe; null while ongoing.")
    ongoing: bool = False
    probe_count: int
    status: str | None = Field(default=None, description="Most common probe status during an outage.")
    http_status_class: str | None = Field(default=None, description="Most common HTTP status class during an outage, e.g. 5xx.")


class RelayHistoryOut(BaseModel):
    station_id: int
    probe_model: str = ""
    probe_protocol: str = "openai"
    timezone: str = "Asia/Shanghai"
    days: int = 30
    window_start: datetime
    window_end: datetime
    daily: list[RelayHistoryDayOut] = Field(default_factory=list)
    incidents: list[RelayIncidentOut] = Field(default_factory=list)


class RelaySubmissionCreate(RelayStationBase):
    tagline: str = Field(min_length=1, max_length=160)
    description: str = Field(min_length=1, max_length=2000)
    price_note: str = Field(min_length=1, max_length=200)
    billing_note: str = Field(min_length=1, max_length=120)
    contact: str = Field(min_length=3, max_length=200)
    note: str = Field(default="", max_length=1000)
    authorization_confirmed: Literal[True]

    @field_validator("tagline", "description", "price_note", "billing_note")
    @classmethod
    def require_public_profile(cls, value: str) -> str:
        if not value:
            raise ValueError("请完整填写中转站公开展示资料")
        return value

    @field_validator("contact")
    @classmethod
    def validate_contact(cls, value: str) -> str:
        return normalize_email(value)

    @model_validator(mode="after")
    def require_probe_credentials(self):
        if not self.url or not self.base_url or not self.api_key or not self.api_key.get_secret_value() or not self.probe_model:
            raise ValueError("中转站申请必须填写站点地址、Base URL、检测密钥和模型 ID")
        return self


class RelayModelInfo(BaseModel):
    id: str
    name: str = ""
    description: str = ""
    provider: str = ""
    context_token_limit: int | None = None
    input_token_limit: int | None = None
    output_token_limit: int | None = None
    capabilities: list[str] = Field(default_factory=list)


class RelayGroupCatalog(BaseModel):
    status: str = "not_checked"
    source: Literal["", "key_billing", "public_pricing", "public_model_plaza"] = ""
    checked_at: datetime | None = None
    synced_at: datetime | None = None
    groups: list[RelayGroup] = Field(default_factory=list)


class RelayModelCatalog(BaseModel):
    status: str = "not_checked"
    checked_at: datetime | None = None
    synced_at: datetime | None = None
    models: list[RelayModelInfo] = Field(default_factory=list)
    truncated: bool = False
    group_catalog: RelayGroupCatalog = Field(default_factory=RelayGroupCatalog)


class RelayStationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    base_url: str = ""
    has_api_key: bool = False
    probe_protocol: str = "openai"
    probe_model: str = ""
    monitor_enabled: bool = False
    review_status: str = "approved"
    contact_email: str = ""
    submission_note: str = ""
    health: RelayHealthOut | None = None
    name: str
    url: str = ""
    tagline: str = ""
    description: str = ""
    supported_models: list[str] = Field(default_factory=list)
    model_catalog: RelayModelCatalog = Field(default_factory=RelayModelCatalog)
    groups: list[RelayGroup] = Field(default_factory=list)
    price_note: str = ""
    billing_note: str = ""
    tags: list[str] = Field(default_factory=list)
    is_sponsored: bool = False
    is_enabled: bool = True
    sort_order: int = 100
    click_count: int = 0
    created_at: datetime | None = None
    updated_at: datetime | None = None


class RelayStationPublic(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    url: str = ""
    tagline: str = ""
    description: str = ""
    supported_models: list[str] = Field(default_factory=list)
    model_catalog: RelayModelCatalog = Field(default_factory=RelayModelCatalog)
    model_count: int = 0
    models_deferred: bool = False
    groups: list[RelayGroup] = Field(default_factory=list)
    price_note: str = ""
    billing_note: str = ""
    tags: list[str] = Field(default_factory=list)
    is_sponsored: bool = False
    click_count: int = 0
    updated_at: datetime | None = None
    health: RelayHealthOut = Field(default_factory=RelayHealthOut)


class RelayStationListOut(BaseModel):
    items: list[RelayStationPublic]
    total: int = 0
    enabled: bool = True


class RelayPageSnapshot(BaseModel):
    schema_version: Literal["pricememo.relays.v1"] = "pricememo.relays.v1"
    revision: str
    generated_at: datetime
    relays: RelayStationListOut
    sponsors: AdSlotListOut
    advertise_enabled: bool = False


class PromoClickResponse(BaseModel):
    status: str = "ok"
    click_count: int = 0


def _validate_totp_secret_str(value: str) -> str:
    import base64

    cleaned = re.sub(r"[\s\-]+", "", str(value or "")).upper()
    if not cleaned:
        raise ValueError("2FA 密钥不能为空")
    if not re.fullmatch(r"[A-Z2-7]+=*", cleaned):
        raise ValueError("2FA 密钥格式无效，仅支持 Base32 字符（A-Z、2-7）")
    stripped = cleaned.rstrip("=")
    if len(stripped) < 8 or len(stripped) > 256:
        raise ValueError("2FA 密钥长度需在 8 到 256 个字符之间")
    padded = stripped + ("=" * (-len(stripped) % 8))
    try:
        decoded = base64.b32decode(padded, casefold=False)
    except Exception as exc:
        raise ValueError("2FA 密钥不是有效的 Base32 编码") from exc
    if len(decoded) < 5:
        raise ValueError("2FA 密钥字节数过短")
    return base64.b32encode(decoded).decode("ascii").rstrip("=")


class UserTotpCreate(BaseModel):
    name: str = Field(default="", max_length=120)
    issuer: str = Field(default="", max_length=120)
    secret: SecretStr = Field(min_length=8, max_length=320)
    digits: Literal[6, 8] = 6
    period: int = Field(default=30, ge=15, le=120)
    note: str = Field(default="", max_length=240)

    @field_validator("name", "issuer", "note")
    @classmethod
    def clean_totp_text(cls, value: str) -> str:
        return value.strip()

    @field_validator("secret")
    @classmethod
    def clean_totp_secret(cls, value: SecretStr) -> SecretStr:
        return SecretStr(_validate_totp_secret_str(value.get_secret_value()))


class UserTotpUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, max_length=120)
    issuer: str | None = Field(default=None, max_length=120)
    secret: SecretStr | None = Field(default=None, max_length=320)
    digits: Literal[6, 8] | None = None
    period: int | None = Field(default=None, ge=15, le=120)
    note: str | None = Field(default=None, max_length=240)

    @field_validator("name", "issuer", "note")
    @classmethod
    def clean_totp_text(cls, value: str | None) -> str | None:
        return value.strip() if value is not None else None

    @field_validator("secret")
    @classmethod
    def clean_totp_secret(cls, value: SecretStr | None) -> SecretStr | None:
        if value is None:
            return None
        raw = value.get_secret_value().strip()
        if not raw:
            return None
        return SecretStr(_validate_totp_secret_str(raw))


class UserTotpSyncRequest(BaseModel):
    entries: list[UserTotpCreate] = Field(default_factory=list, max_length=200)


class UserTotpRead(BaseModel):
    id: int
    name: str = ""
    issuer: str = ""
    secret: str
    digits: int = 6
    period: int = 30
    note: str = ""
    created_at: datetime
    updated_at: datetime


class UserTotpListOut(BaseModel):
    items: list[UserTotpRead]
    count: int


class UserShopOut(BaseModel):
    intake_id: int
    source_url: str
    source_platform: str
    source_platform_label: str
    status: str
    workflow_status: str
    decision_note: str = ""
    failure_reason: str = ""
    product_count: int = 0
    shop_token: str = ""
    shop_url: str = ""
    shop_name: str = ""
    description: str = ""
    shop_status: str = ""
    shop_is_visible: bool = False
    offer_count: int = 0
    total_clicks: int = 0
    last_success_at: datetime | None = None
    can_edit: bool = False
    is_shop_linked: bool = False
    created_at: datetime
    updated_at: datetime


class UserShopListOut(BaseModel):
    items: list[UserShopOut]
    count: int


class UserShopUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    shop_name: str | None = Field(default=None, max_length=120)
    description: str | None = Field(default=None, max_length=1000)

    @field_validator("shop_name")
    @classmethod
    def clean_shop_name(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("店铺名称不能为空")
        return cleaned

    @field_validator("description")
    @classmethod
    def clean_description(cls, value: str | None) -> str | None:
        return value.strip() if value is not None else None


class UserRelayStationUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, min_length=1, max_length=100)
    tagline: str | None = Field(default=None, max_length=160)
    description: str | None = Field(default=None, max_length=2000)
    supported_models: list[str] | None = None
    price_note: str | None = Field(default=None, max_length=200)
    billing_note: str | None = Field(default=None, max_length=120)
    tags: list[str] | None = None
    groups: list[RelayGroup] | None = Field(default=None, max_length=100)
    base_url: str | None = Field(default=None, max_length=1000)
    api_key: SecretStr | None = Field(default=None, max_length=1000)
    probe_protocol: Literal["openai", "anthropic", "gemini"] | None = None
    probe_model: str | None = Field(default=None, max_length=120)

    @field_validator("name", "tagline", "description", "price_note", "billing_note")
    @classmethod
    def strip_text(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return value.strip()

    @field_validator("name")
    @classmethod
    def require_non_empty_name(cls, value: str | None) -> str | None:
        if value is not None and not value:
            raise ValueError("中转站名称不能为空")
        return value

    @field_validator("base_url")
    @classmethod
    def validate_base_url(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        if not cleaned:
            return ""
        normalized = normalize_public_https_url(cleaned)
        parsed = urllib.parse.urlsplit(normalized)
        if parsed.query or parsed.fragment or parsed.port not in (None, 443):
            raise ValueError("Base URL 必须是无查询参数的公开 HTTPS 地址，仅支持 443 端口")
        return normalized.rstrip("/")

    @field_validator("probe_model")
    @classmethod
    def clean_probe_model(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        if cleaned and not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._:/@+\-]{0,119}", cleaned):
            raise ValueError("检测模型必须是接口使用的模型 ID")
        return cleaned

    @field_validator("api_key")
    @classmethod
    def clean_api_key(cls, value: SecretStr | None) -> SecretStr | None:
        if value is None:
            return None
        raw = value.get_secret_value().strip()
        if raw and (not raw.isascii() or any(ord(ch) < 33 or ord(ch) == 127 for ch in raw)):
            raise ValueError("密钥格式无效")
        return SecretStr(raw)

    @field_validator("supported_models")
    @classmethod
    def validate_models(cls, value: list[str] | None) -> list[str] | None:
        return _clean_string_list(value, max_items=40, max_length=60)

    @field_validator("tags")
    @classmethod
    def validate_tags(cls, value: list[str] | None) -> list[str] | None:
        return _clean_string_list(value, max_items=12, max_length=30)

    @field_validator("groups")
    @classmethod
    def unique_group_ids(cls, value: list[RelayGroup] | None) -> list[RelayGroup] | None:
        if value is None:
            return None
        if len({group.id for group in value}) != len(value):
            raise ValueError("分组标识不能重复")
        return value


class UserRelayStationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    url: str = ""
    tagline: str = ""
    description: str = ""
    supported_models: list[str] = Field(default_factory=list)
    groups: list[RelayGroup] = Field(default_factory=list)
    price_note: str = ""
    billing_note: str = ""
    tags: list[str] = Field(default_factory=list)
    base_url: str = ""
    has_api_key: bool = False
    probe_protocol: str = "openai"
    probe_model: str = ""
    monitor_enabled: bool = False
    review_status: str = "approved"
    is_enabled: bool = True
    is_sponsored: bool = False
    click_count: int = 0
    contact_email: str = ""
    health: RelayHealthOut = Field(default_factory=RelayHealthOut)
    created_at: datetime | None = None
    updated_at: datetime | None = None


class UserRelayStationListOut(BaseModel):
    items: list[UserRelayStationOut]
    count: int
