from __future__ import annotations

import hashlib
import re
import urllib.parse
from datetime import datetime, timezone

from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..models import (
    Offer,
    OfferClick,
    Product,
    RelayStation,
    Shop,
    SourceIntake,
    User,
    UserTotpEntry,
)
from ..schemas import (
    UserRelayStationOut,
    UserRelayStationUpdate,
    UserShopOut,
    UserShopUpdate,
    UserTotpCreate,
    UserTotpRead,
    UserTotpUpdate,
)
from .catalog import get_current_snapshot
from .credential_crypto import decrypt_secret, encrypt_secret
from .relay_monitor import configure_relay, relay_health
from .source_platform import (
    public_https_url_or_empty,
    public_source_platform,
    source_platform_label,
    workflow_status,
)

MAX_USER_TOTP_ENTRIES = 200
_NON_EDITABLE_INTAKE_STATUSES = frozenset({"rejected", "disabled", "needs_re_review"})
_SHOP_WRITE_AUTHORIZED_STATUSES = frozenset({"approved", "syncing", "published", "onboarded"})
_SINGLE_PRODUCT_PATH_RE = re.compile(r"^/(?:goods|item)/[^/]+/?$", re.IGNORECASE)
_SINGLE_ORIGIN_PLATFORMS = frozenset(
    {"dujiao_next", "woocommerce", "merchant_json", "schema_org", "acg_faka", "other"}
)


class SelfServiceError(Exception):
    """Domain error mapped to a specific HTTP status by the router."""

    def __init__(self, detail: str, status_code: int = 400) -> None:
        super().__init__(detail)
        self.detail = detail
        self.status_code = status_code


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _totp_fingerprint(user_id: int, normalized_secret: str) -> str:
    return hashlib.sha256(f"totp:v1:{user_id}:{normalized_secret}".encode("ascii")).hexdigest()


def _totp_to_read(entry: UserTotpEntry) -> UserTotpRead:
    try:
        plain_secret = decrypt_secret(entry.encrypted_secret)
    except RuntimeError as exc:
        raise SelfServiceError("2FA 密钥解密服务暂不可用，请稍后重试", status_code=503) from exc
    return UserTotpRead(
        id=entry.id,
        name=entry.name or "",
        issuer=entry.issuer or "",
        secret=plain_secret,
        digits=entry.digits or 6,
        period=entry.period or 30,
        note=entry.note or "",
        created_at=entry.created_at,
        updated_at=entry.updated_at,
    )


def list_user_totp_entries(db: Session, user: User) -> list[UserTotpRead]:
    rows = list(
        db.scalars(
            select(UserTotpEntry)
            .where(UserTotpEntry.user_id == user.id)
            .order_by(UserTotpEntry.created_at.desc(), UserTotpEntry.id.desc())
        )
    )
    return [_totp_to_read(row) for row in rows]


def _lock_user_quota(db: Session, user_id: int) -> None:
    """Serialize per-user quota checks across concurrent requests on PostgreSQL."""
    if db.get_bind().dialect.name == "postgresql":
        db.execute(select(User.id).where(User.id == user_id).with_for_update()).scalar_one_or_none()


