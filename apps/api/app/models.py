from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal
from typing import Any

from sqlalchemy import Boolean, CheckConstraint, DateTime, ForeignKey, Index, Integer, JSON, Numeric, String, Text, UniqueConstraint, event, false, inspect as sa_inspect, true, text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .database import Base
from .services.offer_text import extract_raw_description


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
    platform: Mapped[str] = mapped_column(String(50), default="ldxp", index=True)
    source_score: Mapped[int] = mapped_column(Integer, default=0)
    status: Mapped[str] = mapped_column(String(40), default="unknown", index=True)
    consecutive_failures: Mapped[int] = mapped_column(Integer, default=0)
    is_visible: Mapped[bool] = mapped_column(Boolean, default=True, index=True)
    first_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    last_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_success_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)

    raw_products: Mapped[list[RawProduct]] = relationship(back_populates="shop", cascade="all, delete-orphan")
    offers: Mapped[list[Offer]] = relationship(back_populates="shop")
    clicks: Mapped[list[OfferClick]] = relationship(back_populates="shop", cascade="all, delete-orphan")


class Product(Base):
    __tablename__ = "products"

    id: Mapped[int] = mapped_column(primary_key=True)
    slug: Mapped[str] = mapped_column(String(160), unique=True, index=True)
    platform: Mapped[str] = mapped_column(String(50), index=True)
    display_name: Mapped[str] = mapped_column(Text)
    subtitle: Mapped[str] = mapped_column(Text, default="")
    description: Mapped[str] = mapped_column(Text, default="")
    product_type: Mapped[str] = mapped_column(String(60), default="other", index=True)
    search_keywords: Mapped[list[str]] = mapped_column(JSON, default=list)
    is_visible: Mapped[bool] = mapped_column(Boolean, default=True, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)

    offers: Mapped[list[Offer]] = relationship(back_populates="product")


