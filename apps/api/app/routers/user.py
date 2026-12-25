import base64
from datetime import datetime, timedelta, timezone
import hashlib
import hmac
import json
import logging
import secrets
import threading
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from sqlalchemy import delete, func, or_, select, text, update
from sqlalchemy.exc import IntegrityError, OperationalError
from sqlalchemy.orm import Session

from ..database import get_db
from ..models import (
    CatalogSnapshot,
    CouponCampaign,
    Offer,
    Product,
    ShopCoupon,
    SystemSetting,
    User,
    UserActionLog,
    UserBotBinding,
    UserProductSubscription,
    UserSession,
)
from ..schemas import (
    BotCommandRequest,
    BotCommandResponse,
    CouponClaimResponse,
    CouponDropClaimRequest,
    CouponDropQualificationResponse,
    CouponDropStatus,
    CouponDropTrackRequest,
    CouponRead,
    CouponRedeemRequest,
    PasswordUpdateResponse,
    QQBotBindingStartResponse,
    SetPasswordRequest,
    UserBotBindingRead,
    UserBotBindingUpdate,
    UserCouponListOut,
    UserHeartbeatResponse,
    UserRead,
    UserRelayStationListOut,
    UserRelayStationOut,
    UserRelayStationUpdate,
    UserShopListOut,
    UserShopOut,
    UserShopUpdate,
    UserSubscriptionCreateOrUpdate,
    UserSubscriptionPatch,
    UserSubscriptionListOut,
    UserSubscriptionRead,
    UserTotpCreate,
    UserTotpListOut,
    UserTotpRead,
    UserTotpSyncRequest,
    UserTotpUpdate,
    UserTrackClickRequest,
)
from ..security import get_current_user, get_token_from_request, require_current_user
from ..services.auth import _session_token_digest, get_session_by_token, settle_session_activity
from ..services.bot_binding import (
    bind_current_user_qq,
    check_qq_binding_session,
    get_user_bindings,
    start_qq_binding_session,
    unbind_user_channel,
    update_binding_preferences,
)
from ..core.config import get_settings
from ..services.account_plans import canonical_product_slug
from ..services.catalog import _base_public_offer_query
from ..services.notification_hub import handle_inbound_chat_message
from ..services.source_platform import public_https_url_or_empty
from ..services.user_selfservice import (
    SelfServiceError,
    create_or_upsert_user_totp,
    delete_user_totp,
    list_user_relays,
    list_user_shops,
    list_user_totp_entries,
    sync_user_totp_entries,
    update_user_relay,
    update_user_shop,
    update_user_totp,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/v1/user", tags=["user"])

# Serializes lucky-drop claims within this process so per-user and global daily
# limits cannot be raced by concurrent requests; on PostgreSQL a transaction-scoped
# advisory lock additionally serializes claims across workers.
_CLAIM_DROP_LOCK = threading.Lock()
_DROP_CLAIM_PG_ADVISORY_KEY = 8831042191
_DROP_TOKEN_TTL_SECONDS = 5 * 60
_DROP_IP_DAILY_LIMIT = 2


def _escape_like(value: str) -> str:
    """Escape LIKE/ILIKE wildcard characters so codes match literally."""
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _client_ip_hash(request: Request) -> str:
    from .public import _client_address

    addr = _client_address(request)
    return hmac.new(
        get_settings().session_secret_key.encode("utf-8"),
        f"coupon-drop-ip:{addr}".encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()[:32]


def _mask_reward_code(code: str) -> str:
    cleaned = code.strip()
    if len(cleaned) <= 8:
        return "***"
    return f"{cleaned[:4]}***{cleaned[-4:]}"


def _drop_probability(db: Session, remaining_stock: int) -> int:
    base_prob = _get_setting_int(db, "coupon_drop_probability", default=20)
    if _get_setting_bool(db, "coupon_dynamic_drop", default=True):
        if remaining_stock < 5:
            base_prob = min(base_prob, 5)
        elif remaining_stock < 20:
            base_prob = min(base_prob, 15)
    return max(0, min(100, base_prob))


def _encode_drop_claim_token(
    *,
    issued_at: datetime,
    user_id: int | None = None,
    ip_hash: str = "",
    allow_account: bool = False,
) -> str:
    payload: dict[str, Any] = {
        "exp": int(issued_at.timestamp()) + _DROP_TOKEN_TTL_SECONDS,
        "nonce": secrets.token_urlsafe(24),
        "act": bool(allow_account),
    }
    if user_id is not None:
        payload["uid"] = int(user_id)
    if ip_hash:
        payload["iph"] = ip_hash
    encoded = base64.urlsafe_b64encode(
        json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8")
    ).decode("ascii").rstrip("=")
    signature = hmac.new(
        get_settings().session_secret_key.encode("utf-8"),
        encoded.encode("ascii"),
        hashlib.sha256,
    ).hexdigest()
    return f"{encoded}.{signature}"


def _validate_drop_claim_token(token: str, *, now: datetime) -> dict[str, Any] | None:
    try:
        encoded, signature = token.split(".", 1)
        expected = hmac.new(
            get_settings().session_secret_key.encode("utf-8"),
            encoded.encode("ascii"),
            hashlib.sha256,
        ).hexdigest()
        if not hmac.compare_digest(signature, expected):
            return None
        padding = "=" * (-len(encoded) % 4)
        payload = json.loads(base64.urlsafe_b64decode(encoded + padding))
        if int(payload.get("exp", 0)) < int(now.timestamp()):
            return None
        nonce = str(payload.get("nonce") or "")
        if len(nonce) < 20:
            return None
        uid_raw = payload.get("uid")
        uid = int(uid_raw) if isinstance(uid_raw, int) and not isinstance(uid_raw, bool) else None
        return {
            "token_hash": hashlib.sha256(token.encode("utf-8")).hexdigest(),
            "user_id": uid,
            "ip_hash": str(payload.get("iph") or ""),
            "allow_account": bool(payload.get("act", False)),
        }
    except (ValueError, TypeError, json.JSONDecodeError):
        return None


def _is_bot_enabled(db: Session) -> bool:
    s = db.scalar(select(SystemSetting).where(SystemSetting.key == "bot_enabled"))
    return True if not s or not s.value else s.value.strip().lower() in ("true", "1", "yes", "on")


def _binding_to_read(b: UserBotBinding) -> UserBotBindingRead:
    return UserBotBindingRead(
        id=b.id,
        channel=b.channel,
        target_id=b.target_id,
        is_active=b.is_active,
        notify_price_drop=b.notify_price_drop,
        notify_price_hike=b.notify_price_hike,
        created_at=b.created_at,
    )


@router.get("/profile")
def get_user_profile(
    current_user: User = Depends(require_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    bindings = get_user_bindings(db, current_user.id)
    qq_binding = next((b for b in bindings if b.channel == "qq"), None)
    return {
        "user": UserRead(
            id=current_user.id,
            email=current_user.email,
            nickname=current_user.nickname or (current_user.email.split("@")[0] if current_user.email else "用户"),
            avatar_url=current_user.avatar_url or "",
            has_qq_bound=bool(current_user.qq_openid),
            has_password=bool(current_user.password_hash),
            created_at=current_user.created_at,
        ),
        "qq_bot_binding": _binding_to_read(qq_binding) if qq_binding else None,
        "bot_enabled": _is_bot_enabled(db),
    }


@router.post("/password", response_model=PasswordUpdateResponse)
def set_user_password(
    payload: SetPasswordRequest,
    request: Request,
    current_user: User = Depends(require_current_user),
    db: Session = Depends(get_db),
) -> PasswordUpdateResponse:
    """Set a login password (first time) or change the existing one.

    First-time setup is allowed for any authenticated session because the
    session itself was established through a verified channel (email code or
    QQ OAuth). Changing an existing password requires the current password.
    """
    from .public import _client_address, _enforce_client_rate_limit
    from ..services.password_auth import hash_password, validate_password_strength, verify_password

    # Per-user limiter: throttles in-session guessing of the current password.
    _enforce_client_rate_limit(
        request,
        db,
        namespace=f"user-password-{current_user.id}",
        max_requests=20,
        window_seconds=600,
        detail="密码操作过于频繁，请稍后再试",
    )

    if not (current_user.email or "").strip():
        return PasswordUpdateResponse(
            success=False,
            message="当前账号未绑定邮箱，暂不支持密码登录；请使用 QQ 扫码或邮箱验证码登录",
            has_password=bool(current_user.password_hash),
        )

    has_password = bool(current_user.password_hash)
    if has_password:
        if not payload.current_password:
            return PasswordUpdateResponse(success=False, message="请输入当前密码", has_password=True)
        if not verify_password(payload.current_password, current_user.password_hash):
            return PasswordUpdateResponse(success=False, message="当前密码不正确", has_password=True)

    policy_error = validate_password_strength(payload.password)
    if policy_error:
        return PasswordUpdateResponse(success=False, message=policy_error, has_password=has_password)

    client_ip = _client_address(request)
    ua = request.headers.get("user-agent", "")
    now = datetime.now(timezone.utc)
    current_user.password_hash = hash_password(payload.password)
    current_user.updated_at = now
    db.add(
        UserActionLog(
            user_id=current_user.id,
            action_type="password_change" if has_password else "password_set",
            action_name="修改登录密码" if has_password else "设置登录密码",
            ip_address=client_ip,
            user_agent=ua,
            created_at=now,
        )
    )
    if has_password:
        # Credential rotation: revoke every other session so a leaked old
        # password cannot keep an attacker's session alive. The session making
        # this change stays signed in (match both digest and legacy plaintext).
        current_token = get_token_from_request(request)
        current_digest = _session_token_digest(current_token) if current_token else ""
        db.execute(
            delete(UserSession).where(
                UserSession.user_id == current_user.id,
                UserSession.token != current_digest,
                UserSession.token != (current_token or ""),
            )
        )
    db.commit()
    return PasswordUpdateResponse(
        success=True,
        message="登录密码已修改，其他设备已退出登录" if has_password else "登录密码已设置，下次可直接用邮箱 + 密码登录",
        has_password=True,
    )


def _subscription_to_read(
    sub: UserProductSubscription,
    db: Session,
    snapshot: CatalogSnapshot | None = None,
) -> UserSubscriptionRead:
    product = db.scalar(
        select(Product).where(Product.slug == sub.product_slug, Product.is_visible.is_(True))
    )
    p_name = product.display_name if product else sub.product_slug
    platform = product.platform if product else "AI"
    min_price = None
    stock_count = 0
    currency = "CNY"

    if snapshot is None:
        snapshot = db.scalar(
            select(CatalogSnapshot)
            .where(CatalogSnapshot.published_at.is_not(None))
            .order_by(CatalogSnapshot.id.desc())
            .limit(1)
        )

    if snapshot and product:
        min_offer = db.scalar(
            _base_public_offer_query(db, include_details=False, snapshot=snapshot)
            .where(
                Offer.product_id == product.id,
                Offer.is_comparable.is_(True),
                Offer.stock_count > 0,
            )
            .order_by(Offer.price.asc())
            .limit(1)
        )
        if min_offer:
            min_price = min_offer.price
            stock_count = min_offer.stock_count
            currency = min_offer.currency or "CNY"

    return UserSubscriptionRead(
        id=sub.id,
        product_slug=sub.product_slug,
        product_name=p_name,
        platform=platform,
        target_price=sub.target_price,
        current_min_price=min_price,
        current_currency=currency,
        stock_count=stock_count,
        notify_email=sub.notify_email,
        notify_bot=sub.notify_bot,
        created_at=sub.created_at,
        updated_at=sub.updated_at,
    )


@router.get("/subscriptions", response_model=UserSubscriptionListOut)
def get_user_subscriptions(
    request: Request,
    current_user: User = Depends(require_current_user),
    db: Session = Depends(get_db),
) -> UserSubscriptionListOut:
    _verify_expected_user_header(request, current_user)
    subs = list(
        db.scalars(
            select(UserProductSubscription)
            .where(UserProductSubscription.user_id == current_user.id)
            .order_by(UserProductSubscription.id.desc())
        )
    )
    snapshot = db.scalar(
        select(CatalogSnapshot)
        .where(CatalogSnapshot.published_at.is_not(None))
        .order_by(CatalogSnapshot.id.desc())
        .limit(1)
    )
    items = [_subscription_to_read(s, db, snapshot) for s in subs]
    bindings = get_user_bindings(db, current_user.id)
    bot_bound = any(b.is_active for b in bindings)
    email_bound = bool(current_user.email)
    return UserSubscriptionListOut(
        items=items,
        count=len(items),
        email_bound=email_bound,
        bot_bound=bot_bound,
    )


@router.post("/subscriptions", response_model=UserSubscriptionRead)
def create_or_update_subscription(
    payload: UserSubscriptionCreateOrUpdate,
    request: Request,
    current_user: User = Depends(require_current_user),
    db: Session = Depends(get_db),
) -> UserSubscriptionRead:
    _verify_expected_user_header(request, current_user)
    clean_slug = canonical_product_slug(payload.product_slug)
    product = db.scalar(
        select(Product).where(Product.slug == clean_slug, Product.is_visible.is_(True))
    )
    if not product:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"商品「{clean_slug}」不存在")

    sub = db.scalar(
        select(UserProductSubscription).where(
            UserProductSubscription.user_id == current_user.id,
            UserProductSubscription.product_slug == clean_slug,
        ).with_for_update()
    )
    now = datetime.now(timezone.utc)
    created = False
    if sub is None:
        try:
            with db.begin_nested():
                sub = UserProductSubscription(
                    user_id=current_user.id,
                    product_slug=clean_slug,
                    created_at=now,
                    updated_at=now,
                )
                db.add(sub)
                db.flush()
            created = True
        except IntegrityError:
            sub = db.scalar(
                select(UserProductSubscription)
                .where(
                    UserProductSubscription.user_id == current_user.id,
                    UserProductSubscription.product_slug == clean_slug,
                )
                .with_for_update()
            )
            if sub is None:
                raise
    # A stale tab or a local migration must also respect the winner of a
    # concurrent INSERT, including both notification preferences.
    if created or not payload.create_only:
        sub.target_price = payload.target_price
        sub.notify_email = payload.notify_email
        sub.notify_bot = payload.notify_bot
        sub.updated_at = now

    db.commit()
    db.refresh(sub)
    return _subscription_to_read(sub, db)


@router.delete("/subscriptions/{slug}")
def delete_subscription(
    slug: str,
    request: Request,
    current_user: User = Depends(require_current_user),
    db: Session = Depends(get_db),
) -> dict[str, bool]:
    _verify_expected_user_header(request, current_user)
    clean_slug = canonical_product_slug(slug)
    res = db.execute(
        delete(UserProductSubscription).where(
            UserProductSubscription.user_id == current_user.id,
            UserProductSubscription.product_slug == clean_slug,
        )
    )
    db.commit()
    return {"success": bool(res.rowcount and res.rowcount > 0)}


@router.patch("/subscriptions/{slug}", response_model=UserSubscriptionRead)
def patch_subscription(
    slug: str,
    payload: UserSubscriptionPatch,
    request: Request,
    current_user: User = Depends(require_current_user),
    db: Session = Depends(get_db),
) -> UserSubscriptionRead:
    _verify_expected_user_header(request, current_user)
    clean_slug = canonical_product_slug(slug)
    sub = db.scalar(
        select(UserProductSubscription).where(
            UserProductSubscription.user_id == current_user.id,
            UserProductSubscription.product_slug == clean_slug,
        )
    )
    if sub is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="关注记录不存在")
    fields = payload.model_fields_set
    if not fields:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="至少提供一个更新字段")
    if "target_price" in fields:
        sub.target_price = payload.target_price
    if "notify_email" in fields:
        sub.notify_email = bool(payload.notify_email)
    if "notify_bot" in fields:
        sub.notify_bot = bool(payload.notify_bot)
    sub.updated_at = datetime.now(timezone.utc)
    db.commit()
    db.refresh(sub)
    return _subscription_to_read(sub, db)



@router.post("/notifications/qq/start", response_model=QQBotBindingStartResponse)
def start_qq_binding(
    current_user: User = Depends(require_current_user),
    db: Session = Depends(get_db),
) -> QQBotBindingStartResponse:
    if not _is_bot_enabled(db):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="机器人功能已由管理员暂时关闭")
    res = start_qq_binding_session(db, current_user.id)
    return QQBotBindingStartResponse(
        session_id=res["session_id"],
        bind_code=res["bind_code"],
        qrcode_url=res.get("qrcode_url", ""),
        expires_in_seconds=res["expires_in_seconds"],
        instruction=res["instruction"],
    )