def create_or_upsert_user_totp(
    db: Session,
    user: User,
    payload: UserTotpCreate,
) -> tuple[UserTotpRead, bool]:
    _lock_user_quota(db, user.id)
    normalized_secret = payload.secret.get_secret_value()
    fingerprint = _totp_fingerprint(user.id, normalized_secret)
    existing = db.scalar(
        select(UserTotpEntry).where(
            UserTotpEntry.user_id == user.id,
            UserTotpEntry.secret_fingerprint == fingerprint,
        )
    )
    now = _utcnow()
    if existing is not None:
        if payload.name:
            existing.name = payload.name
        if payload.issuer:
            existing.issuer = payload.issuer
        if payload.note:
            existing.note = payload.note
        existing.digits = payload.digits
        existing.period = payload.period
        existing.updated_at = now
        db.flush()
        return _totp_to_read(existing), False

    current_count = db.scalar(
        select(func.count(UserTotpEntry.id)).where(UserTotpEntry.user_id == user.id)
    ) or 0
    if current_count >= MAX_USER_TOTP_ENTRIES:
        raise SelfServiceError(f"最多可保存 {MAX_USER_TOTP_ENTRIES} 条 2FA 密钥", status_code=400)

    try:
        encrypted = encrypt_secret(normalized_secret)
    except RuntimeError as exc:
        raise SelfServiceError("凭据加密服务未配置，暂时无法保存云端 2FA 密钥", status_code=503) from exc

    entry = UserTotpEntry(
        user_id=user.id,
        name=payload.name,
        issuer=payload.issuer,
        encrypted_secret=encrypted,
        secret_fingerprint=fingerprint,
        digits=payload.digits,
        period=payload.period,
        note=payload.note,
        created_at=now,
        updated_at=now,
    )
    try:
        with db.begin_nested():
            db.add(entry)
            db.flush()
    except IntegrityError:
        existing = db.scalar(
            select(UserTotpEntry).where(
                UserTotpEntry.user_id == user.id,
                UserTotpEntry.secret_fingerprint == fingerprint,
            )
        )
        if existing is None:
            raise
        if payload.name:
            existing.name = payload.name
        if payload.issuer:
            existing.issuer = payload.issuer
        if payload.note:
            existing.note = payload.note
        existing.digits = payload.digits
        existing.period = payload.period
        existing.updated_at = now
        db.flush()
        return _totp_to_read(existing), False
    return _totp_to_read(entry), True


def sync_user_totp_entries(
    db: Session,
    user: User,
    entries: list[UserTotpCreate],
) -> list[UserTotpRead]:
    _lock_user_quota(db, user.id)
    existing_rows = list(
        db.scalars(select(UserTotpEntry).where(UserTotpEntry.user_id == user.id))
    )
    by_fingerprint = {row.secret_fingerprint: row for row in existing_rows}

    # Pre-count distinct incoming secrets not yet stored so exceeding the cap
    # fails atomically instead of silently dropping entries after a partial write.
    incoming_new_fingerprints: set[str] = set()
    for item in entries:
        fp = _totp_fingerprint(user.id, item.secret.get_secret_value())
        if fp not in by_fingerprint:
            incoming_new_fingerprints.add(fp)
    if len(existing_rows) + len(incoming_new_fingerprints) > MAX_USER_TOTP_ENTRIES:
        raise SelfServiceError(
            f"云端最多保存 {MAX_USER_TOTP_ENTRIES} 条 2FA 密钥（当前 {len(existing_rows)} 条，新增 {len(incoming_new_fingerprints)} 条超出上限），请先清理部分记录后再同步",
            status_code=400,
        )

    now = _utcnow()

    for item in entries:
        normalized_secret = item.secret.get_secret_value()
        fingerprint = _totp_fingerprint(user.id, normalized_secret)
        existing = by_fingerprint.get(fingerprint)
        if existing is not None:
            # Server values win on conflict; only fill blanks from local cache.
            if not existing.name and item.name:
                existing.name = item.name
                existing.updated_at = now
            if not existing.issuer and item.issuer:
                existing.issuer = item.issuer
                existing.updated_at = now
            if not existing.note and item.note:
                existing.note = item.note
                existing.updated_at = now
            continue

        try:
            encrypted = encrypt_secret(normalized_secret)
        except RuntimeError as exc:
            raise SelfServiceError("凭据加密服务未配置，暂时无法同步云端 2FA 密钥", status_code=503) from exc

        created = UserTotpEntry(
            user_id=user.id,
            name=item.name,
            issuer=item.issuer,
            encrypted_secret=encrypted,
            secret_fingerprint=fingerprint,
            digits=item.digits,
            period=item.period,
            note=item.note,
            created_at=now,
            updated_at=now,
        )
        try:
            with db.begin_nested():
                db.add(created)
                db.flush()
            by_fingerprint[fingerprint] = created
        except IntegrityError:
            raced = db.scalar(
                select(UserTotpEntry).where(
                    UserTotpEntry.user_id == user.id,
                    UserTotpEntry.secret_fingerprint == fingerprint,
                )
            )
            if raced is None:
                raise
            by_fingerprint[fingerprint] = raced

    db.flush()
    return list_user_totp_entries(db, user)