class CollectorJob(Base):
    __tablename__ = "collector_jobs"
    __table_args__ = (UniqueConstraint("active_lane", name="uq_collector_active_lane"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    kind: Mapped[str] = mapped_column(String(20))
    active_lane: Mapped[str | None] = mapped_column(String(20), nullable=True)
    status: Mapped[str] = mapped_column(String(20), default="queued", index=True)
    release: Mapped[str] = mapped_column(String(30))
    sources: Mapped[list] = mapped_column(JSON, default=list)
    worker_id: Mapped[str] = mapped_column(String(80), default="")
    lease_token: Mapped[str] = mapped_column(String(64), default="")
    lease_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    result_file: Mapped[str] = mapped_column(String(100), default="")
    result_summary: Mapped[dict] = mapped_column(JSON, default=dict)
    error: Mapped[str] = mapped_column(String(500), default="")
    published_snapshot_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    baseline_snapshot_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    followup_kind: Mapped[str] = mapped_column(String(20), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class CatalogSnapshot(Base):
    __tablename__ = "catalog_snapshots"

    id: Mapped[int] = mapped_column(primary_key=True)
    source: Mapped[str] = mapped_column(String(80), default="import")
    offer_count: Mapped[int] = mapped_column(Integer, default=0)
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class RawProduct(Base):
    __tablename__ = "raw_products"
    __table_args__ = (
        UniqueConstraint("shop_id", "source_product_key", name="uq_raw_shop_key"),
        Index("ix_raw_products_shop_lifetime", "shop_id", "id", postgresql_include=("first_seen_at", "last_seen_at")),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    shop_id: Mapped[int] = mapped_column(ForeignKey("shops.id", ondelete="CASCADE"), index=True)
    source_product_key: Mapped[str] = mapped_column(String(300))
    original_name: Mapped[str] = mapped_column(Text)
    original_category: Mapped[str] = mapped_column(Text, default="")
    source_url: Mapped[str] = mapped_column(Text, default="")
    raw_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    description_text: Mapped[str] = mapped_column(Text, default="", server_default="")
    first_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    shop: Mapped[Shop] = relationship(back_populates="raw_products")
    offer: Mapped[Offer | None] = relationship(back_populates="raw_product", uselist=False)


@event.listens_for(RawProduct, "before_insert")
def _sync_raw_product_description_on_insert(_mapper, _connection, target: RawProduct) -> None:
    if not target.description_text and target.raw_json:
        target.description_text = extract_raw_description(target.raw_json)


@event.listens_for(RawProduct, "before_update")
def _sync_raw_product_description_on_update(_mapper, _connection, target: RawProduct) -> None:
    state = sa_inspect(target)
    if state.attrs.raw_json.history.has_changes() and not state.attrs.description_text.history.has_changes():
        target.description_text = extract_raw_description(target.raw_json)


class Offer(Base):
    __tablename__ = "offers"
    __table_args__ = (
        Index("ix_offers_public", "active", "approved", "stock_status", "observed_at"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    raw_product_id: Mapped[int] = mapped_column(ForeignKey("raw_products.id", ondelete="CASCADE"), unique=True)
    product_id: Mapped[int | None] = mapped_column(ForeignKey("products.id", ondelete="SET NULL"), nullable=True, index=True)
    shop_id: Mapped[int] = mapped_column(ForeignKey("shops.id", ondelete="CASCADE"), index=True)
    price: Mapped[Decimal | None] = mapped_column(Numeric(12, 2), nullable=True)
    currency: Mapped[str] = mapped_column(String(10), default="CNY")
    stock_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    stock_status: Mapped[str] = mapped_column(String(30), default="unknown", index=True)
    auto_delivery: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    tags: Mapped[list[str]] = mapped_column(JSON, default=list)
    risk_flags: Mapped[list[str]] = mapped_column(JSON, default=list)
    classification_confidence: Mapped[int] = mapped_column(Integer, default=0)
    delivery_type: Mapped[str] = mapped_column(String(40), default="unknown", index=True)
    is_comparable: Mapped[bool] = mapped_column(Boolean, default=False, index=True)
    service_period: Mapped[str] = mapped_column(String(40), default="unknown", index=True)
    warranty: Mapped[str] = mapped_column(String(40), default="unknown", index=True)
    use_scenarios: Mapped[list[str]] = mapped_column(JSON, default=list)
    item_fingerprint: Mapped[str] = mapped_column(String(64), default="", index=True)
    snapshot_id: Mapped[int | None] = mapped_column(ForeignKey("catalog_snapshots.id", ondelete="SET NULL"), nullable=True, index=True)
    source_url: Mapped[str] = mapped_column(Text, default="")
    observed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)
    active: Mapped[bool] = mapped_column(Boolean, default=True, index=True)
    approved: Mapped[bool] = mapped_column(Boolean, default=True, index=True)
    hidden_reason: Mapped[str] = mapped_column(Text, default="")
    click_count: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)

    raw_product: Mapped[RawProduct] = relationship(back_populates="offer")
    product: Mapped[Product | None] = relationship(back_populates="offers")
    shop: Mapped[Shop] = relationship(back_populates="offers")
    history: Mapped[list[OfferHistory]] = relationship(back_populates="offer", cascade="all, delete-orphan")
    clicks: Mapped[list[OfferClick]] = relationship(back_populates="offer", cascade="all, delete-orphan")


class OfferHistory(Base):
    __tablename__ = "offer_history"
    __table_args__ = (
        Index(
            "ix_offer_history_offer_currency_time_id",
            "offer_id",
            "currency",
            "observed_at",
            "id",
            postgresql_include=("price", "stock_status"),
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    offer_id: Mapped[int] = mapped_column(ForeignKey("offers.id", ondelete="CASCADE"), index=True)
    price: Mapped[Decimal | None] = mapped_column(Numeric(12, 2), nullable=True)
    currency: Mapped[str] = mapped_column(String(10), default="CNY")
    stock_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    stock_status: Mapped[str] = mapped_column(String(30), default="unknown")
    observed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)

    offer: Mapped[Offer] = relationship(back_populates="history")


class ScanRun(Base):
    __tablename__ = "scan_runs"

    id: Mapped[int] = mapped_column(primary_key=True)
    source: Mapped[str] = mapped_column(String(80), default="ldxp")
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    attempted: Mapped[int] = mapped_column(Integer, default=0)
    successful: Mapped[int] = mapped_column(Integer, default=0)
    failed: Mapped[int] = mapped_column(Integer, default=0)
    matches: Mapped[int] = mapped_column(Integer, default=0)
    note: Mapped[str] = mapped_column(Text, default="")


class Report(Base):
    __tablename__ = "reports"

    id: Mapped[int] = mapped_column(primary_key=True)
    offer_id: Mapped[int | None] = mapped_column(ForeignKey("offers.id", ondelete="SET NULL"), nullable=True)
    product_slug: Mapped[str | None] = mapped_column(String(160), nullable=True, index=True)
    kind: Mapped[str] = mapped_column(String(40), default="correction", index=True)
    message: Mapped[str] = mapped_column(Text)
    contact: Mapped[str] = mapped_column(String(200), default="")
    status: Mapped[str] = mapped_column(String(30), default="open", index=True)
    public_summary: Mapped[str] = mapped_column(Text, default="")
    merchant_response: Mapped[str] = mapped_column(Text, default="")
    reporter_hash: Mapped[str] = mapped_column(String(64), default="", server_default="")
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class SourceIntake(Base):
    __tablename__ = "source_intakes"
    __table_args__ = (
        UniqueConstraint("source_type", "source_key", name="uq_source_intakes_source"),
        CheckConstraint(
            "source_type IN ('unknown', 'ldxp', 'merchant_json', 'dujiao_next', "
            "'woocommerce', '16688', 'kmdian', 'schema_org', 'acg_faka', 'other')",
            name="ck_source_intakes_type",
        ),
        CheckConstraint(
            "status IN ('submitted', 'detecting', 'validation_failed', 'pending_review', 'approved', 'syncing', "
            "'published', 'rejected', 'needs_re_review', 'disabled', 'queued', 'validating', 'validated', "
            "'onboarded', 'no_products')",
            name="ck_source_intakes_status",
        ),
        Index("ix_source_intakes_status_lease", "status", "lease_expires_at"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    report_id: Mapped[int | None] = mapped_column(
        ForeignKey("reports.id", ondelete="SET NULL"), nullable=True, unique=True
    )
    source_type: Mapped[str] = mapped_column(String(30), default="unknown", server_default="unknown", index=True)
    declared_platform: Mapped[str] = mapped_column(String(30), default="auto", server_default="auto", index=True)
    detected_platform: Mapped[str] = mapped_column(String(30), default="unknown", server_default="unknown", index=True)
    source_key: Mapped[str] = mapped_column(String(300))
    source_url: Mapped[str] = mapped_column(Text)
    shop_name: Mapped[str] = mapped_column(Text, default="")
    shop_description: Mapped[str] = mapped_column(Text, default="", server_default="")
    submitted_by: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True
    )
    contact_email: Mapped[str] = mapped_column(String(200))
    note: Mapped[str] = mapped_column(Text, default="")
    origin: Mapped[str] = mapped_column(String(30), default="manual", index=True)
    status: Mapped[str] = mapped_column(String(30), default="pending_review", index=True)
    decision_note: Mapped[str] = mapped_column(Text, default="")
    failure_reason: Mapped[str] = mapped_column(Text, default="")
    attempt_count: Mapped[int] = mapped_column(Integer, default=0)
    product_count: Mapped[int] = mapped_column(Integer, default=0)
    lease_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class SourceDiscoveryRun(Base):
    __tablename__ = "source_discovery_runs"
    __table_args__ = (
        CheckConstraint(
            "status IN ('running', 'succeeded', 'partial', 'failed')",
            name="ck_source_discovery_runs_status",
        ),
        Index("ix_source_discovery_runs_status_started", "status", "started_at"),
        Index("ix_source_discovery_runs_finished", "finished_at"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    trigger: Mapped[str] = mapped_column(String(30), default="scheduled", index=True)
    adapters: Mapped[list[str]] = mapped_column(JSON, default=list)
    status: Mapped[str] = mapped_column(String(30), default="running", index=True)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    discovered_raw_count: Mapped[int] = mapped_column(Integer, default=0)
    normalized_count: Mapped[int] = mapped_column(Integer, default=0)
    duplicate_count: Mapped[int] = mapped_column(Integer, default=0)
    new_candidate_count: Mapped[int] = mapped_column(Integer, default=0)
    reverified_count: Mapped[int] = mapped_column(Integer, default=0)
    detected_count: Mapped[int] = mapped_column(Integer, default=0)
    ai_matched_count: Mapped[int] = mapped_column(Integer, default=0)
    auto_approved_count: Mapped[int] = mapped_column(Integer, default=0)
    pending_review_count: Mapped[int] = mapped_column(Integer, default=0)
    validation_failed_count: Mapped[int] = mapped_column(Integer, default=0)
    promoted_intake_count: Mapped[int] = mapped_column(Integer, default=0)
    adapter_stats: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    platform_stats: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    failure_stats: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    note: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class SourceCandidate(Base):
    __tablename__ = "source_candidates"
    __table_args__ = (
        UniqueConstraint("candidate_key", name="uq_source_candidates_key"),
        CheckConstraint(
            "status IN ('discovered', 'queued', 'detecting', 'detected', 'no_match', "
            "'validation_failed', 'pending_review', 'auto_approved', 'promoted', "
            "'rejected', 'needs_re_review', 'disabled')",
            name="ck_source_candidates_status",
        ),
        CheckConstraint(
            "detected_platform IN ('unknown', 'ldxp', 'dujiao_next', 'merchant_json', "
            "'woocommerce', '16688', 'schema_org', 'acg_faka', 'other')",
            name="ck_source_candidates_platform",
        ),
        Index("ix_source_candidates_status_next_verify", "status", "next_verify_at"),
        Index("ix_source_candidates_platform_status", "detected_platform", "status"),
        Index("ix_source_candidates_promoted_intake", "promoted_intake_id"),
        Index("ix_source_candidates_last_seen", "last_seen_at"),
        Index("ix_source_candidates_lease", "lease_expires_at"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    candidate_key: Mapped[str] = mapped_column(String(300))
    canonical_origin: Mapped[str] = mapped_column(Text, default="")
    discovered_url: Mapped[str] = mapped_column(Text)
    canonical_url: Mapped[str] = mapped_column(Text)
    platform_hint: Mapped[str] = mapped_column(String(30), default="unknown", index=True)
    detected_platform: Mapped[str] = mapped_column(String(30), default="unknown", index=True)
    detected_source_key: Mapped[str] = mapped_column(String(300), default="")
    detected_source_url: Mapped[str] = mapped_column(Text, default="")
    discovery_sources: Mapped[list[str]] = mapped_column(JSON, default=list)
    matched_queries: Mapped[list[str]] = mapped_column(JSON, default=list)
    fingerprints: Mapped[list[str]] = mapped_column(JSON, default=list)
    sample_products: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list)
    total_product_count: Mapped[int] = mapped_column(Integer, default=0)
    ai_product_count: Mapped[int] = mapped_column(Integer, default=0)
    confidence_score: Mapped[int] = mapped_column(Integer, default=0)
    status: Mapped[str] = mapped_column(String(30), default="discovered", index=True)
    failure_reason: Mapped[str] = mapped_column(Text, default="")
    decision_note: Mapped[str] = mapped_column(Text, default="")
    attempt_count: Mapped[int] = mapped_column(Integer, default=0)
    first_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    last_verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    next_verify_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True, default=utcnow, index=True
    )
    lease_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    promoted_intake_id: Mapped[int | None] = mapped_column(
        ForeignKey("source_intakes.id", ondelete="SET NULL"), nullable=True, index=True
    )
    discovery_run_id: Mapped[int | None] = mapped_column(
        ForeignKey("source_discovery_runs.id", ondelete="SET NULL"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class NotificationOutbox(Base):
    __tablename__ = "notification_outbox"
    __table_args__ = (
        CheckConstraint("status IN ('pending', 'sending', 'sent', 'failed')", name="ck_notification_outbox_status"),
        Index("ix_notification_outbox_due", "status", "next_attempt_at"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    event_type: Mapped[str] = mapped_column(String(100), index=True)
    recipient: Mapped[str] = mapped_column(String(200))
    subject: Mapped[str] = mapped_column(String(300))
    text_body: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(20), default="pending", index=True)
    attempt_count: Mapped[int] = mapped_column(Integer, default=0)
    next_attempt_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)
    last_error: Mapped[str] = mapped_column(Text, default="")
    dedupe_key: Mapped[str] = mapped_column(String(300), unique=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class ReportRateLimit(Base):
    __tablename__ = "report_rate_limits"

    client_key: Mapped[str] = mapped_column(String(64), primary_key=True)
    window_started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    request_count: Mapped[int] = mapped_column(Integer, default=0)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class SystemSetting(Base):
    __tablename__ = "system_settings"

    key: Mapped[str] = mapped_column(String(100), primary_key=True)
    value: Mapped[str] = mapped_column(Text, default="")
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class CommunitySkill(Base):
    __tablename__ = "community_skills"

    id: Mapped[int] = mapped_column(primary_key=True)
    slug: Mapped[str] = mapped_column(String(160), unique=True, index=True)
    kind: Mapped[str] = mapped_column(String(40), default="skill", index=True)
    title: Mapped[str] = mapped_column(Text)
    subtitle: Mapped[str] = mapped_column(Text, default="")
    summary: Mapped[str] = mapped_column(Text, default="")
    content_markdown: Mapped[str] = mapped_column(Text, default="")
    prompt_template: Mapped[str] = mapped_column(Text, default="")
    author_name: Mapped[str] = mapped_column(String(100), default="")
    author_url: Mapped[str] = mapped_column(Text, default="")
    repo_url: Mapped[str] = mapped_column(Text, default="")
    stars_count: Mapped[int] = mapped_column(Integer, default=0)
    install_command: Mapped[str] = mapped_column(Text, default="")
    demo_url: Mapped[str] = mapped_column(Text, default="")
    demo_type: Mapped[str] = mapped_column(String(40), default="none")
    tags: Mapped[list[str]] = mapped_column(JSON, default=list)
    target_models: Mapped[list[str]] = mapped_column(JSON, default=list)
    related_product_slug: Mapped[str | None] = mapped_column(String(160), nullable=True, index=True)
    is_pinned: Mapped[bool] = mapped_column(Boolean, default=False, index=True)
    is_visible: Mapped[bool] = mapped_column(Boolean, default=True, index=True)
    sort_order: Mapped[int] = mapped_column(Integer, default=0, index=True)
    view_count: Mapped[int] = mapped_column(Integer, default=0)
    copy_count: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(primary_key=True)
    email: Mapped[str | None] = mapped_column(String(200), unique=True, nullable=True, index=True)
    nickname: Mapped[str] = mapped_column(String(100), default="")
    avatar_url: Mapped[str] = mapped_column(Text, default="")
    qq_openid: Mapped[str | None] = mapped_column(String(128), unique=True, nullable=True, index=True)
    # PBKDF2-SHA256 password hash ("pbkdf2_sha256$<iterations>$<salt>$<hash>").
    # Empty string means the user has not set a password yet (email-code / QQ
    # login only). Never expose this value outside the auth service.
    password_hash: Mapped[str] = mapped_column(Text, default="")
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    last_login_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_login_ip: Mapped[str] = mapped_column(String(64), default="")
    last_active_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    total_duration_seconds: Mapped[int] = mapped_column(Integer, default=0)
    button_click_count: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)

    sessions: Mapped[list[UserSession]] = relationship(back_populates="user", cascade="all, delete-orphan")
    bot_bindings: Mapped[list[UserBotBinding]] = relationship(back_populates="user", cascade="all, delete-orphan")
    product_subscriptions: Mapped[list[UserProductSubscription]] = relationship(back_populates="user", cascade="all, delete-orphan")
    coupons: Mapped[list[ShopCoupon]] = relationship(back_populates="assigned_user")
    action_logs: Mapped[list[UserActionLog]] = relationship(back_populates="user", cascade="all, delete-orphan")
    totp_entries: Mapped[list[UserTotpEntry]] = relationship(back_populates="user", cascade="all, delete-orphan")


class UserTotpEntry(Base):
    """Encrypted TOTP (Google Authenticator) entries synced for a signed-in user."""

    __tablename__ = "user_totp_entries"
    __table_args__ = (
        UniqueConstraint("user_id", "secret_fingerprint", name="uq_user_totp_user_secret"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(120), default="")
    issuer: Mapped[str] = mapped_column(String(120), default="")
    encrypted_secret: Mapped[str] = mapped_column(Text)
    secret_fingerprint: Mapped[str] = mapped_column(String(64), index=True)
    digits: Mapped[int] = mapped_column(Integer, default=6)
    period: Mapped[int] = mapped_column(Integer, default=30)
    note: Mapped[str] = mapped_column(String(240), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)

    user: Mapped[User] = relationship(back_populates="totp_entries")


class UserSession(Base):
    __tablename__ = "user_sessions"

    token: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    ip_address: Mapped[str] = mapped_column(String(64), default="")
    user_agent: Mapped[str] = mapped_column(Text, default="")
    last_active_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    user: Mapped[User] = relationship(back_populates="sessions")


class AuthCode(Base):
    __tablename__ = "auth_codes"

    id: Mapped[int] = mapped_column(primary_key=True)
    email: Mapped[str] = mapped_column(String(200), index=True)
    code: Mapped[str] = mapped_column(String(20))
    purpose: Mapped[str] = mapped_column(String(30), default="login")
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    used: Mapped[bool] = mapped_column(Boolean, default=False)
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class UserBotBinding(Base):
    __tablename__ = "user_bot_bindings"
    __table_args__ = (
        UniqueConstraint("user_id", "channel", name="uq_user_bot_binding"),
        UniqueConstraint("channel", "target_id", name="uq_user_bot_binding_target"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    channel: Mapped[str] = mapped_column(String(20), default="qq", index=True)
    target_id: Mapped[str] = mapped_column(String(128), index=True)
    bot_token: Mapped[str] = mapped_column(Text, default="")
    extra_meta: Mapped[dict] = mapped_column(JSON, default=dict)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    notify_price_drop: Mapped[bool] = mapped_column(Boolean, default=True)
    notify_price_hike: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)

    user: Mapped[User] = relationship(back_populates="bot_bindings")


class QQGroupSubscription(Base):
    __tablename__ = "qq_group_subscriptions"
    __table_args__ = (UniqueConstraint("app_id", "group_openid", name="uq_qq_group_bot"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    app_id: Mapped[str] = mapped_column(String(40), index=True)
    group_openid: Mapped[str] = mapped_column(String(128))
    subscribed: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    is_member: Mapped[bool] = mapped_column(Boolean, default=True, server_default=true())
    allow_proactive: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    last_event_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_event_kind: Mapped[str] = mapped_column(String(32), default="", server_default="")
    permission_event_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    permission_event_kind: Mapped[str] = mapped_column(String(32), default="", server_default="")
    permission_version: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    state_version: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    last_snapshot_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    last_attempt_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_error_code: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, server_default=text("CURRENT_TIMESTAMP"))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow, server_default=text("CURRENT_TIMESTAMP"))


class QQBindingSession(Base):
    __tablename__ = "qq_binding_sessions"
    __table_args__ = (
        UniqueConstraint("bind_code", name="uq_qq_binding_sessions_bind_code"),
        Index("ix_qq_binding_sessions_user_status", "user_id", "status"),
    )

    session_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    bind_code: Mapped[str] = mapped_column(String(16), nullable=False)
    qrcode_url: Mapped[str] = mapped_column(Text, default="")
    qq_task_id: Mapped[str] = mapped_column(String(255), default="")
    qq_key: Mapped[str] = mapped_column(Text, default="")
    bridge_session_id: Mapped[str] = mapped_column(String(255), default="")
    status: Mapped[str] = mapped_column(String(20), default="WAITING", index=True)
    target_id: Mapped[str] = mapped_column(String(128), default="")
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class UserProductSubscription(Base):
    __tablename__ = "user_product_subscriptions"
    __table_args__ = (
        UniqueConstraint("user_id", "product_slug", name="uq_user_product_subscription"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    product_slug: Mapped[str] = mapped_column(String(120), ForeignKey("products.slug", ondelete="CASCADE"), index=True)
    target_price: Mapped[Decimal | None] = mapped_column(Numeric(10, 2), nullable=True)
    notify_email: Mapped[bool] = mapped_column(Boolean, default=True)
    notify_bot: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)

    user: Mapped[User] = relationship(back_populates="product_subscriptions")
    product: Mapped[Product] = relationship()


class ShopCoupon(Base):
    __tablename__ = "shop_coupons"
    __table_args__ = (
        Index("ix_shop_coupons_unassigned", "is_assigned", "expires_at"),
        Index("ix_shop_coupons_reward_drop", "reward_type", "allow_lucky_drop", "is_assigned", "expires_at"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    coupon_batch_id: Mapped[int] = mapped_column(Integer, default=0, index=True)
    campaign_id: Mapped[int | None] = mapped_column(ForeignKey("coupon_campaigns.id", ondelete="SET NULL"), nullable=True, index=True)
    shop_id: Mapped[int | None] = mapped_column(ForeignKey("shops.id", ondelete="SET NULL"), nullable=True, index=True)
    reward_type: Mapped[str] = mapped_column(String(20), default="coupon", server_default="coupon", index=True)
    name: Mapped[str] = mapped_column(String(120))
    code: Mapped[str] = mapped_column(Text, unique=True, index=True)
    usage_note: Mapped[str] = mapped_column(Text, default="", server_default="")
    allow_lucky_drop: Mapped[bool] = mapped_column(Boolean, default=True, server_default=true(), index=True)
    discount_amount: Mapped[Decimal] = mapped_column(Numeric(10, 2), default=Decimal("0.00"))
    min_spend: Mapped[Decimal] = mapped_column(Numeric(10, 2), default=Decimal("0.00"))
    shop_name: Mapped[str] = mapped_column(String(100), default="")
    shop_url: Mapped[str] = mapped_column(Text, default="")
    is_assigned: Mapped[bool] = mapped_column(Boolean, default=False, index=True)
    assigned_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True)
    assigned_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    is_used: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    assigned_user: Mapped[User | None] = relationship(back_populates="coupons")
    campaign: Mapped[CouponCampaign | None] = relationship()
    shop: Mapped[Shop | None] = relationship()


class CouponCampaign(Base):
    __tablename__ = "coupon_campaigns"

    id: Mapped[int] = mapped_column(primary_key=True)
    campaign_code: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    title: Mapped[str] = mapped_column(String(120))
    reward_type: Mapped[str] = mapped_column(String(20), default="coupon", server_default="coupon")
    coupon_batch_id: Mapped[int] = mapped_column(Integer, default=0)
    shop_id: Mapped[int | None] = mapped_column(ForeignKey("shops.id", ondelete="SET NULL"), nullable=True, index=True)
    shop_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    shop_name: Mapped[str | None] = mapped_column(String(100), nullable=True)
    max_per_user: Mapped[int] = mapped_column(Integer, default=1)
    total_quota: Mapped[int] = mapped_column(Integer, default=100)
    claimed_count: Mapped[int] = mapped_column(Integer, default=0)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    shop: Mapped[Shop | None] = relationship()


class OfferClick(Base):
    __tablename__ = "offer_clicks"
    __table_args__ = (
        Index("ix_offer_clicks_shop_created", "shop_id", "created_at"),
        Index("ix_offer_clicks_offer_created", "offer_id", "created_at"),
        Index("ix_offer_clicks_ip_dedup", "offer_id", "ip_hash", "created_at"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    offer_id: Mapped[int | None] = mapped_column(ForeignKey("offers.id", ondelete="CASCADE"), nullable=True, index=True)
    shop_id: Mapped[int] = mapped_column(ForeignKey("shops.id", ondelete="CASCADE"), index=True)
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True)
    product_slug: Mapped[str | None] = mapped_column(String(160), nullable=True, index=True)
    ip_hash: Mapped[str] = mapped_column(String(64), default="", index=True)
    user_agent: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)

    offer: Mapped[Offer | None] = relationship(back_populates="clicks")
    shop: Mapped[Shop] = relationship(back_populates="clicks")
    user: Mapped[User | None] = relationship()


class UserActionLog(Base):
    __tablename__ = "user_action_logs"
    __table_args__ = (
        Index("ix_user_action_logs_user_created", "user_id", "created_at"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=True, index=True)
    action_type: Mapped[str] = mapped_column(String(50), default="button_click", index=True)
    action_name: Mapped[str] = mapped_column(String(100), default="")
    target_id: Mapped[str] = mapped_column(String(100), default="")
    page: Mapped[str] = mapped_column(String(200), default="")
    ip_address: Mapped[str] = mapped_column(String(64), default="")
    user_agent: Mapped[str] = mapped_column(Text, default="")
    extra_data: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)

    user: Mapped[User | None] = relationship(back_populates="action_logs")


class AdminBroadcast(Base):
    __tablename__ = "admin_broadcasts"

    id: Mapped[int] = mapped_column(primary_key=True)
    operation_key: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    title: Mapped[str] = mapped_column(String(200))
    content: Mapped[str] = mapped_column(Text)
    channels: Mapped[list[str]] = mapped_column(JSON, default=list)
    target_user_count: Mapped[int] = mapped_column(Integer, default=0)
    email_sent_count: Mapped[int] = mapped_column(Integer, default=0)
    bot_sent_count: Mapped[int] = mapped_column(Integer, default=0)
    status: Mapped[str] = mapped_column(String(30), default="sent")
    created_by: Mapped[str] = mapped_column(String(100), default="admin")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)


class AdSlot(Base):
    """Admin-configured sponsored placement rendered on public pages."""

    __tablename__ = "ad_slots"
    __table_args__ = (
        Index("ix_ad_slots_placement_enabled", "placement", "is_enabled"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    placement: Mapped[str] = mapped_column(String(40), default="catalog_top", index=True)
    title: Mapped[str] = mapped_column(String(120))
    description: Mapped[str] = mapped_column(Text, default="")
    sponsor_name: Mapped[str] = mapped_column(String(100), default="")
    badge: Mapped[str] = mapped_column(String(20), default="广告")
    cta_text: Mapped[str] = mapped_column(String(40), default="了解详情")
    link_url: Mapped[str] = mapped_column(Text, default="")
    image_url: Mapped[str] = mapped_column(Text, default="")
    sort_order: Mapped[int] = mapped_column(Integer, default=100)
    is_enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    starts_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    ends_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # Editorial home banners share scheduling/counts, but have separate readers.
    content_type: Mapped[str] = mapped_column(String(24), default="sponsor")
    theme: Mapped[str] = mapped_column(String(24), default="jade")
    mobile_image_url: Mapped[str] = mapped_column(Text, default="")
    logo_url: Mapped[str] = mapped_column(Text, default="")
    image_alt: Mapped[str] = mapped_column(String(160), default="")
    video_url: Mapped[str] = mapped_column(Text, default="")
    video_autoplay: Mapped[bool] = mapped_column(Boolean, default=True)
    image_only: Mapped[bool] = mapped_column(Boolean, default=False)
    navigation_mode: Mapped[str] = mapped_column(String(24), default="radial")
    # Keep the reference when an article is deleted so its banner stays hidden.
    content_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    click_count: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class RelayStation(Base):
    """Admin-configured API relay / proxy provider listed on the 中转站 hub."""

    __tablename__ = "relay_stations"

    id: Mapped[int] = mapped_column(primary_key=True)
    base_url: Mapped[str] = mapped_column(Text, default="")
    encrypted_api_key: Mapped[str] = mapped_column(Text, default="")
    probe_protocol: Mapped[str] = mapped_column(String(20), default="openai")
    probe_model: Mapped[str] = mapped_column(String(120), default="")
    monitor_enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    monitor_revision: Mapped[int] = mapped_column(Integer, default=1)
    next_probe_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    next_pelican_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    review_status: Mapped[str] = mapped_column(String(20), default="approved", index=True)
    submitted_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    contact_email: Mapped[str] = mapped_column(String(200), default="")
    submission_note: Mapped[str] = mapped_column(Text, default="")
    submission_key: Mapped[str | None] = mapped_column(String(1000), unique=True, nullable=True)
    name: Mapped[str] = mapped_column(String(100))
    url: Mapped[str] = mapped_column(Text, default="")
    tagline: Mapped[str] = mapped_column(String(160), default="")
    description: Mapped[str] = mapped_column(Text, default="")
    supported_models: Mapped[list[str]] = mapped_column(JSON, default=list)
    model_catalog: Mapped[dict] = mapped_column(JSON, default=dict)
    groups: Mapped[list[dict]] = mapped_column(JSON, default=list)
    icon_cache: Mapped[dict] = mapped_column(JSON, default=dict)
    price_note: Mapped[str] = mapped_column(String(200), default="")
    billing_note: Mapped[str] = mapped_column(String(120), default="")
    tags: Mapped[list[str]] = mapped_column(JSON, default=list)
    is_sponsored: Mapped[bool] = mapped_column(Boolean, default=False)
    is_enabled: Mapped[bool] = mapped_column(Boolean, default=True, index=True)
    sort_order: Mapped[int] = mapped_column(Integer, default=100)
    click_count: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)

    @property
    def has_api_key(self) -> bool:
        return bool(self.encrypted_api_key)


class RelayProbeResult(Base):
    __tablename__ = "relay_probe_results"
    __table_args__ = (Index("ix_relay_probe_station_time", "station_id", "checked_at"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    station_id: Mapped[int] = mapped_column(ForeignKey("relay_stations.id", ondelete="CASCADE"), index=True)
    revision: Mapped[int] = mapped_column(Integer)
    checked_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    status: Mapped[str] = mapped_column(String(30))
    latency_ms: Mapped[int] = mapped_column(Integer)
    http_status: Mapped[int | None] = mapped_column(Integer, nullable=True)
    connect_latency_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    first_token_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    input_tokens: Mapped[int | None] = mapped_column(Integer, nullable=True)
    cached_input_tokens: Mapped[int | None] = mapped_column(Integer, nullable=True)
    benchmark_version: Mapped[str | None] = mapped_column(String(30), nullable=True)
    candy_verdict: Mapped[str | None] = mapped_column(String(20), nullable=True)
    candy_answer: Mapped[str | None] = mapped_column(String(6), nullable=True)
    cache_probe_status: Mapped[str | None] = mapped_column(String(30), nullable=True)


class RelayPelicanResult(Base):
    """Periodic 2D SVG/HTML drawing benchmark snapshot for a relay station."""

    __tablename__ = "relay_pelican_results"
    __table_args__ = (Index("ix_relay_pelican_station_time", "station_id", "checked_at"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    station_id: Mapped[int] = mapped_column(ForeignKey("relay_stations.id", ondelete="CASCADE"), index=True)
    revision: Mapped[int] = mapped_column(Integer)
    checked_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    status: Mapped[str] = mapped_column(String(30))
    http_status: Mapped[int | None] = mapped_column(Integer, nullable=True)
    latency_ms: Mapped[int] = mapped_column(Integer)
    first_token_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    probe_model: Mapped[str] = mapped_column(String(120), default="")
    prompt: Mapped[str] = mapped_column(Text, default="")
    response_html: Mapped[str] = mapped_column(Text, default="")
    error_code: Mapped[str | None] = mapped_column(String(40), nullable=True)


class ClassificationDecision(Base):
    """Content-fingerprint cached classification decision (LLM arbiter or reusable manual pattern)."""

    __tablename__ = "classification_decisions"
    __table_args__ = (
        Index("ix_classification_decisions_status_next", "status", "next_attempt_at"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    content_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    source_kind: Mapped[str] = mapped_column(String(24), default="llm", index=True)
    status: Mapped[str] = mapped_column(String(24), default="pending", index=True)
    product_slug: Mapped[str | None] = mapped_column(String(160), nullable=True, index=True)
    delivery_type: Mapped[str | None] = mapped_column(String(40), nullable=True)
    confidence: Mapped[int] = mapped_column(Integer, default=0)
    reason: Mapped[str] = mapped_column(Text, default="")
    sample_title: Mapped[str] = mapped_column(Text, default="")
    sample_category: Mapped[str] = mapped_column(Text, default="")
    sample_description: Mapped[str] = mapped_column(Text, default="")
    sample_price: Mapped[Decimal | None] = mapped_column(Numeric(12, 2), nullable=True)
    source_platform: Mapped[str] = mapped_column(String(40), default="")
    rule_slug: Mapped[str | None] = mapped_column(String(160), nullable=True)
    review_reasons: Mapped[list[str]] = mapped_column(JSON, default=list)
    model_version: Mapped[str] = mapped_column(String(150), default="")
    prompt_version: Mapped[str] = mapped_column(String(32), default="")
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    next_attempt_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True, index=True)
    last_error: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class OfferProbeRequest(Base):
    """On-demand click-time and periodic hot low-stock live verification queue."""

    __tablename__ = "offer_probe_requests"
    __table_args__ = (
        Index("ix_offer_probes_claim", "platform", "status", "priority", "created_at"),
        Index("ix_offer_probes_offer_status", "offer_id", "status"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    offer_id: Mapped[int] = mapped_column(ForeignKey("offers.id", ondelete="CASCADE"), index=True)
    platform: Mapped[str] = mapped_column(String(40), index=True)
    target_key: Mapped[str] = mapped_column(String(300), default="")
    priority: Mapped[int] = mapped_column(Integer, default=2, index=True)
    status: Mapped[str] = mapped_column(String(24), default="pending", index=True)
    lease_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    result_stock_status: Mapped[str | None] = mapped_column(String(30), nullable=True)
    result_stock_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    result_price: Mapped[Decimal | None] = mapped_column(Numeric(12, 2), nullable=True)
    error: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