@router.get("/notifications/qq/status")
def get_qq_binding_status(
    session_id: str,
    current_user: User = Depends(require_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    return check_qq_binding_session(session_id, db=db, user_id=current_user.id)


@router.post("/notifications/qq/bind-current")
def bind_current_qq(
    current_user: User = Depends(require_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Instantly bind bot using already authenticated QQ account."""
    if not _is_bot_enabled(db):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="机器人功能已由管理员暂时关闭")
    binding = bind_current_user_qq(db, current_user)
    if binding is None:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="当前账号尚未关联 QQ，请使用下方扫码绑定")
    return {"success": True, "binding": _binding_to_read(binding)}


@router.put("/notifications/qq", response_model=UserBotBindingRead)
def update_qq_notification_preferences(
    payload: UserBotBindingUpdate,
    current_user: User = Depends(require_current_user),
    db: Session = Depends(get_db),
) -> UserBotBindingRead:
    binding = update_binding_preferences(
        db,
        current_user.id,
        channel="qq",
        is_active=payload.is_active,
        notify_price_drop=payload.notify_price_drop,
        notify_price_hike=payload.notify_price_hike,
    )
    if binding is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="尚未绑定 QQ 机器人")
    return _binding_to_read(binding)


@router.delete("/notifications/qq")
def unbind_qq_bot(
    current_user: User = Depends(require_current_user),
    db: Session = Depends(get_db),
) -> dict[str, bool]:
    success = unbind_user_channel(db, current_user.id, channel="qq")
    return {"success": success}


@router.post("/notifications/bot/command", response_model=BotCommandResponse)
def execute_bot_command(
    payload: BotCommandRequest,
    current_user: User = Depends(require_current_user),
    db: Session = Depends(get_db),
) -> BotCommandResponse:
    """Execute or simulate a bot chat command (e.g. plus, pro, 行情, 我的, 暂停推送).

    Identity is always derived from the authenticated user's own bindings;
    payload.sender_id is intentionally ignored (an anonymous caller must never
    be able to impersonate another user by supplying a known target id).
    """
    bindings = get_user_bindings(db, current_user.id)
    bound = next((b for b in bindings if b.channel == payload.channel), None)
    if bound:
        sender_id = bound.target_id
    elif current_user.qq_openid and payload.channel == "qq":
        sender_id = current_user.qq_openid
    else:
        sender_id = f"user_{current_user.id}"

    reply = handle_inbound_chat_message(
        text=payload.text,
        sender_id=sender_id,
        channel=payload.channel,
        db_session=db,
    )
    return BotCommandResponse(reply=reply)


def _ensure_utc(dt: datetime | None) -> datetime:
    if dt is None:
        return datetime.now(timezone.utc)
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _coupon_to_read(c: ShopCoupon) -> CouponRead:
    return CouponRead(
        id=c.id,
        reward_type=getattr(c, "reward_type", "coupon") or "coupon",
        name=c.name,
        code=c.code,
        usage_note=getattr(c, "usage_note", "") or "",
        allow_lucky_drop=bool(getattr(c, "allow_lucky_drop", True)),
        discount_amount=c.discount_amount,
        min_spend=c.min_spend,
        shop_id=getattr(c, "shop_id", None),
        shop_name=c.shop_name,
        shop_url=public_https_url_or_empty(c.shop_url),
        is_assigned=c.is_assigned,
        assigned_at=c.assigned_at,
        expires_at=c.expires_at,
        is_used=c.is_used,
        created_at=c.created_at,
        coupon_batch_id=getattr(c, "coupon_batch_id", 0) or 0,
        campaign_id=getattr(c, "campaign_id", None),
    )


@router.get("/coupons", response_model=UserCouponListOut)
def list_user_coupons(
    current_user: User = Depends(require_current_user),
    db: Session = Depends(get_db),
) -> UserCouponListOut:
    """List all shop coupons assigned to current user."""
    coupons = (
        db.scalars(
            select(ShopCoupon)
            .where(ShopCoupon.assigned_user_id == current_user.id)
            .order_by(ShopCoupon.assigned_at.desc(), ShopCoupon.id.desc())
        )
        .all()
    )
    return UserCouponListOut(
        items=[_coupon_to_read(c) for c in coupons],
        count=len(coupons),
    )


@router.post("/coupons/redeem", response_model=CouponClaimResponse)
def redeem_coupon(
    payload: CouponRedeemRequest,
    request: Request,
    current_user: User = Depends(require_current_user),
    db: Session = Depends(get_db),
) -> CouponClaimResponse:
    """Redeem a coupon using a campaign code (e.g. RADAR888) or direct coupon code."""
    raw_code = payload.code.strip()
    if not raw_code:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="兑换码不能为空")

    from .public import _client_address, _enforce_client_rate_limit

    _enforce_client_rate_limit(
        request,
        db,
        namespace=f"coupon-redeem-user-{current_user.id}",
        max_requests=20,
        window_seconds=10 * 60,
        detail="兑换尝试过于频繁，请稍后再试",
    )
    _enforce_client_rate_limit(
        request,
        db,
        namespace=f"coupon-redeem-ip-{_client_address(request)}",
        max_requests=40,
        window_seconds=10 * 60,
        detail="兑换尝试过于频繁，请稍后再试",
    )

    now = datetime.now(timezone.utc)

    # 1. Check if it matches a marketing campaign code (case-insensitive, literal match)
    campaign = db.scalar(
        select(CouponCampaign).where(
            CouponCampaign.campaign_code.ilike(_escape_like(raw_code), escape="\\"),
            CouponCampaign.is_active.is_(True),
        )
    )
    if campaign:
        # Lock the campaign row (Postgres) so quota / per-user checks and the
        # claim below happen inside one serialized critical section per campaign.
        campaign = db.scalar(
            select(CouponCampaign).where(CouponCampaign.id == campaign.id).with_for_update()
        )
        if _ensure_utc(campaign.expires_at) < now:
            return CouponClaimResponse(success=False, message="该活动口令已过期", coupon=None)
        if campaign.claimed_count >= campaign.total_quota:
            return CouponClaimResponse(success=False, message="该活动口令名额已被领完", coupon=None)

        # Check how many coupons this user has already claimed from this specific campaign
        user_claimed_count = (
            db.scalar(
                select(func.count(ShopCoupon.id)).where(
                    ShopCoupon.assigned_user_id == current_user.id,
                    ShopCoupon.campaign_id == campaign.id,
                )
            )
            or 0
        )
        if user_claimed_count >= campaign.max_per_user:
            return CouponClaimResponse(
                success=False,
                message=f"您已参与过该活动（每人限领 {campaign.max_per_user} 张），优惠券已保存在“我的优惠券”中",
                coupon=None,
            )

        # Find an unassigned reward strictly scoped to the campaign's reward type and shop.
        campaign_reward_type = getattr(campaign, "reward_type", "coupon") or "coupon"
        query = select(ShopCoupon).where(
            ShopCoupon.is_assigned.is_(False),
            ShopCoupon.is_used.is_(False),
            ShopCoupon.reward_type == campaign_reward_type,
            ShopCoupon.expires_at > now,
        )
        if campaign.shop_id:
            query = query.where(ShopCoupon.shop_id == campaign.shop_id)
        elif campaign.shop_url:
            normalized_shop_url = campaign.shop_url.strip().rstrip("/").casefold()
            query = query.where(
                func.lower(func.rtrim(ShopCoupon.shop_url, "/")) == normalized_shop_url
            )
        elif campaign_reward_type == "account":
            # Standalone account campaigns (no shop binding) must only draw from
            # standalone unbound account rewards, never another storefront's pool.
            query = query.where(
                ShopCoupon.shop_id.is_(None),
                or_(ShopCoupon.shop_url == "", ShopCoupon.shop_url.is_(None)),
            )

        coupon = None
        if campaign.coupon_batch_id > 0:
            coupon = db.scalar(
                query.where(ShopCoupon.coupon_batch_id == campaign.coupon_batch_id)
                .order_by(ShopCoupon.id.asc())
                .with_for_update(skip_locked=True)
                .limit(1)
            )
        # For shop coupons, fallback to other batches of the same shop and reward type;
        # for account rewards with an explicit batch id, enforce strict batch isolation.
        if not coupon and (campaign_reward_type == "coupon" or campaign.coupon_batch_id <= 0):
            coupon = db.scalar(
                query.order_by(ShopCoupon.id.asc())
                .with_for_update(skip_locked=True)
                .limit(1)
            )
        if not coupon:
            if campaign_reward_type == "account":
                return CouponClaimResponse(
                    success=False,
                    message="该活动福利已被领完或库存不足",
                    coupon=None,
                )
            shop_label = campaign.shop_name or "该店铺"
            return CouponClaimResponse(
                success=False,
                message=f"{shop_label}专属优惠券已被领完或库存不足",
                coupon=None,
            )

        coupon.is_assigned = True
        coupon.assigned_user_id = current_user.id
        coupon.assigned_at = now
        coupon.campaign_id = campaign.id
        # Atomic quota increment; loses the coupon claim if another request took
        # the last slot between the check above and this update.
        quota_taken = db.execute(
            update(CouponCampaign)
            .where(
                CouponCampaign.id == campaign.id,
                CouponCampaign.claimed_count < CouponCampaign.total_quota,
            )
            .values(claimed_count=CouponCampaign.claimed_count + 1)
        )
        if quota_taken.rowcount != 1:
            db.rollback()
            return CouponClaimResponse(success=False, message="该活动口令名额已被领完", coupon=None)
        db.commit()
        db.refresh(coupon)
        return CouponClaimResponse(
            success=True,
            message=f"兑换成功！已将【{coupon.name}】存入您的卡包",
            coupon=_coupon_to_read(coupon),
        )

    # 2. Check if it's a direct coupon code in shop_coupons
    direct_coupon = db.scalar(
        select(ShopCoupon).where(ShopCoupon.code == raw_code)
    )
    if direct_coupon:
        if direct_coupon.assigned_user_id == current_user.id:
            return CouponClaimResponse(
                success=True,
                message="该优惠券已在您的卡包中，无需重复兑换",
                coupon=_coupon_to_read(direct_coupon),
            )
        if direct_coupon.is_assigned:
            return CouponClaimResponse(success=False, message="该优惠券码已被其他用户兑换", coupon=None)
        if direct_coupon.is_used:
            return CouponClaimResponse(success=False, message="该优惠券码已核销", coupon=None)
        if _ensure_utc(direct_coupon.expires_at) < now:
            return CouponClaimResponse(success=False, message="该优惠券码已过期", coupon=None)

        # Atomic claim: only one concurrent request can flip is_assigned=False.
        claimed = db.execute(
            update(ShopCoupon)
            .where(
                ShopCoupon.id == direct_coupon.id,
                ShopCoupon.is_assigned.is_(False),
                ShopCoupon.is_used.is_(False),
            )
            .values(
                is_assigned=True,
                assigned_user_id=current_user.id,
                assigned_at=now,
            )
        )
        if claimed.rowcount != 1:
            return CouponClaimResponse(success=False, message="该优惠券码已被其他用户兑换", coupon=None)
        db.commit()
        db.refresh(direct_coupon)
        return CouponClaimResponse(
            success=True,
            message=f"兑换成功！已将【{direct_coupon.name}】存入您的卡包",
            coupon=_coupon_to_read(direct_coupon),
        )

    return CouponClaimResponse(success=False, message="未找到对应的兑换码或活动口令", coupon=None)


def _get_setting_bool(db: Session, key: str, default: bool = True) -> bool:
    s = db.scalar(select(SystemSetting).where(SystemSetting.key == key))
    if not s or not s.value:
        return default
    return s.value.strip().lower() in ("true", "1", "yes", "on")


def _get_setting_int(db: Session, key: str, default: int = 0) -> int:
    s = db.scalar(select(SystemSetting).where(SystemSetting.key == key))
    if not s or not s.value:
        return default
    try:
        return int(s.value.strip())
    except (ValueError, TypeError):
        return default


def _evaluate_account_drop_eligibility(
    db: Session,
    *,
    current_user: User | None,
    ip_hash: str,
    now: datetime,
) -> tuple[bool, str, dict[str, int]]:
    share = max(0, min(100, _get_setting_int(db, "coupon_account_drop_share", default=15)))
    daily_limit = max(0, min(1000, _get_setting_int(db, "coupon_account_daily_drop_limit", default=3)))
    max_cooldown_days = max(1, min(90, get_settings().privacy_log_retention_days))
    cooldown_days = max(1, min(max_cooldown_days, _get_setting_int(db, "coupon_account_cooldown_days", default=7)))
    min_age_minutes = max(0, min(10080, _get_setting_int(db, "coupon_account_min_register_minutes", default=5)))
    cfg = {
        "share": share,
        "daily_limit": daily_limit,
        "cooldown_days": cooldown_days,
        "min_age_minutes": min_age_minutes,
    }
    if share <= 0 or daily_limit <= 0:
        return False, "成品号彩蛋掉落暂未开启", cfg
    if current_user is None:
        return False, "请先登录后再领取成品号福利", cfg
    if min_age_minutes > 0:
        age_cutoff = now - timedelta(minutes=min_age_minutes)
        if _ensure_utc(current_user.created_at) > age_cutoff:
            return False, f"账号需注册满 {min_age_minutes} 分钟才可领取成品号福利", cfg

    day_cutoff = now - timedelta(hours=24)
    today_account_claims = (
        db.scalar(
            select(func.count(UserActionLog.id)).where(
                UserActionLog.action_type == "coupon_drop_account_claim",
                UserActionLog.created_at >= day_cutoff,
            )
        )
        or 0
    )
    if today_account_claims >= daily_limit:
        return False, "今日成品号福利名额已领完，明天再来试试吧~", cfg

    acct_cutoff = now - timedelta(days=cooldown_days)
    # Cooldown is bounded to <= privacy_log_retention_days so UserActionLog
    # authoritatively tracks lucky-drop account claims (without falsely counting
    # direct code redemptions) for both user and IP dimensions.
    recent_user_log = db.scalar(
        select(UserActionLog.id).where(
            UserActionLog.user_id == current_user.id,
            UserActionLog.action_type == "coupon_drop_account_claim",
            UserActionLog.created_at >= acct_cutoff,
        )
    )
    if recent_user_log is not None:
        return False, f"您在近 {cooldown_days} 天内已领取过成品号福利", cfg

    if ip_hash:
        recent_ip_account = db.scalar(
            select(UserActionLog.id).where(
                UserActionLog.action_type == "coupon_drop_account_claim",
                UserActionLog.ip_address == ip_hash,
                UserActionLog.created_at >= acct_cutoff,
            )
        )
        if recent_ip_account is not None:
            return False, f"当前网络环境近 {cooldown_days} 天内已领取过成品号福利", cfg

    return True, "", cfg


def _drop_pool_snapshot(
    db: Session,
    *,
    current_user: User | None,
    ip_hash: str,
    now: datetime,
) -> dict[str, Any]:
    enabled = _get_setting_bool(db, "coupon_drop_enabled", default=True)
    min_age_minutes = max(0, min(10080, _get_setting_int(db, "coupon_account_min_register_minutes", default=5)))
    if not enabled:
        return {
            "enabled": False,
            "probability": 0,
            "has_stock": False,
            "remaining_stock": 0,
            "has_coupon_stock": False,
            "has_account_stock": False,
            "can_drop_coupon": False,
            "can_drop_account": False,
            "eligible_for_account": False,
            "account_min_age_minutes": min_age_minutes,
        }

    cooldown_cutoff = now - timedelta(hours=24)
    daily_limit = _get_setting_int(db, "coupon_daily_drop_limit", default=100)
    daily_ok = True
    if daily_limit > 0:
        today_claimed = (
            db.scalar(
                select(func.count(UserActionLog.id)).where(
                    UserActionLog.action_type == "coupon_drop_claim_token",
                    UserActionLog.created_at >= cooldown_cutoff,
                )
            )
            or 0
        )
        daily_ok = today_claimed < daily_limit

    ip_daily_ok = True
    if ip_hash:
        ip_claimed_today = (
            db.scalar(
                select(func.count(UserActionLog.id)).where(
                    UserActionLog.action_type == "coupon_drop_claim_token",
                    UserActionLog.ip_address == ip_hash,
                    UserActionLog.created_at >= cooldown_cutoff,
                )
            )
            or 0
        )
        ip_daily_ok = ip_claimed_today < _DROP_IP_DAILY_LIMIT

    user_on_24h_cooldown = False
    if current_user is not None:
        user_on_24h_cooldown = (
            db.scalar(
                select(UserActionLog.id).where(
                    UserActionLog.user_id == current_user.id,
                    UserActionLog.action_type == "coupon_drop_claim_token",
                    UserActionLog.created_at >= cooldown_cutoff,
                )
            )
            is not None
        )

    coupon_stock = (
        db.scalar(
            select(func.count(ShopCoupon.id)).where(
                ShopCoupon.is_assigned.is_(False),
                ShopCoupon.is_used.is_(False),
                ShopCoupon.allow_lucky_drop.is_(True),
                ShopCoupon.reward_type == "coupon",
                ShopCoupon.expires_at > now,
            )
        )
        or 0
    )
    account_stock = (
        db.scalar(
            select(func.count(ShopCoupon.id)).where(
                ShopCoupon.is_assigned.is_(False),
                ShopCoupon.is_used.is_(False),
                ShopCoupon.allow_lucky_drop.is_(True),
                ShopCoupon.reward_type == "account",
                ShopCoupon.expires_at > now,
            )
        )
        or 0
    )

    account_eligible, _, acct_cfg = _evaluate_account_drop_eligibility(
        db,
        current_user=current_user,
        ip_hash=ip_hash,
        now=now,
    )

    base_ok = daily_ok and ip_daily_ok and not user_on_24h_cooldown
    can_drop_coupon = base_ok and coupon_stock > 0
    can_drop_account = base_ok and account_stock > 0 and account_eligible
    effective_stock = (coupon_stock if can_drop_coupon else 0) + (account_stock if can_drop_account else 0)
    probability = _drop_probability(db, effective_stock) if effective_stock > 0 else 0

    return {
        "enabled": True,
        "probability": probability,
        "has_stock": effective_stock > 0,
        "remaining_stock": effective_stock,
        "has_coupon_stock": coupon_stock > 0,
        "has_account_stock": account_stock > 0,
        "can_drop_coupon": can_drop_coupon,
        "can_drop_account": can_drop_account,
        "eligible_for_account": can_drop_account,
        "account_min_age_minutes": acct_cfg["min_age_minutes"],
    }


@router.get("/coupons/drop-status", response_model=CouponDropStatus)
def get_coupon_drop_status(
    request: Request,
    current_user: User | None = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> CouponDropStatus:
    """Check if lucky drop is enabled, its current dynamic probability, and eligible stock."""
    now = datetime.now(timezone.utc)
    ip_hash = _client_ip_hash(request)
    snap = _drop_pool_snapshot(db, current_user=current_user, ip_hash=ip_hash, now=now)
    return CouponDropStatus(
        enabled=snap["enabled"],
        probability=snap["probability"],
        has_stock=snap["has_stock"],
        remaining_stock=snap["remaining_stock"],
        has_coupon_stock=snap["has_coupon_stock"],
        has_account_stock=snap["has_account_stock"],
        eligible_for_account=snap["eligible_for_account"],
        account_min_age_minutes=snap["account_min_age_minutes"],
    )


def _pick_droppable_reward(db: Session, *, reward_type: str, now: datetime) -> ShopCoupon | None:
    return db.scalar(
        select(ShopCoupon)
        .where(
            ShopCoupon.is_assigned.is_(False),
            ShopCoupon.is_used.is_(False),
            ShopCoupon.allow_lucky_drop.is_(True),
            ShopCoupon.reward_type == reward_type,
            ShopCoupon.expires_at > now,
        )
        .order_by(ShopCoupon.id.asc())
        .with_for_update(skip_locked=True)
        .limit(1)
    )


@router.post("/coupons/claim-drop", response_model=CouponClaimResponse)
def claim_lucky_drop(
    payload: CouponDropClaimRequest,
    request: Request,
    current_user: User = Depends(require_current_user),
    db: Session = Depends(get_db),
) -> CouponClaimResponse:
    """Claim a lucky easter egg drop reward (supports coupons and account rewards)."""
    if not _get_setting_bool(db, "coupon_drop_enabled", default=True):
        return CouponClaimResponse(success=False, message="彩蛋福利活动已暂时关闭", coupon=None)

    ip_hash = _client_ip_hash(request)

    with _CLAIM_DROP_LOCK:
        now = datetime.now(timezone.utc)
        token_claims = _validate_drop_claim_token(payload.claim_token, now=now)
        if token_claims is None:
            return CouponClaimResponse(success=False, message="掉落资格无效或已过期，请重新参与活动", coupon=None)
        if token_claims["user_id"] is not None and token_claims["user_id"] != current_user.id:
            return CouponClaimResponse(success=False, message="掉落资格与当前账号不匹配，请重新参与活动", coupon=None)
        if token_claims["ip_hash"] and token_claims["ip_hash"] != ip_hash:
            return CouponClaimResponse(success=False, message="掉落资格已失效，请在原网络环境下重新参与", coupon=None)

        token_hash = token_claims["token_hash"]
        cooldown_cutoff = now - timedelta(hours=24)

        # Serialize claims across processes on PostgreSQL so daily/IP quotas cannot race.
        if db.get_bind().dialect.name == "postgresql":
            db.execute(text("SELECT pg_advisory_xact_lock(:key)"), {"key": _DROP_CLAIM_PG_ADVISORY_KEY})
        db.execute(select(User.id).where(User.id == current_user.id).with_for_update())

        token_used = db.scalar(
            select(UserActionLog.id).where(
                UserActionLog.action_type == "coupon_drop_claim_token",
                UserActionLog.target_id == token_hash,
            )
        )
        if token_used is not None:
            return CouponClaimResponse(success=False, message="该掉落资格已使用", coupon=None)

        # Daily global drop limit check
        daily_limit = _get_setting_int(db, "coupon_daily_drop_limit", default=100)
        if daily_limit > 0:
            today_claimed = (
                db.scalar(
                    select(func.count(UserActionLog.id)).where(
                        UserActionLog.action_type == "coupon_drop_claim_token",
                        UserActionLog.created_at >= cooldown_cutoff,
                    )
                )
                or 0
            )
            if today_claimed >= daily_limit:
                return CouponClaimResponse(
                    success=False,
                    message="今日福利发放已达上限，感谢支持，明天继续掉落哦~",
                    coupon=None,
                )

        # Frequency check: Has user claimed a drop in last 24h?
        recent_drop = db.scalar(
            select(UserActionLog)
            .where(
                UserActionLog.user_id == current_user.id,
                UserActionLog.action_type == "coupon_drop_claim_token",
                UserActionLog.created_at >= cooldown_cutoff,
            )
            .order_by(UserActionLog.created_at.desc(), UserActionLog.id.desc())
            .limit(1)
        )
        if recent_drop:
            coupon_id = (recent_drop.extra_data or {}).get("coupon_id")
            recent_coupon = db.get(ShopCoupon, coupon_id) if isinstance(coupon_id, int) else None
            if recent_coupon is None:
                recent_coupon = db.scalar(
                    select(ShopCoupon)
                    .where(
                        ShopCoupon.assigned_user_id == current_user.id,
                        ShopCoupon.assigned_at >= recent_drop.created_at,
                    )
                    .order_by(ShopCoupon.assigned_at.asc(), ShopCoupon.id.asc())
                    .limit(1)
                )
            return CouponClaimResponse(
                success=False,
                message="您在 24 小时内已领取过彩蛋福利啦，已在您的卡包中生效！",
                coupon=_coupon_to_read(recent_coupon) if recent_coupon else None,
            )

        # Per-IP 24h drop cap to deter multi-account farming
        ip_claimed_today = (
            db.scalar(
                select(func.count(UserActionLog.id)).where(
                    UserActionLog.action_type == "coupon_drop_claim_token",
                    UserActionLog.ip_address == ip_hash,
                    UserActionLog.created_at >= cooldown_cutoff,
                )
            )
            or 0
        )
        if ip_claimed_today >= _DROP_IP_DAILY_LIMIT:
            return CouponClaimResponse(
                success=False,
                message="当前网络环境今日领取次数已达上限，请明天再来参与~",
                coupon=None,
            )

        # Evaluate eligible reward types inside the critical section.
        account_eligible, account_reason, acct_cfg = _evaluate_account_drop_eligibility(
            db,
            current_user=current_user,
            ip_hash=ip_hash,
            now=now,
        )
        # Only tokens issued to an already-eligible logged-in session may claim account rewards.
        can_claim_account = account_eligible and token_claims["allow_account"]

        coupon_available = (
            db.scalar(
                select(ShopCoupon.id).where(
                    ShopCoupon.is_assigned.is_(False),
                    ShopCoupon.is_used.is_(False),
                    ShopCoupon.allow_lucky_drop.is_(True),
                    ShopCoupon.reward_type == "coupon",
                    ShopCoupon.expires_at > now,
                ).limit(1)
            )
            is not None
        )
        account_available = (
            can_claim_account
            and db.scalar(
                select(ShopCoupon.id).where(
                    ShopCoupon.is_assigned.is_(False),
                    ShopCoupon.is_used.is_(False),
                    ShopCoupon.allow_lucky_drop.is_(True),
                    ShopCoupon.reward_type == "account",
                    ShopCoupon.expires_at > now,
                ).limit(1)
            )
            is not None
        )

        coupon: ShopCoupon | None = None
        if coupon_available and account_available:
            prefer_account = secrets.randbelow(100) < acct_cfg["share"]
            first_type, second_type = ("account", "coupon") if prefer_account else ("coupon", "account")
            coupon = _pick_droppable_reward(db, reward_type=first_type, now=now)
            if coupon is None:
                coupon = _pick_droppable_reward(db, reward_type=second_type, now=now)
        elif account_available:
            coupon = _pick_droppable_reward(db, reward_type="account", now=now)
        elif coupon_available:
            coupon = _pick_droppable_reward(db, reward_type="coupon", now=now)

        if not coupon:
            if not coupon_available and not account_eligible and account_reason:
                has_any_account_stock = (
                    db.scalar(
                        select(ShopCoupon.id).where(
                            ShopCoupon.is_assigned.is_(False),
                            ShopCoupon.is_used.is_(False),
                            ShopCoupon.allow_lucky_drop.is_(True),
                            ShopCoupon.reward_type == "account",
                            ShopCoupon.expires_at > now,
                        ).limit(1)
                    )
                    is not None
                )
                if has_any_account_stock:
                    return CouponClaimResponse(success=False, message=account_reason, coupon=None)
            return CouponClaimResponse(
                success=False,
                message="今日专享福利已被抢光啦，感谢支持，明天继续掉落哦~",
                coupon=None,
            )

        is_account_reward = (getattr(coupon, "reward_type", "coupon") or "coupon") == "account"
        coupon.is_assigned = True
        coupon.assigned_user_id = current_user.id
        coupon.assigned_at = now
        db.add(
            UserActionLog(
                user_id=current_user.id,
                action_type="coupon_drop_claim_token",
                action_name="消费彩蛋掉落资格",
                target_id=token_hash,
                ip_address=ip_hash,
                extra_data={"coupon_id": coupon.id, "reward_type": coupon.reward_type},
                created_at=now,
            )
        )
        if is_account_reward:
            db.add(
                UserActionLog(
                    user_id=current_user.id,
                    action_type="coupon_drop_account_claim",
                    action_name=f"领取成品号福利: {coupon.name}",
                    target_id=str(coupon.id),
                    ip_address=ip_hash,
                    extra_data={"coupon_id": coupon.id, "code_preview": _mask_reward_code(coupon.code)},
                    created_at=now,
                )
            )
        claim_extra = (
            {"reward_type": "account", "code_preview": _mask_reward_code(coupon.code), "name": coupon.name}
            if is_account_reward
            else {
                "reward_type": "coupon",
                "code": coupon.code,
                "shop_name": coupon.shop_name,
                "discount": str(coupon.discount_amount),
            }
        )
        db.add(
            UserActionLog(
                user_id=current_user.id,
                action_type="coupon_claim",
                action_name=f"领取{'成品号福利' if is_account_reward else '优惠券'}: {coupon.name}",
                target_id=str(coupon.id),
                extra_data=claim_extra,
                created_at=now,
            )
        )
        db.commit()
        db.refresh(coupon)
    if (getattr(coupon, "reward_type", "coupon") or "coupon") == "account":
        success_msg = f"🎉 恭喜获得隐藏福利【{coupon.name}】！已自动存入个人卡包。"
    else:
        success_msg = f"🎉 恭喜获得{coupon.shop_name or '店铺'}【{coupon.name}】！已自动存入个人卡包。"
    return CouponClaimResponse(
        success=True,
        message=success_msg,
        coupon=_coupon_to_read(coupon),
    )


@router.post("/coupons/record-drop-trigger", response_model=CouponDropQualificationResponse)
def record_coupon_drop_trigger(
    payload: CouponDropTrackRequest,
    request: Request,
    current_user: User | None = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> CouponDropQualificationResponse:
    """Perform the server-side drop draw and return a bound, single-use claim capability."""
    from .public import _client_address, _enforce_client_rate_limit

    _enforce_client_rate_limit(
        request,
        db,
        namespace=f"coupon-drop-draw-{current_user.id if current_user else 'anonymous'}",
        max_requests=1,
        window_seconds=60,
        detail="掉落抽签过于频繁，请稍后再试",
    )
    client_ip = _client_address(request)
    ip_hash = _client_ip_hash(request)
    ua = request.headers.get("user-agent", "")
    now = datetime.now(timezone.utc)
    user_id = current_user.id if current_user else None

    snap = _drop_pool_snapshot(db, current_user=current_user, ip_hash=ip_hash, now=now)
    probability = snap["probability"]
    if probability <= 0:
        return CouponDropQualificationResponse(success=True, eligible=False, claim_token="")

    eligible = secrets.randbelow(10_000) < probability * 100
    if not eligible:
        return CouponDropQualificationResponse(success=True, eligible=False, claim_token="")

    log = UserActionLog(
        user_id=user_id,
        action_type="coupon_drop_trigger",
        action_name="前台彩蛋福利触发",
        target_id="lucky_coupon_drop",
        page=payload.page or "",
        ip_address=client_ip,
        user_agent=ua,
        extra_data={
            **(payload.extra_data or {}),
            "eligible": True,
            "probability": probability,
            "allow_account": snap["can_drop_account"],
        },
        created_at=now,
    )
    db.add(log)
    db.commit()
    return CouponDropQualificationResponse(
        success=True,
        eligible=True,
        claim_token=_encode_drop_claim_token(
            issued_at=now,
            user_id=user_id,
            ip_hash=ip_hash,
            allow_account=snap["can_drop_account"],
        ),
    )


@router.post("/heartbeat", response_model=UserHeartbeatResponse)
def user_heartbeat(
    request: Request,
    current_user: User = Depends(require_current_user),
    db: Session = Depends(get_db),
) -> UserHeartbeatResponse:
    now = datetime.now(timezone.utc)
    token = get_token_from_request(request)
    session = get_session_by_token(db, token) if token else None

    # Settle online seconds from the session's own activity baseline so that
    # clicks and logout cannot double- or under-count the same interval.
    settle_session_activity(db, current_user, session, now=now)

    db.commit()
    return UserHeartbeatResponse(
        status="ok",
        online_seconds=current_user.total_duration_seconds or 0,
        is_online=True,
    )


@router.post("/track-click")
def user_track_click(
    payload: UserTrackClickRequest,
    request: Request,
    current_user: User | None = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    from .public import _client_address, _enforce_client_rate_limit

    _enforce_client_rate_limit(
        request,
        db,
        namespace="user-click-telemetry",
        max_requests=120,
        window_seconds=60,
        detail="too many click events",
    )
    client_ip = _client_address(request)
    ua = request.headers.get("user-agent", "")
    now = datetime.now(timezone.utc)

    user_id = current_user.id if current_user else None
    session = None
    if current_user:
        token = get_token_from_request(request)
        session = get_session_by_token(db, token) if token else None
        # Settle online seconds from the same baseline the heartbeat uses, then
        # atomically bump the click counter (read-modify-write loses updates).
        settle_session_activity(db, current_user, session, now=now)
        db.execute(
            update(User)
            .where(User.id == current_user.id)
            .values(button_click_count=User.button_click_count + 1)
        )

    log = UserActionLog(
        user_id=user_id,
        action_type="button_click",
        action_name=payload.button_name,
        target_id=payload.button_id or "",
        page=payload.page or "",
        ip_address=client_ip,
        user_agent=ua,
        extra_data=payload.extra_data or {},
        created_at=now,
    )
    db.add(log)
    db.commit()
    if current_user:
        db.refresh(current_user)
    return {
        "status": "ok",
        "recorded": True,
        "click_count": current_user.button_click_count if current_user else 0,
    }


def _raise_selfservice(exc: SelfServiceError) -> None:
    raise HTTPException(status_code=exc.status_code, detail=exc.detail) from None


def _verify_expected_user_header(request: Request, current_user: User) -> None:
    """Reject stale cross-tab requests when another tab switched accounts."""
    raw = (request.headers.get("x-expected-user-id") or "").strip()
    if not raw:
        return
    if not raw.isascii() or not raw.isdigit() or len(raw) > 20:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="当前登录账号已切换，请刷新页面后重试",
        )
    if int(raw) != current_user.id:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="当前登录账号已切换，请刷新页面后重试",
        )


# ---------------------------------------------------------------------------
# User 2FA (TOTP) vault endpoints
# ---------------------------------------------------------------------------


@router.get("/2fa", response_model=UserTotpListOut)
def get_user_2fa_entries(
    request: Request,
    response: Response,
    current_user: User = Depends(require_current_user),
    db: Session = Depends(get_db),
) -> UserTotpListOut:
    response.headers["Cache-Control"] = "no-store"
    _verify_expected_user_header(request, current_user)
    try:
        items = list_user_totp_entries(db, current_user)
    except SelfServiceError as exc:
        _raise_selfservice(exc)
    return UserTotpListOut(items=items, count=len(items))


@router.post("/2fa", response_model=UserTotpRead, status_code=status.HTTP_201_CREATED)
def add_user_2fa_entry(
    payload: UserTotpCreate,
    request: Request,
    response: Response,
    current_user: User = Depends(require_current_user),
    db: Session = Depends(get_db),
) -> UserTotpRead:
    from .public import _enforce_client_rate_limit

    _verify_expected_user_header(request, current_user)
    _enforce_client_rate_limit(
        request,
        db,
        namespace=f"user-2fa-{current_user.id}",
        max_requests=60,
        window_seconds=600,
        detail="2FA 保存请求过于频繁，请稍后再试",
    )
    response.headers["Cache-Control"] = "no-store"
    try:
        item, created = create_or_upsert_user_totp(db, current_user, payload)
        db.commit()
    except SelfServiceError as exc:
        db.rollback()
        _raise_selfservice(exc)
    if not created:
        response.status_code = status.HTTP_200_OK
    return item


@router.post("/2fa/sync", response_model=UserTotpListOut)
def sync_user_2fa(
    payload: UserTotpSyncRequest,
    request: Request,
    response: Response,
    current_user: User = Depends(require_current_user),
    db: Session = Depends(get_db),
) -> UserTotpListOut:
    from .public import _enforce_client_rate_limit

    _verify_expected_user_header(request, current_user)
    _enforce_client_rate_limit(
        request,
        db,
        namespace=f"user-2fa-sync-{current_user.id}",
        max_requests=30,
        window_seconds=600,
        detail="2FA 同步请求过于频繁，请稍后再试",
    )
    response.headers["Cache-Control"] = "no-store"
    try:
        items = sync_user_totp_entries(db, current_user, payload.entries)
        db.commit()
    except SelfServiceError as exc:
        db.rollback()
        _raise_selfservice(exc)
    return UserTotpListOut(items=items, count=len(items))


@router.patch("/2fa/{entry_id}", response_model=UserTotpRead)
def patch_user_2fa_entry(
    entry_id: int,
    payload: UserTotpUpdate,
    request: Request,
    response: Response,
    current_user: User = Depends(require_current_user),
    db: Session = Depends(get_db),
) -> UserTotpRead:
    from .public import _enforce_client_rate_limit

    _verify_expected_user_header(request, current_user)
    _enforce_client_rate_limit(
        request,
        db,
        namespace=f"user-2fa-{current_user.id}",
        max_requests=60,
        window_seconds=600,
        detail="2FA 修改请求过于频繁，请稍后再试",
    )
    response.headers["Cache-Control"] = "no-store"
    try:
        item = update_user_totp(db, current_user, entry_id, payload)
        db.commit()
    except SelfServiceError as exc:
        db.rollback()
        _raise_selfservice(exc)
    return item


@router.delete("/2fa/{entry_id}")
def remove_user_2fa_entry(
    entry_id: int,
    request: Request,
    response: Response,
    current_user: User = Depends(require_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    from .public import _enforce_client_rate_limit

    _verify_expected_user_header(request, current_user)
    _enforce_client_rate_limit(
        request,
        db,
        namespace=f"user-2fa-{current_user.id}",
        max_requests=60,
        window_seconds=600,
        detail="2FA 删除请求过于频繁，请稍后再试",
    )
    response.headers["Cache-Control"] = "no-store"
    try:
        delete_user_totp(db, current_user, entry_id)
        db.commit()
    except SelfServiceError as exc:
        db.rollback()
        _raise_selfservice(exc)
    return {"success": True}


# ---------------------------------------------------------------------------
# Merchant self-service: My Shops
# ---------------------------------------------------------------------------


@router.get("/shops", response_model=UserShopListOut)
def get_user_shops(
    response: Response,
    current_user: User = Depends(require_current_user),
    db: Session = Depends(get_db),
) -> UserShopListOut:
    response.headers["Cache-Control"] = "no-store"
    items = list_user_shops(db, current_user)
    return UserShopListOut(items=items, count=len(items))


@router.patch("/shops/{intake_id}", response_model=UserShopOut)
def patch_user_shop(
    intake_id: int,
    payload: UserShopUpdate,
    request: Request,
    response: Response,
    current_user: User = Depends(require_current_user),
    db: Session = Depends(get_db),
) -> UserShopOut:
    from .public import _client_address, _enforce_client_rate_limit

    _enforce_client_rate_limit(
        request,
        db,
        namespace=f"user-shop-{current_user.id}",
        max_requests=30,
        window_seconds=600,
        detail="店铺资料修改过于频繁，请稍后再试",
    )
    response.headers["Cache-Control"] = "no-store"
    try:
        # Publishing holds the intake and shop rows during its replay. A merchant
        # edit should return promptly and leave both rows untouched if they are busy.
        if db.get_bind().dialect.name == "postgresql":
            db.execute(text("SET LOCAL lock_timeout = '1500ms'"))
        updated = update_user_shop(db, current_user, intake_id, payload)
        db.add(
            UserActionLog(
                user_id=current_user.id,
                action_type="merchant_shop_update",
                action_name="更新我的店铺资料",
                target_id=str(intake_id),
                page="/account",
                ip_address=_client_address(request),
                user_agent=request.headers.get("user-agent", ""),
                extra_data={"shop_token": updated.shop_token, "fields": sorted(payload.model_fields_set)},
            )
        )
        db.commit()
    except SelfServiceError as exc:
        db.rollback()
        _raise_selfservice(exc)
    except OperationalError as exc:
        db.rollback()
        if getattr(exc.orig, "sqlstate", None) not in {"55P03", "57014"}:
            raise
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="店铺资料暂时无法保存，请保留编辑内容，稍后重试。",
            headers={"Cache-Control": "no-store", "Retry-After": "60"},
        ) from None
    from ..services.catalog import clear_public_read_caches
    clear_public_read_caches()
    return updated


# ---------------------------------------------------------------------------
# Relay operator self-service: My Relays
# ---------------------------------------------------------------------------


@router.get("/relays", response_model=UserRelayStationListOut)
def get_user_relays(
    response: Response,
    current_user: User = Depends(require_current_user),
    db: Session = Depends(get_db),
) -> UserRelayStationListOut:
    response.headers["Cache-Control"] = "no-store"
    items = list_user_relays(db, current_user)
    return UserRelayStationListOut(items=items, count=len(items))


@router.patch("/relays/{station_id}", response_model=UserRelayStationOut)
def patch_user_relay(
    station_id: int,
    payload: UserRelayStationUpdate,
    request: Request,
    response: Response,
    current_user: User = Depends(require_current_user),
    db: Session = Depends(get_db),
) -> UserRelayStationOut:
    from .public import _client_address, _enforce_client_rate_limit

    _enforce_client_rate_limit(
        request,
        db,
        namespace=f"user-relay-{current_user.id}",
        max_requests=30,
        window_seconds=600,
        detail="中转站资料修改过于频繁，请稍后再试",
    )
    response.headers["Cache-Control"] = "no-store"
    try:
        updated = update_user_relay(db, current_user, station_id, payload)
        db.add(
            UserActionLog(
                user_id=current_user.id,
                action_type="user_relay_update",
                action_name="更新我的中转站资料",
                target_id=str(station_id),
                page="/account",
                ip_address=_client_address(request),
                user_agent=request.headers.get("user-agent", ""),
                extra_data={"fields": sorted(payload.model_fields_set)},
            )
        )
        db.commit()
    except SelfServiceError as exc:
        db.rollback()
        _raise_selfservice(exc)
    if updated.url:
        from ..services.relay_icons import clear_relay_icon_cache
        clear_relay_icon_cache(updated.url)
    return updated