def update_user_totp(
    db: Session,
    user: User,
    entry_id: int,
    payload: UserTotpUpdate,
) -> UserTotpRead:
    _lock_user_quota(db, user.id)
    entry = db.scalar(
        select(UserTotpEntry).where(
            UserTotpEntry.id == entry_id,
            UserTotpEntry.user_id == user.id,
        )
    )
    if entry is None:
        raise SelfServiceError("未找到该 2FA 记录", status_code=404)

    fields = payload.model_fields_set
    new_encrypted: str | None = None
    target_fingerprint = entry.secret_fingerprint
    if "secret" in fields and payload.secret is not None:
        normalized_secret = payload.secret.get_secret_value()
        candidate_fingerprint = _totp_fingerprint(user.id, normalized_secret)
        if candidate_fingerprint != entry.secret_fingerprint:
            duplicate = db.scalar(
                select(UserTotpEntry.id).where(
                    UserTotpEntry.user_id == user.id,
                    UserTotpEntry.secret_fingerprint == candidate_fingerprint,
                    UserTotpEntry.id != entry.id,
                )
            )
            if duplicate is not None:
                raise SelfServiceError("该 2FA 密钥已存在", status_code=409)
            try:
                new_encrypted = encrypt_secret(normalized_secret)
            except RuntimeError as exc:
                raise SelfServiceError("凭据加密服务未配置，暂时无法更新 2FA 密钥", status_code=503) from exc
            target_fingerprint = candidate_fingerprint

    # Open the savepoint BEFORE mutating the ORM instance so SQLAlchemy's
    # pre-savepoint flush cannot leak a concurrent unique-constraint error
    # into the outer transaction.
    now = _utcnow()
    try:
        with db.begin_nested():
            if "name" in fields and payload.name is not None:
                entry.name = payload.name
            if "issuer" in fields and payload.issuer is not None:
                entry.issuer = payload.issuer
            if "note" in fields and payload.note is not None:
                entry.note = payload.note
            if "digits" in fields and payload.digits is not None:
                entry.digits = payload.digits
            if "period" in fields and payload.period is not None:
                entry.period = payload.period
            if new_encrypted is not None:
                entry.encrypted_secret = new_encrypted
                entry.secret_fingerprint = target_fingerprint
            entry.updated_at = now
            db.flush()
    except IntegrityError:
        duplicate = db.scalar(
            select(UserTotpEntry.id).where(
                UserTotpEntry.user_id == user.id,
                UserTotpEntry.secret_fingerprint == target_fingerprint,
                UserTotpEntry.id != entry.id,
            )
        )
        if duplicate is not None:
            raise SelfServiceError("该 2FA 密钥已存在", status_code=409) from None
        raise
    return _totp_to_read(entry)


def delete_user_totp(db: Session, user: User, entry_id: int) -> None:
    entry = db.scalar(
        select(UserTotpEntry).where(
            UserTotpEntry.id == entry_id,
            UserTotpEntry.user_id == user.id,
        )
    )
    if entry is None:
        raise SelfServiceError("未找到该 2FA 记录", status_code=404)
    db.delete(entry)
    db.flush()


# ---------------------------------------------------------------------------
# Merchant self-service: My Shops (matched by submitted_by or verified email)
# ---------------------------------------------------------------------------


def _user_email_normalized(user: User) -> str:
    return (user.email or "").strip().casefold()


def _intake_belongs_to_user(intake: SourceIntake, user: User) -> bool:
    if intake.origin != "manual":
        return False
    if intake.submitted_by is not None and intake.submitted_by == user.id:
        return True
    email = _user_email_normalized(user)
    if email and (intake.contact_email or "").strip().casefold() == email:
        return True
    return False


def _is_shop_level_intake(intake: SourceIntake) -> bool:
    candidate = (intake.source_url or intake.source_key or "").strip()
    if not candidate:
        return False
    parsed = urllib.parse.urlsplit(candidate)
    if parsed.path and _SINGLE_PRODUCT_PATH_RE.match(parsed.path):
        return False
    return True


def _source_origin(value: str) -> str:
    parsed = urllib.parse.urlsplit((value or "").strip())
    if not parsed.scheme or not parsed.hostname:
        return ""
    return urllib.parse.urlunsplit((parsed.scheme, parsed.netloc, "", "", ""))


def _resolve_shop_for_intake(db: Session, intake: SourceIntake) -> Shop | None:
    """Resolve the Shop row strictly corresponding to a shop-level SourceIntake."""
    if not _is_shop_level_intake(intake):
        return None

    raw_candidates = [v.strip() for v in (intake.source_url, intake.source_key) if (v or "").strip()]
    url_candidates: list[str] = []
    for candidate in raw_candidates:
        for variant in (candidate, candidate.rstrip("/"), f"{candidate.rstrip('/')}/"):
            if variant and variant not in url_candidates:
                url_candidates.append(variant)
    if url_candidates:
        matches = list(
            db.scalars(
                select(Shop).where(Shop.source_url.in_(url_candidates)).order_by(Shop.id.asc()).limit(2)
            )
        )
        if matches:
            return matches[0]

    key = (intake.source_key or "").strip()
    if key:
        match = db.scalar(
            select(Shop).where(func.lower(Shop.token) == key.casefold()).order_by(Shop.id.asc()).limit(1)
        )
        if match is not None:
            return match

    platform = (intake.detected_platform or intake.source_type or "").strip().casefold()
    if platform in _SINGLE_ORIGIN_PLATFORMS:
        origin = _source_origin(intake.source_url or intake.source_key)
        if origin:
            rows = list(
                db.scalars(
                    select(Shop)
                    .where(
                        or_(
                            Shop.source_url == origin,
                            Shop.source_url == f"{origin}/",
                        )
                    )
                    .order_by(Shop.id.asc())
                    .limit(2)
                )
            )
            if len(rows) == 1:
                return rows[0]
    return None


def _shop_claimed_by_earlier_owner(db: Session, shop: Shop, intake: SourceIntake, user: User) -> bool:
    """Prevent a later intake from hijacking a Shop already owned by another merchant.

    Uses the exact same resolution logic (`_resolve_shop_for_intake`) on earlier
    active manual shop-level intakes so trailing-slash variants and same-origin
    subpaths cannot bypass ownership conflict checks.
    """
    origin = _source_origin(shop.source_url)
    host = urllib.parse.urlsplit(shop.source_url or "").hostname or ""
    match_filters = [
        SourceIntake.source_url == shop.source_url,
        SourceIntake.source_key == shop.source_url,
        func.lower(SourceIntake.source_key) == shop.token.casefold(),
    ]
    if origin:
        match_filters.append(SourceIntake.source_url.like(f"{origin}%"))
        match_filters.append(SourceIntake.source_key.like(f"{origin}%"))
    elif host:
        match_filters.append(SourceIntake.source_url.ilike(f"%{host}%"))

    earlier = list(
        db.scalars(
            select(SourceIntake)
            .where(
                SourceIntake.origin == "manual",
                SourceIntake.id < intake.id,
                SourceIntake.status.in_(list(_SHOP_WRITE_AUTHORIZED_STATUSES)),
                or_(*match_filters),
            )
            .order_by(SourceIntake.id.asc())
        )
    )
    for other in earlier:
        if _intake_belongs_to_user(other, user):
            continue
        resolved = _resolve_shop_for_intake(db, other)
        if resolved is not None and resolved.id == shop.id:
            return True
    return False


def _owned_intakes_stmt(user: User):
    ownership = [SourceIntake.submitted_by == user.id]
    email = _user_email_normalized(user)
    if email:
        ownership.append(func.lower(func.trim(SourceIntake.contact_email)) == email)
    return (
        select(SourceIntake)
        .where(SourceIntake.origin == "manual", or_(*ownership))
        .order_by(SourceIntake.updated_at.desc(), SourceIntake.id.desc())
    )


def _authorized_shop_for_intake(db: Session, intake: SourceIntake, user: User) -> Shop | None:
    """Return the linked public Shop only when this intake is approved/published and uncontested."""
    if intake.status not in _SHOP_WRITE_AUTHORIZED_STATUSES:
        return None
    shop = _resolve_shop_for_intake(db, intake)
    if shop is not None and _shop_claimed_by_earlier_owner(db, shop, intake, user):
        return None
    return shop


def _user_shop_out(db: Session, intake: SourceIntake, user: User, snapshot_id: int | None) -> UserShopOut:
    shop = _authorized_shop_for_intake(db, intake, user)

    effective_platform = intake.detected_platform if intake.detected_platform and intake.detected_platform != "unknown" else intake.source_type
    pub_platform = public_source_platform(shop.platform if shop else effective_platform, shop.source_url if shop else intake.source_url)
    pub_label = source_platform_label(shop.platform if shop else effective_platform, shop.source_url if shop else intake.source_url)

    offer_count = 0
    total_clicks = 0
    if shop is not None:
        if snapshot_id is not None:
            offer_count = int(
                db.scalar(
                    select(func.count(Offer.id))
                    .join(Product, Offer.product_id == Product.id)
                    .where(
                        Offer.shop_id == shop.id,
                        Offer.snapshot_id == snapshot_id,
                        Offer.active.is_(True),
                        Offer.approved.is_(True),
                        Product.is_visible.is_(True),
                    )
                )
                or 0
            )
        total_clicks = int(
            db.scalar(select(func.count(OfferClick.id)).where(OfferClick.shop_id == shop.id)) or 0
        )

    shop_name = (
        (shop.custom_name or shop.name or intake.shop_name or shop.token)
        if shop is not None
        else (intake.shop_name or "")
    )
    description = (
        (shop.description if shop.description else intake.shop_description)
        if shop is not None
        else (intake.shop_description or "")
    )
    can_edit = (
        intake.status not in _NON_EDITABLE_INTAKE_STATUSES
        and _is_shop_level_intake(intake)
    )
    return UserShopOut(
        intake_id=intake.id,
        source_url=public_https_url_or_empty(intake.source_url) or intake.source_url,
        source_platform=pub_platform,
        source_platform_label=pub_label,
        status=intake.status,
        workflow_status=workflow_status(intake.status),
        decision_note=intake.decision_note or "",
        failure_reason=intake.failure_reason or "",
        product_count=intake.product_count or 0,
        shop_token=shop.token if shop else "",
        shop_url=public_https_url_or_empty(shop.source_url) if shop else "",
        shop_name=shop_name,
        description=description,
        shop_status=shop.status if shop else "",
        shop_is_visible=bool(shop.is_visible) if shop else False,
        offer_count=offer_count,
        total_clicks=total_clicks,
        last_success_at=shop.last_success_at if shop else None,
        can_edit=can_edit,
        is_shop_linked=shop is not None,
        created_at=intake.created_at,
        updated_at=intake.updated_at,
    )


def list_user_shops(db: Session, user: User) -> list[UserShopOut]:
    intakes = list(db.scalars(_owned_intakes_stmt(user)))
    snapshot = get_current_snapshot(db)
    snapshot_id = snapshot.id if snapshot is not None else None
    return [_user_shop_out(db, intake, user, snapshot_id) for intake in intakes]


def update_user_shop(
    db: Session,
    user: User,
    intake_id: int,
    payload: UserShopUpdate,
) -> UserShopOut:
    intake = db.get(SourceIntake, intake_id)
    if intake is None or not _intake_belongs_to_user(intake, user):
        raise SelfServiceError("未找到该店铺记录", status_code=404)
    if intake.status in _NON_EDITABLE_INTAKE_STATUSES:
        raise SelfServiceError("该店铺申请已驳回或停用，暂不支持自助修改", status_code=400)
    if not _is_shop_level_intake(intake):
        raise SelfServiceError("单个商品链接的申请不支持修改整店信息", status_code=400)

    fields = payload.model_fields_set
    now = _utcnow()
    if intake.submitted_by is None:
        intake.submitted_by = user.id
    if "shop_name" in fields and payload.shop_name is not None:
        intake.shop_name = payload.shop_name
    if "description" in fields and payload.description is not None:
        intake.shop_description = payload.description
    intake.updated_at = now

    shop = _authorized_shop_for_intake(db, intake, user)
    if shop is not None:
        if "shop_name" in fields and payload.shop_name is not None:
            shop.custom_name = payload.shop_name
            shop.name = payload.shop_name
        if "description" in fields and payload.description is not None:
            shop.description = payload.description
        shop.updated_at = now

    db.flush()
    snapshot = get_current_snapshot(db)
    return _user_shop_out(db, intake, user, snapshot.id if snapshot is not None else None)


# ---------------------------------------------------------------------------
# Relay operator self-service: My Relays
# ---------------------------------------------------------------------------


def _relay_belongs_to_user(station: RelayStation, user: User) -> bool:
    if station.submitted_by is not None and station.submitted_by == user.id:
        return True
    email = _user_email_normalized(user)
    if email and (station.contact_email or "").strip().casefold() == email:
        return True
    return False


def _user_relay_out(db: Session, station: RelayStation) -> UserRelayStationOut:
    return UserRelayStationOut.model_validate(station).model_copy(
        update={
            "url": public_https_url_or_empty(station.url),
            "base_url": public_https_url_or_empty(station.base_url),
            "has_api_key": station.has_api_key,
            "health": relay_health(db, station),
        }
    )


def list_user_relays(db: Session, user: User) -> list[UserRelayStationOut]:
    ownership = [RelayStation.submitted_by == user.id]
    email = _user_email_normalized(user)
    if email:
        ownership.append(func.lower(func.trim(RelayStation.contact_email)) == email)
    rows = list(
        db.scalars(
            select(RelayStation)
            .where(or_(*ownership))
            .order_by(RelayStation.updated_at.desc(), RelayStation.id.desc())
        )
    )
    return [_user_relay_out(db, row) for row in rows]


def _canonical_base_url(raw: str | None) -> str:
    cleaned = (raw or "").strip()
    if not cleaned:
        return ""
    normalized = public_https_url_or_empty(cleaned)
    return (normalized or cleaned).rstrip("/")


def _load_relay_for_update(db: Session, station_id: int) -> RelayStation | None:
    """Load a RelayStation with a row-level lock on PostgreSQL and fresh committed state."""
    stmt = select(RelayStation).where(RelayStation.id == station_id)
    bind = db.get_bind()
    if bind is not None and bind.dialect.name == "postgresql":
        stmt = stmt.with_for_update()
    return db.scalar(stmt.execution_options(populate_existing=True))


def update_user_relay(
    db: Session,
    user: User,
    station_id: int,
    payload: UserRelayStationUpdate,
) -> UserRelayStationOut:
    station = _load_relay_for_update(db, station_id)
    if station is None or not _relay_belongs_to_user(station, user):
        raise SelfServiceError("未找到该中转站记录", status_code=404)
    if station.review_status == "rejected":
        raise SelfServiceError("该中转站申请已驳回，如需重新审核请联系管理员", status_code=400)

    values = payload.model_dump(exclude_unset=True, exclude_none=True, exclude={"api_key"})
    api_key = None
    if "api_key" in payload.model_fields_set and payload.api_key is not None:
        if payload.api_key.get_secret_value().strip():
            api_key = payload.api_key

    if "base_url" in values:
        current_base = _canonical_base_url(station.base_url)
        next_base = _canonical_base_url(values["base_url"])
        if next_base != current_base and station.has_api_key and api_key is None:
            raise SelfServiceError(
                "修改 Base URL 时必须同时重新填写检测 API 密钥，避免将既有密钥发送至新地址",
                status_code=400,
            )

    if "groups" in values and values["groups"] is not None:
        values["groups"] = [
            group.model_dump() if hasattr(group, "model_dump") else group
            for group in values["groups"]
        ]

    try:
        configure_relay(db, station, values, api_key=api_key)
    except ValueError as exc:
        raise SelfServiceError(str(exc), status_code=422) from exc
    except RuntimeError as exc:
        raise SelfServiceError("凭据加密服务未配置，暂时无法更新检测密钥", status_code=503) from exc

    if station.submitted_by is None:
        station.submitted_by = user.id
    station.updated_at = _utcnow()
    db.flush()
    return _user_relay_out(db, station)
