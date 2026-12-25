import sys
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.database import Base, get_db
from app.main import app
from app.models import CouponCampaign, ShopCoupon, User, UserSession
from app.routers.user import _encode_drop_claim_token


@pytest.fixture
def test_db():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    Base.metadata.create_all(bind=engine)
    db = TestingSessionLocal()
    try:
        yield db
    finally:
        db.close()
        Base.metadata.drop_all(bind=engine)


@pytest.fixture
def client(test_db):
    def override_get_db():
        try:
            yield test_db
        finally:
            pass

    app.dependency_overrides[get_db] = override_get_db
    yield TestClient(app)
    app.dependency_overrides.clear()


def _login_user(test_db, user: User, client: TestClient) -> dict[str, str]:
    import secrets
    token = secrets.token_hex(32)
    session = UserSession(
        token=token,
        user_id=user.id,
        expires_at=datetime.now(timezone.utc) + timedelta(days=7),
    )
    test_db.add(session)
    test_db.commit()
    client.cookies.set("pm_session", token)
    return {"Authorization": f"Bearer {token}"}


def _drop_token() -> str:
    return _encode_drop_claim_token(issued_at=datetime.now(timezone.utc))


def test_user_coupons_unauthenticated(client: TestClient):
    res = client.get("/api/v1/user/coupons")
    assert res.status_code == 401

    res = client.post("/api/v1/user/coupons/redeem", json={"code": "RADAR888"})
    assert res.status_code == 401

    res = client.post(
        "/api/v1/user/coupons/claim-drop",
        json={"claim_token": _drop_token()},
    )
    assert res.status_code == 401


def test_user_coupons_empty_wallet(client: TestClient, test_db):
    user = User(id=1, email="test@example.com", nickname="测试员")
    test_db.add(user)
    test_db.commit()
    headers = _login_user(test_db, user, client)

    res = client.get("/api/v1/user/coupons", headers=headers)
    assert res.status_code == 200
    data = res.json()
    assert data["count"] == 0
    assert data["items"] == []


def test_claim_lucky_drop_success_and_rate_limit(client: TestClient, test_db):
    user = User(id=1, email="test@example.com", nickname="测试员")
    test_db.add(user)

    future = datetime.now(timezone.utc) + timedelta(days=30)
    coupon1 = ShopCoupon(
        coupon_batch_id=11529,
        name="彩头AI专享立减券 (满15减5)",
        code="3602984211",
        discount_amount=Decimal("5.00"),
        min_spend=Decimal("15.00"),
        shop_name="彩头AI",
        shop_url="https://wzyp.cn/shop/pricememo",
        is_assigned=False,
        expires_at=future,
    )
    coupon2 = ShopCoupon(
        coupon_batch_id=11529,
        name="彩头AI专享立减券 (满15减5)",
        code="4432078218",
        discount_amount=Decimal("5.00"),
        min_spend=Decimal("15.00"),
        shop_name="彩头AI",
        shop_url="https://wzyp.cn/shop/pricememo",
        is_assigned=False,
        expires_at=future,
    )
    test_db.add_all([coupon1, coupon2])
    test_db.commit()

    headers = _login_user(test_db, user, client)

    # First claim: Success
    res = client.post(
        "/api/v1/user/coupons/claim-drop",
        json={"claim_token": _drop_token()},
        headers=headers,
    )
    assert res.status_code == 200
    data = res.json()
    assert data["success"] is True
    assert data["coupon"]["code"] == "3602984211"
    assert float(data["coupon"]["discount_amount"]) == 5.0
    assert float(data["coupon"]["min_spend"]) == 15.0

    # Wallet check
    res = client.get("/api/v1/user/coupons", headers=headers)
    assert res.status_code == 200
    wallet = res.json()
    assert wallet["count"] == 1
    assert wallet["items"][0]["code"] == "3602984211"

    # Second claim within 24 hours: Cooldown rejected
    res2 = client.post(
        "/api/v1/user/coupons/claim-drop",
        json={"claim_token": _drop_token()},
        headers=headers,
    )
    assert res2.status_code == 200
    data2 = res2.json()
    assert data2["success"] is False
    assert "24 小时" in data2["message"]
    assert data2["coupon"]["code"] == "3602984211"


def test_claim_lucky_drop_pool_exhausted(client: TestClient, test_db):
    user = User(id=1, email="test@example.com", nickname="测试员")
    test_db.add(user)
    test_db.commit()
    headers = _login_user(test_db, user, client)

    # Empty coupon pool
    res = client.post(
        "/api/v1/user/coupons/claim-drop",
        json={"claim_token": _drop_token()},
        headers=headers,
    )
    assert res.status_code == 200
    data = res.json()
    assert data["success"] is False
    assert "抢光" in data["message"]


def test_redeem_campaign_code(client: TestClient, test_db):
    user = User(id=1, email="test@example.com", nickname="测试员")
    test_db.add(user)

    future = datetime.now(timezone.utc) + timedelta(days=30)
    campaign = CouponCampaign(
        campaign_code="RADAR888",
        title="雷达站专属回馈",
        coupon_batch_id=11529,
        max_per_user=1,
        total_quota=50,
        claimed_count=0,
        is_active=True,
        expires_at=future,
    )
    coupon = ShopCoupon(
        coupon_batch_id=11529,
        name="满15减5元口令券",
        code="2001954499",
        discount_amount=Decimal("5.00"),
        min_spend=Decimal("15.00"),
        shop_name="彩头AI",
        shop_url="https://wzyp.cn/shop/pricememo",
        is_assigned=False,
        expires_at=future,
    )
    test_db.add_all([campaign, coupon])
    test_db.commit()

    headers = _login_user(test_db, user, client)

    # Redeem with lowercase / uppercase campaign code
    res = client.post("/api/v1/user/coupons/redeem", json={"code": "radar888"}, headers=headers)
    assert res.status_code == 200
    data = res.json()
    assert data["success"] is True
    assert data["coupon"]["code"] == "2001954499"

    # Try redeeming again: limit 1 per user
    res2 = client.post("/api/v1/user/coupons/redeem", json={"code": "RADAR888"}, headers=headers)
    assert res2.status_code == 200
    data2 = res2.json()
    assert data2["success"] is False
    assert "限领 1 张" in data2["message"]


def test_redeem_direct_coupon_code(client: TestClient, test_db):
    user1 = User(id=1, email="user1@example.com", nickname="用户1")
    user2 = User(id=2, email="user2@example.com", nickname="用户2")
    test_db.add_all([user1, user2])

    future = datetime.now(timezone.utc) + timedelta(days=30)
    coupon = ShopCoupon(
        coupon_batch_id=11529,
        name="满15减5元专享券",
        code="6669300217",
        discount_amount=Decimal("5.00"),
        min_spend=Decimal("15.00"),
        shop_name="彩头AI",
        shop_url="https://wzyp.cn/shop/pricememo",
        is_assigned=False,
        expires_at=future,
    )
    test_db.add(coupon)
    test_db.commit()

    headers1 = _login_user(test_db, user1, client)

    # User 1 claims via direct code
    res = client.post("/api/v1/user/coupons/redeem", json={"code": "6669300217"}, headers=headers1)
    assert res.status_code == 200
    data = res.json()
    assert data["success"] is True
    assert data["coupon"]["code"] == "6669300217"

    # User 1 repeats: already in wallet
    res_repeat = client.post("/api/v1/user/coupons/redeem", json={"code": "6669300217"}, headers=headers1)
    assert res_repeat.status_code == 200
    assert res_repeat.json()["success"] is True
    assert "已在您的卡包中" in res_repeat.json()["message"]

    # User 2 tries to claim same code
    headers2 = _login_user(test_db, user2, client)
    res_other = client.post("/api/v1/user/coupons/redeem", json={"code": "6669300217"}, headers=headers2)
    assert res_other.status_code == 200
    assert res_other.json()["success"] is False
    assert "已被其他用户兑换" in res_other.json()["message"]


def test_direct_coupon_redemption_does_not_consume_drop_cooldown(client: TestClient, test_db):
    user = User(id=1, email="direct-then-drop@example.com", nickname="测试员")
    future = datetime.now(timezone.utc) + timedelta(days=30)
    direct_coupon = ShopCoupon(
        name="直接兑换券",
        code="DIRECT-ONLY-1",
        discount_amount=Decimal("5.00"),
        min_spend=Decimal("15.00"),
        is_assigned=False,
        expires_at=future,
    )
    drop_coupon = ShopCoupon(
        name="掉落券",
        code="DROP-ONLY-1",
        discount_amount=Decimal("5.00"),
        min_spend=Decimal("15.00"),
        is_assigned=False,
        expires_at=future,
    )
    test_db.add_all([user, direct_coupon, drop_coupon])
    test_db.commit()
    headers = _login_user(test_db, user, client)

    redeemed = client.post(
        "/api/v1/user/coupons/redeem",
        json={"code": direct_coupon.code},
        headers=headers,
    )
    assert redeemed.json()["success"] is True

    claimed = client.post(
        "/api/v1/user/coupons/claim-drop",
        json={"claim_token": _drop_token()},
        headers=headers,
    )
    assert claimed.json()["success"] is True
    assert claimed.json()["coupon"]["code"] == drop_coupon.code


def test_coupon_drop_status_and_dynamic_probability(client: TestClient, test_db):
    from app.models import SystemSetting
    now = datetime.now(timezone.utc)

    # 1. Initially empty stock
    res = client.get("/api/v1/user/coupons/drop-status")
    assert res.status_code == 200
    data = res.json()
    assert data["enabled"] is True
    assert data["has_stock"] is False
    assert data["remaining_stock"] == 0
    assert data["probability"] == 0

    # 2. Add 2 coupons (scarcity mode < 5)
    c1 = ShopCoupon(name="测试券1", code="code1", discount_amount=Decimal("5.00"), min_spend=Decimal("15.00"), expires_at=now + timedelta(days=5))
    c2 = ShopCoupon(name="测试券2", code="code2", discount_amount=Decimal("5.00"), min_spend=Decimal("15.00"), expires_at=now + timedelta(days=5))
    test_db.add_all([c1, c2])
    test_db.commit()

    res2 = client.get("/api/v1/user/coupons/drop-status")
    assert res2.status_code == 200
    data2 = res2.json()
    assert data2["has_stock"] is True
    assert data2["remaining_stock"] == 2
    # Dynamic scaling throttles probability down to <= 5%
    assert data2["probability"] <= 5

    # 3. Disable drop feature via setting
    test_db.add(SystemSetting(key="coupon_drop_enabled", value="false"))
    test_db.commit()

    res3 = client.get("/api/v1/user/coupons/drop-status")
    assert res3.status_code == 200
    assert res3.json()["enabled"] is False


def test_admin_coupon_management(client: TestClient, test_db):
    from app.security import require_admin
    app.dependency_overrides[require_admin] = lambda: None
    try:
        # 1. Query stats
        res = client.get("/api/v1/admin/coupons/stats")
        assert res.status_code == 200
        stats = res.json()
        assert "total_coupons" in stats
        assert "drop_probability" in stats

        # 2. Update settings
        res_patch = client.patch(
            "/api/v1/admin/coupons/settings",
            json={"drop_probability": 35, "drop_enabled": True, "dynamic_drop": False},
        )
        assert res_patch.status_code == 200
        assert res_patch.json()["drop_probability"] == 35
        assert res_patch.json()["dynamic_drop"] is False

        # 3. Batch import coupons. Shop binding is mandatory so coupons
        # cannot silently fall into a site-wide/default storefront pool.
        import_payload = {
            "name": "满15减5元专享立减券",
            "discount_amount": 5.0,
            "min_spend": 15.0,
            "shop_name": "测试店铺",
            "shop_url": "https://example.com/test-shop",
            "codes_text": "IMPORT1001\nIMPORT1002\nIMPORT1003,IMPORT1001",  # Contains duplicate
        }
        res_import = client.post("/api/v1/admin/coupons/import", json=import_payload)
        assert res_import.status_code == 200
        import_data = res_import.json()
        assert import_data["success"] is True
        assert import_data["imported_count"] == 3
        assert import_data["skipped_count"] == 1

        # 4. List coupons
        res_list = client.get("/api/v1/admin/coupons?status=unassigned")
        assert res_list.status_code == 200
        list_data = res_list.json()
        assert list_data["total"] >= 3
        first_id = list_data["items"][0]["id"]

        # 5. Delete coupon
        res_del = client.delete(f"/api/v1/admin/coupons/{first_id}")
        assert res_del.status_code == 200
        assert res_del.json()["ok"] is True

        # 6. Create campaign & list campaigns
        camp_payload = {
            "campaign_code": "RADAR999",
            "title": "测试活动口令",
            "shop_url": "https://wzyp.cn/shop/pricememo",
            "max_per_user": 1,
            "total_quota": 50,
        }
        res_camp = client.post("/api/v1/admin/coupons/campaigns", json=camp_payload)
        assert res_camp.status_code == 200
        camp_id = res_camp.json()["id"]

        res_camps = client.get("/api/v1/admin/coupons/campaigns")
        assert res_camps.status_code == 200
        assert any(c["campaign_code"] == "RADAR999" for c in res_camps.json())

        # Delete campaign
        res_del_camp = client.delete(f"/api/v1/admin/coupons/campaigns/{camp_id}")
        assert res_del_camp.status_code == 200
        assert res_del_camp.json()["ok"] is True
    finally:
        app.dependency_overrides.pop(require_admin, None)


def test_redeem_campaign_fallback_and_independent_campaign_quotas(client: TestClient, test_db):
    user = User(id=1, email="user@example.com", nickname="测试员")
    test_db.add(user)

    future = datetime.now(timezone.utc) + timedelta(days=30)
    # Campaign with coupon_batch_id = 1, but only batch 0 coupons exist in DB
    campaign1 = CouponCampaign(
        id=1,
        campaign_code="PRIICEMEMO666",
        title="测试活动1",
        coupon_batch_id=1,
        max_per_user=1,
        total_quota=50,
        claimed_count=0,
        is_active=True,
        expires_at=future,
    )
    campaign2 = CouponCampaign(
        id=2,
        campaign_code="COMMUNITY888",
        title="测试活动2",
        coupon_batch_id=0,
        max_per_user=1,
        total_quota=50,
        claimed_count=0,
        is_active=True,
        expires_at=future,
    )
    # Two general coupons in batch 0
    coupon1 = ShopCoupon(
        id=101,
        coupon_batch_id=0,
        name="通用立减券1",
        code="GEN_CODE_1",
        discount_amount=Decimal("5.00"),
        min_spend=Decimal("15.00"),
        shop_name="彩头AI",
        shop_url="https://wzyp.cn/shop/pricememo",
        is_assigned=False,
        expires_at=future,
    )
    coupon2 = ShopCoupon(
        id=102,
        coupon_batch_id=0,
        name="通用立减券2",
        code="GEN_CODE_2",
        discount_amount=Decimal("5.00"),
        min_spend=Decimal("15.00"),
        shop_name="彩头AI",
        shop_url="https://wzyp.cn/shop/pricememo",
        is_assigned=False,
        expires_at=future,
    )
    test_db.add_all([campaign1, campaign2, coupon1, coupon2])
    test_db.commit()

    headers = _login_user(test_db, user, client)

    # 1. Redeem campaign 1 (batch_id 1 falls back to batch 0)
    res1 = client.post("/api/v1/user/coupons/redeem", json={"code": "PRIICEMEMO666"}, headers=headers)
    assert res1.status_code == 200
    assert res1.json()["success"] is True
    assert res1.json()["coupon"]["code"] == "GEN_CODE_1"
    assert res1.json()["coupon"]["campaign_id"] == 1

    # 2. Campaign 1 cannot be redeemed again by same user
    res1_again = client.post("/api/v1/user/coupons/redeem", json={"code": "PRIICEMEMO666"}, headers=headers)
    assert res1_again.status_code == 200
    assert res1_again.json()["success"] is False
    assert "限领 1 张" in res1_again.json()["message"]

    # 3. User CAN still redeem Campaign 2 independently!
    res2 = client.post("/api/v1/user/coupons/redeem", json={"code": "COMMUNITY888"}, headers=headers)
    assert res2.status_code == 200
    assert res2.json()["success"] is True
    assert res2.json()["coupon"]["code"] == "GEN_CODE_2"
    assert res2.json()["coupon"]["campaign_id"] == 2


def test_record_coupon_drop_trigger_and_stats(client: TestClient, test_db):
    from app.models import SystemSetting, UserActionLog
    from app.routers.admin import _get_coupon_stats

    # 0. Empty pool must not pollute trigger logs or inflate drop_trigger_count.
    res_empty = client.post(
        "/api/v1/user/coupons/record-drop-trigger",
        json={"page": "/products/claude-3-5-sonnet", "extra_data": {"platform": "web"}},
    )
    assert res_empty.status_code == 200
    assert res_empty.json()["eligible"] is False
    assert test_db.query(UserActionLog).filter_by(action_type="coupon_drop_trigger").count() == 0
    assert _get_coupon_stats(test_db).drop_trigger_count == 0

    # Reset rate limiter and seed deterministic 100% coupon pool for real trigger checks.
    from app.models import ReportRateLimit
    test_db.query(ReportRateLimit).delete()
    now = datetime.now(timezone.utc)
    test_db.add_all([
        SystemSetting(key="coupon_drop_probability", value="100"),
        SystemSetting(key="coupon_dynamic_drop", value="false"),
        ShopCoupon(
            name="测试券",
            code="TRIG-001",
            discount_amount=Decimal("5.00"),
            min_spend=Decimal("15.00"),
            expires_at=now + timedelta(days=10),
        ),
    ])
    test_db.commit()

    # 1. Anonymous visitor triggers drop
    res_anon = client.post(
        "/api/v1/user/coupons/record-drop-trigger",
        json={"page": "/products/claude-3-5-sonnet", "extra_data": {"platform": "web"}},
    )
    assert res_anon.status_code == 200
    assert res_anon.json()["success"] is True
    assert res_anon.json()["eligible"] is True
    assert res_anon.json()["claim_token"]

    # 2. Logged-in user triggers drop
    user = User(id=99, email="coupon_tester@example.com", nickname="彩蛋测试员")
    test_db.add(user)
    test_db.commit()
    headers = _login_user(test_db, user, client)

    res_user = client.post(
        "/api/v1/user/coupons/record-drop-trigger",
        json={"page": "/compare/chatgpt-vs-claude"},
        headers=headers,
    )
    assert res_user.status_code == 200
    assert res_user.json()["success"] is True
    assert res_user.json()["eligible"] is True
    assert res_user.json()["claim_token"]

    # 3. Verify UserActionLogs only record real eligible triggers
    logs = test_db.query(UserActionLog).filter_by(action_type="coupon_drop_trigger").all()
    assert len(logs) == 2
    assert any(l.user_id is None and l.page == "/products/claude-3-5-sonnet" for l in logs)
    assert any(l.user_id == 99 and l.page == "/compare/chatgpt-vs-claude" for l in logs)

    # 4. Verify stats reflects drop_trigger_count == 2
    stats = _get_coupon_stats(test_db)
    assert stats.drop_trigger_count == 2


def test_expired_unassigned_coupons_do_not_trigger_drop(client: TestClient, test_db):
    from app.routers.admin import _get_coupon_stats
    now = datetime.now(timezone.utc)

    # Only expired unassigned coupons in db
    expired_coupon = ShopCoupon(
        name="已过期测试券",
        code="EXPIRED_CODE_1",
        discount_amount=Decimal("5.00"),
        min_spend=Decimal("15.00"),
        is_assigned=False,
        is_used=False,
        expires_at=now - timedelta(hours=2),
    )
    test_db.add(expired_coupon)
    test_db.commit()

    # 1. Drop status reports 0 stock, no stock, 0 probability
    status_res = client.get("/api/v1/user/coupons/drop-status")
    assert status_res.status_code == 200
    status_data = status_res.json()
    assert status_data["has_stock"] is False
    assert status_data["remaining_stock"] == 0
    assert status_data["probability"] == 0

    # 2. Triggering drop returns ineligible and no claim token
    trigger_res = client.post(
        "/api/v1/user/coupons/record-drop-trigger",
        json={"page": "/compare/chatgpt-vs-claude"},
    )
    assert trigger_res.status_code == 200
    trigger_data = trigger_res.json()
    assert trigger_data["eligible"] is False
    assert trigger_data["claim_token"] == ""

    # 3. Admin stats accurately shows droppable inventory == 0 and expired unassigned == 1
    stats = _get_coupon_stats(test_db)
    assert stats.unassigned_coupons == 0
    assert stats.expired_unassigned_coupons == 1


def test_admin_coupons_filter_and_cleanup_expired(client: TestClient, test_db):
    from app.routers.admin import admin_cleanup_expired_coupons, admin_list_coupons
    now = datetime.now(timezone.utc)

    valid_c = ShopCoupon(
        name="有效券",
        code="VALID_1",
        discount_amount=Decimal("5.00"),
        min_spend=Decimal("15.00"),
        is_assigned=False,
        is_used=False,
        expires_at=now + timedelta(days=5),
    )
    expired_c1 = ShopCoupon(
        name="过期券1",
        code="EXP_1",
        discount_amount=Decimal("5.00"),
        min_spend=Decimal("15.00"),
        is_assigned=False,
        is_used=False,
        expires_at=now - timedelta(days=1),
    )
    expired_c2 = ShopCoupon(
        name="过期券2",
        code="EXP_2",
        discount_amount=Decimal("5.00"),
        min_spend=Decimal("15.00"),
        is_assigned=False,
        is_used=False,
        expires_at=now - timedelta(days=2),
    )
    assigned_c = ShopCoupon(
        name="已领入卡包券",
        code="ASSIGNED_1",
        discount_amount=Decimal("5.00"),
        min_spend=Decimal("15.00"),
        is_assigned=True,
        is_used=False,
        expires_at=now - timedelta(days=1),  # user's expired wallet coupon
    )
    test_db.add_all([valid_c, expired_c1, expired_c2, assigned_c])
    test_db.commit()

    # Query unassigned: strictly only the valid unexpired coupon
    unassigned_page = admin_list_coupons(status="unassigned", db=test_db)
    assert unassigned_page.total == 1
    assert unassigned_page.items[0].code == "VALID_1"

    # Query expired: strictly the 2 expired unassigned coupons
    expired_page = admin_list_coupons(status="expired", db=test_db)
    assert expired_page.total == 2
    codes = {item.code for item in expired_page.items}
    assert codes == {"EXP_1", "EXP_2"}

    # Cleanup expired: batch removes the 2 expired unassigned coupons
    res = admin_cleanup_expired_coupons(db=test_db)
    assert res.deleted_count == 2

    # Remaining in DB: valid coupon + user's assigned coupon (protected!)
    remaining = test_db.query(ShopCoupon).all()
    remaining_codes = {c.code for c in remaining}
    assert remaining_codes == {"VALID_1", "ASSIGNED_1"}


def test_privacy_cleanup_purges_expired_unassigned_coupons(test_db):
    from app.services.privacy import cleanup_privacy_data
    now = datetime.now(timezone.utc)

    valid_c = ShopCoupon(
        name="有效券",
        code="PRIVACY_VALID",
        discount_amount=Decimal("5.00"),
        min_spend=Decimal("15.00"),
        is_assigned=False,
        is_used=False,
        expires_at=now + timedelta(days=2),
    )
    expired_c = ShopCoupon(
        name="过期券",
        code="PRIVACY_EXP",
        discount_amount=Decimal("5.00"),
        min_spend=Decimal("15.00"),
        is_assigned=False,
        is_used=False,
        expires_at=now - timedelta(days=1),
    )
    assigned_c = ShopCoupon(
        name="用户券",
        code="PRIVACY_ASSIGNED",
        discount_amount=Decimal("5.00"),
        min_spend=Decimal("15.00"),
        is_assigned=True,
        is_used=False,
        expires_at=now - timedelta(days=1),
    )
    test_db.add_all([valid_c, expired_c, assigned_c])
    test_db.commit()

    stats = cleanup_privacy_data(test_db)
    assert stats["expired_unassigned_coupons"] == 1

    remaining = test_db.query(ShopCoupon).all()
    remaining_codes = {c.code for c in remaining}
    assert remaining_codes == {"PRIVACY_VALID", "PRIVACY_ASSIGNED"}


def test_admin_import_account_rewards_without_shop_and_preserve_punctuation(client: TestClient, test_db):
    from app.security import require_admin

    app.dependency_overrides[require_admin] = lambda: None
    try:
        long_acct_1 = "34si_demo_user@example.com----Pass,With;Semi1234----ABCDEFGHIJKLMNOPQRSTUVWXYZ234567"
        long_acct_2 = "40f_demo_user2@example.com----AnotherPass987654----BCDEFGHIJKLMNOPQRSTUVWXYZ234567A"
        assert len(long_acct_1) > 80

        res = client.post(
            "/api/v1/admin/coupons/import",
            json={
                "reward_type": "account",
                "name": "OpenAI 日抛成品号PLUS已接码",
                "discount_amount": 0,
                "min_spend": 0,
                "shop_name": "",
                "shop_url": "",
                "usage_note": "格式为：账号----密码----2fa",
                "allow_lucky_drop": True,
                "codes_text": f"{long_acct_1}\n{long_acct_2}\n{long_acct_1}",
            },
        )
        assert res.status_code == 200
        body = res.json()
        assert body["success"] is True
        assert body["imported_count"] == 2
        assert body["skipped_count"] == 1

        saved = test_db.query(ShopCoupon).filter_by(reward_type="account").all()
        assert len(saved) == 2
        codes = {c.code for c in saved}
        assert codes == {long_acct_1, long_acct_2}
        for c in saved:
            assert c.shop_id is None
            assert c.shop_name == ""
            assert c.shop_url == ""
            assert c.usage_note == "格式为：账号----密码----2fa"
            assert c.allow_lucky_drop is True
            assert c.discount_amount == Decimal("0.00")

        # Shop coupons must still require a shop binding and positive discount_amount.
        bad_coupon = client.post(
            "/api/v1/admin/coupons/import",
            json={
                "reward_type": "coupon",
                "name": "无店铺测试券",
                "discount_amount": 5,
                "min_spend": 15,
                "codes_text": "NOSHOP-1",
            },
        )
        assert bad_coupon.status_code == 400

        zero_discount_coupon = client.post(
            "/api/v1/admin/coupons/import",
            json={
                "reward_type": "coupon",
                "name": "零面额券",
                "discount_amount": 0,
                "min_spend": 0,
                "shop_url": "https://wzyp.cn/shop/pricememo",
                "codes_text": "ZERO-1",
            },
        )
        assert zero_discount_coupon.status_code == 422

        # Filter admin list by reward_type
        only_accounts = client.get("/api/v1/admin/coupons?reward_type=account")
        assert only_accounts.status_code == 200
        assert only_accounts.json()["total"] == 2
        assert only_accounts.json()["items"][0]["reward_type"] == "account"
    finally:
        app.dependency_overrides.pop(require_admin, None)


def test_account_drop_requires_login_and_5min_registration_and_redacts_logs(client: TestClient, test_db):
    from app.models import SystemSetting, UserActionLog

    now = datetime.now(timezone.utc)
    secret_account = "plus_drop_user@example.com----SuperSecretPass99----ABCDEFGHIJKLMNOPQRSTUVWXYZ234567"
    test_db.add_all([
        SystemSetting(key="coupon_drop_probability", value="100"),
        SystemSetting(key="coupon_dynamic_drop", value="false"),
        SystemSetting(key="coupon_account_drop_share", value="100"),
        SystemSetting(key="coupon_account_daily_drop_limit", value="3"),
        SystemSetting(key="coupon_account_min_register_minutes", value="5"),
        ShopCoupon(
            reward_type="account",
            name="OpenAI 日抛成品号PLUS已接码",
            code=secret_account,
            usage_note="格式为：账号----密码----2fa",
            allow_lucky_drop=True,
            discount_amount=Decimal("0.00"),
            min_spend=Decimal("0.00"),
            shop_name="",
            shop_url="",
            expires_at=now + timedelta(days=30),
        ),
    ])
    test_db.commit()

    # 1. Anonymous visitor cannot trigger account-only pool.
    st_anon = client.get("/api/v1/user/coupons/drop-status").json()
    assert st_anon["has_stock"] is False
    assert st_anon["has_account_stock"] is True
    assert st_anon["eligible_for_account"] is False
    assert st_anon["probability"] == 0

    trig_anon = client.post("/api/v1/user/coupons/record-drop-trigger", json={"page": "/products"}).json()
    assert trig_anon["eligible"] is False
    assert trig_anon["claim_token"] == ""

    # 2. Newly registered user (< 5 minutes old) cannot trigger or claim.
    new_user = User(
        id=10,
        email="fresh@example.com",
        nickname="新号",
        created_at=now - timedelta(minutes=2),
    )
    test_db.add(new_user)
    test_db.commit()
    fresh_headers = _login_user(test_db, new_user, client)

    st_fresh = client.get("/api/v1/user/coupons/drop-status", headers=fresh_headers).json()
    assert st_fresh["has_stock"] is False
    assert st_fresh["eligible_for_account"] is False
    trig_fresh = client.post(
        "/api/v1/user/coupons/record-drop-trigger",
        json={"page": "/products"},
        headers=fresh_headers,
    ).json()
    assert trig_fresh["eligible"] is False

    # Even with a forged allow_account=True token, claim-drop rejects underage account.
    forged = _encode_drop_claim_token(issued_at=now, user_id=new_user.id, allow_account=True)
    claim_fresh = client.post(
        "/api/v1/user/coupons/claim-drop",
        json={"claim_token": forged},
        headers=fresh_headers,
    ).json()
    assert claim_fresh["success"] is False
    assert "5 分钟" in claim_fresh["message"]

    # 3. Mature user (>= 5 minutes old) triggers and claims the account cleanly.
    mature_user = User(
        id=11,
        email="veteran@example.com",
        nickname="老用户",
        created_at=now - timedelta(minutes=10),
    )
    test_db.add(mature_user)
    test_db.commit()
    mature_headers = _login_user(test_db, mature_user, client)

    st_mature = client.get("/api/v1/user/coupons/drop-status", headers=mature_headers).json()
    assert st_mature["has_stock"] is True
    assert st_mature["eligible_for_account"] is True
    assert st_mature["probability"] == 100

    trig_mature = client.post(
        "/api/v1/user/coupons/record-drop-trigger",
        json={"page": "/products"},
        headers=mature_headers,
    ).json()
    assert trig_mature["eligible"] is True
    token = trig_mature["claim_token"]

    # Token cannot be transferred to another user.
    other_mature = User(
        id=12,
        email="other@example.com",
        nickname="他人",
        created_at=now - timedelta(hours=1),
    )
    test_db.add(other_mature)
    test_db.commit()
    other_headers = _login_user(test_db, other_mature, client)
    stolen_claim = client.post(
        "/api/v1/user/coupons/claim-drop",
        json={"claim_token": token},
        headers=other_headers,
    ).json()
    assert stolen_claim["success"] is False
    assert "不匹配" in stolen_claim["message"]

    # Original user claims successfully.
    claim_ok = client.post(
        "/api/v1/user/coupons/claim-drop",
        json={"claim_token": token},
        headers=mature_headers,
    ).json()
    assert claim_ok["success"] is True
    assert claim_ok["coupon"]["reward_type"] == "account"
    assert claim_ok["coupon"]["code"] == secret_account
    assert claim_ok["coupon"]["usage_note"] == "格式为：账号----密码----2fa"

    # Activity logs must NOT store the raw account secret.
    logs = test_db.query(UserActionLog).filter(UserActionLog.user_id == mature_user.id).all()
    for log in logs:
        assert secret_account not in str(log.extra_data)


def test_mixed_pool_share_and_allow_lucky_drop_and_ip_cooldown(client: TestClient, test_db):
    from app.models import SystemSetting

    now = datetime.now(timezone.utc)
    u1 = User(id=21, email="mix1@example.com", nickname="混池1", created_at=now - timedelta(hours=2))
    u2 = User(id=22, email="mix2@example.com", nickname="混池2", created_at=now - timedelta(hours=2))
    test_db.add_all([
        u1,
        u2,
        SystemSetting(key="coupon_drop_probability", value="100"),
        SystemSetting(key="coupon_dynamic_drop", value="false"),
        SystemSetting(key="coupon_account_drop_share", value="100"),
        SystemSetting(key="coupon_account_daily_drop_limit", value="5"),
        # Older coupon id (would be picked first under old FIFO bug!)
        ShopCoupon(
            id=1,
            reward_type="coupon",
            name="普通满减券",
            code="COUPON-OLD-1",
            discount_amount=Decimal("5.00"),
            min_spend=Decimal("15.00"),
            shop_name="彩头AI",
            shop_url="https://wzyp.cn/shop/pricememo",
            allow_lucky_drop=True,
            expires_at=now + timedelta(days=30),
        ),
        # Non-droppable account reserved for campaigns only
        ShopCoupon(
            id=2,
            reward_type="account",
            name="口令专用成品号",
            code="CAMPAIGN-ONLY-ACCT----PASS----SECRET2FA12345678901234567890",
            allow_lucky_drop=False,
            discount_amount=Decimal("0.00"),
            min_spend=Decimal("0.00"),
            expires_at=now + timedelta(days=30),
        ),
        # Droppable account with higher id than coupon
        ShopCoupon(
            id=3,
            reward_type="account",
            name="彩蛋成品号1",
            code="DROP-ACCT-1----PASS1111----ABCDEFGHIJKLMNOPQRSTUVWXYZ234567",
            allow_lucky_drop=True,
            discount_amount=Decimal("0.00"),
            min_spend=Decimal("0.00"),
            expires_at=now + timedelta(days=30),
        ),
        ShopCoupon(
            id=4,
            reward_type="account",
            name="彩蛋成品号2",
            code="DROP-ACCT-2----PASS2222----BCDEFGHIJKLMNOPQRSTUVWXYZ234567A",
            allow_lucky_drop=True,
            discount_amount=Decimal("0.00"),
            min_spend=Decimal("0.00"),
            expires_at=now + timedelta(days=30),
        ),
    ])
    test_db.commit()

    # With share=100, u1 receives account id=3 (NOT FIFO coupon id=1, and NOT campaign-only id=2).
    h1 = _login_user(test_db, u1, client)
    t1 = client.post("/api/v1/user/coupons/record-drop-trigger", json={"page": "/products"}, headers=h1).json()["claim_token"]
    c1 = client.post("/api/v1/user/coupons/claim-drop", json={"claim_token": t1}, headers=h1).json()
    assert c1["success"] is True
    assert c1["coupon"]["id"] == 3
    assert c1["coupon"]["reward_type"] == "account"

    # Second user from SAME IP is blocked from winning another account during cooldown,
    # so they gracefully fall back to the available shop coupon instead.
    h2 = _login_user(test_db, u2, client)
    st2 = client.get("/api/v1/user/coupons/drop-status", headers=h2).json()
    assert st2["eligible_for_account"] is False
    assert st2["has_stock"] is True
    t2 = client.post("/api/v1/user/coupons/record-drop-trigger", json={"page": "/products"}, headers=h2).json()["claim_token"]
    c2 = client.post("/api/v1/user/coupons/claim-drop", json={"claim_token": t2}, headers=h2).json()
    assert c2["success"] is True
    assert c2["coupon"]["id"] == 1
    assert c2["coupon"]["reward_type"] == "coupon"


def test_campaign_isolates_account_rewards_from_coupon_campaigns(client: TestClient, test_db):
    from app.models import Shop
    from app.security import require_admin

    now = datetime.now(timezone.utc)
    shop = Shop(id=202, token="pricememo", name="彩头AI", source_url="https://wzyp.cn/shop/pricememo")
    u1 = User(id=31, email="camp1@example.com", nickname="口令1", created_at=now - timedelta(hours=1))
    # Only an account reward exists (even bound to shop 202), plus a separate batch-77 standalone account.
    acct_same_shop = ShopCoupon(
        reward_type="account",
        coupon_batch_id=0,
        name="同店成品号",
        code="SAME-SHOP-ACCT----PASS----ABCDEFGHIJKLMNOPQRSTUVWXYZ234567",
        shop_id=202,
        shop_name="彩头AI",
        shop_url="https://wzyp.cn/shop/pricememo",
        allow_lucky_drop=False,
        discount_amount=Decimal("0.00"),
        min_spend=Decimal("0.00"),
        expires_at=now + timedelta(days=30),
    )
    acct_batch_77 = ShopCoupon(
        reward_type="account",
        coupon_batch_id=77,
        name="专属活动成品号",
        code="BATCH77-ACCT----PASS----BCDEFGHIJKLMNOPQRSTUVWXYZ234567A",
        allow_lucky_drop=False,
        discount_amount=Decimal("0.00"),
        min_spend=Decimal("0.00"),
        expires_at=now + timedelta(days=30),
    )
    test_db.add_all([shop, u1, acct_same_shop, acct_batch_77])
    test_db.commit()

    app.dependency_overrides[require_admin] = lambda: None
    try:
        # 1. Coupon campaign for shop 202 must NEVER dispense acct_same_shop.
        res_c = client.post(
            "/api/v1/admin/coupons/campaigns",
            json={
                "campaign_code": "SHOPCOUPON",
                "title": "普通满减口令",
                "reward_type": "coupon",
                "shop_id": 202,
            },
        )
        assert res_c.status_code == 200

        # 2. Standalone account campaign (no shop!) bound strictly to batch 77.
        res_a = client.post(
            "/api/v1/admin/coupons/campaigns",
            json={
                "campaign_code": "PLUSGIFT77",
                "title": "成品号福利口令",
                "reward_type": "account",
                "coupon_batch_id": 77,
            },
        )
        assert res_a.status_code == 200
        assert res_a.json()["reward_type"] == "account"
        assert res_a.json()["shop_id"] is None
    finally:
        app.dependency_overrides.pop(require_admin, None)

    headers = _login_user(test_db, u1, client)
    redeem_coupon_camp = client.post(
        "/api/v1/user/coupons/redeem",
        json={"code": "SHOPCOUPON"},
        headers=headers,
    ).json()
    assert redeem_coupon_camp["success"] is False

    redeem_acct_camp = client.post(
        "/api/v1/user/coupons/redeem",
        json={"code": "PLUSGIFT77"},
        headers=headers,
    ).json()
    assert redeem_acct_camp["success"] is True
    assert redeem_acct_camp["coupon"]["code"] == acct_batch_77.code

    # Batch 77 is now empty; a second user must NOT fall back to batch 0 acct_same_shop!
    u2 = User(id=32, email="camp2@example.com", nickname="口令2", created_at=now - timedelta(hours=1))
    test_db.add(u2)
    test_db.commit()
    h2 = _login_user(test_db, u2, client)
    redeem_acct_2 = client.post(
        "/api/v1/user/coupons/redeem",
        json={"code": "PLUSGIFT77"},
        headers=h2,
    ).json()
    assert redeem_acct_2["success"] is False
    assert "库存不足" in redeem_acct_2["message"]

    # 3. Standalone account campaign (batch 0, no shop binding) must NEVER draw shop-bound acct_same_shop!
    app.dependency_overrides[require_admin] = lambda: None
    try:
        res_standalone = client.post(
            "/api/v1/admin/coupons/campaigns",
            json={
                "campaign_code": "STANDALONE0",
                "title": "无店绑定通用成品号口令",
                "reward_type": "account",
                "coupon_batch_id": 0,
            },
        )
        assert res_standalone.status_code == 200
    finally:
        app.dependency_overrides.pop(require_admin, None)

    redeem_standalone_empty = client.post(
        "/api/v1/user/coupons/redeem",
        json={"code": "STANDALONE0"},
        headers=h2,
    ).json()
    assert redeem_standalone_empty["success"] is False
    assert "库存不足" in redeem_standalone_empty["message"]
    # Verify shop-bound acct_same_shop was NOT touched
    assert test_db.get(ShopCoupon, acct_same_shop.id).is_assigned is False


def test_drop_status_and_trigger_respect_daily_global_limit(client: TestClient, test_db):
    from app.models import SystemSetting

    now = datetime.now(timezone.utc)
    u1 = User(id=41, email="lim1@example.com", nickname="限额1", created_at=now - timedelta(hours=1))
    u2 = User(id=42, email="lim2@example.com", nickname="限额2", created_at=now - timedelta(hours=1))
    test_db.add_all([
        u1,
        u2,
        SystemSetting(key="coupon_drop_probability", value="100"),
        SystemSetting(key="coupon_dynamic_drop", value="false"),
        SystemSetting(key="coupon_daily_drop_limit", value="1"),
        ShopCoupon(name="券1", code="LIM-1", discount_amount=Decimal("5.00"), min_spend=Decimal("15.00"), expires_at=now + timedelta(days=5)),
        ShopCoupon(name="券2", code="LIM-2", discount_amount=Decimal("5.00"), min_spend=Decimal("15.00"), expires_at=now + timedelta(days=5)),
    ])
    test_db.commit()

    h1 = _login_user(test_db, u1, client)
    t1 = client.post("/api/v1/user/coupons/record-drop-trigger", json={"page": "/products"}, headers=h1).json()["claim_token"]
    assert client.post("/api/v1/user/coupons/claim-drop", json={"claim_token": t1}, headers=h1).json()["success"] is True

    # Global daily limit (1) is now hit: drop-status and trigger stay quiet (no fake win).
    h2 = _login_user(test_db, u2, client)
    st2 = client.get("/api/v1/user/coupons/drop-status", headers=h2).json()
    assert st2["has_stock"] is False
    assert st2["probability"] == 0
    trig2 = client.post("/api/v1/user/coupons/record-drop-trigger", json={"page": "/products"}, headers=h2).json()
    assert trig2["eligible"] is False


def test_review_hardening_boundaries_for_account_rewards(client: TestClient, test_db):
    from app.models import SystemSetting
    from app.security import require_admin

    now = datetime.now(timezone.utc)
    app.dependency_overrides[require_admin] = lambda: None
    try:
        # 1. Multibyte code > 1500 UTF-8 bytes must be rejected before PG unique B-tree commit.
        multibyte_code = "中" * 501  # 501 chars (< 1000), 1503 UTF-8 bytes (> 1500)
        res_bytes = client.post(
            "/api/v1/admin/coupons/import",
            json={
                "reward_type": "account",
                "name": "超字节测试",
                "discount_amount": 0,
                "min_spend": 0,
                "codes_text": multibyte_code,
            },
        )
        assert res_bytes.status_code == 400
        assert "1500" in res_bytes.json()["detail"]

        # 2. Account import or campaign with an explicit but unresolvable shop binding must be rejected.
        res_bad_import_shop = client.post(
            "/api/v1/admin/coupons/import",
            json={
                "reward_type": "account",
                "name": "不存在店铺ID的成品号导入",
                "discount_amount": 0,
                "min_spend": 0,
                "shop_id": 999999,
                "codes_text": "BAD-SHOP-IMPORT----PASS----ABCDEFGHIJKLMNOPQRSTUVWXYZ234567",
            },
        )
        assert res_bad_import_shop.status_code == 400

        res_bad_shop_id = client.post(
            "/api/v1/admin/coupons/campaigns",
            json={
                "campaign_code": "GHOSTSHOP1",
                "title": "不存在店铺ID的成品号口令",
                "reward_type": "account",
                "shop_id": 999999,
            },
        )
        assert res_bad_shop_id.status_code == 400

        res_bad_shop_name = client.post(
            "/api/v1/admin/coupons/campaigns",
            json={
                "campaign_code": "GHOSTSHOP2",
                "title": "仅未知店名的成品号口令",
                "reward_type": "account",
                "shop_name": "不存在的外部店",
            },
        )
        assert res_bad_shop_name.status_code == 400

        # 3. Cooldown days above schema/retention bound (> 90) must be rejected.
        res_bad_cooldown = client.patch(
            "/api/v1/admin/coupons/settings",
            json={"account_cooldown_days": 91},
        )
        assert res_bad_cooldown.status_code == 422
    finally:
        app.dependency_overrides.pop(require_admin, None)

    # 4. Direct redemption of an account code must NOT block subsequent lucky-drop account eligibility.
    user = User(id=55, email="direct_acct@example.com", nickname="直兑用户", created_at=now - timedelta(hours=2))
    direct_acct = ShopCoupon(
        reward_type="account",
        name="直兑成品号",
        code="DIRECT-ACCT-CODE-1----PASS----ABCDEFGHIJKLMNOPQRSTUVWXYZ234567",
        allow_lucky_drop=False,
        discount_amount=Decimal("0.00"),
        min_spend=Decimal("0.00"),
        expires_at=now + timedelta(days=30),
    )
    drop_acct = ShopCoupon(
        reward_type="account",
        name="彩蛋成品号",
        code="DROP-ACCT-CODE-2----PASS----BCDEFGHIJKLMNOPQRSTUVWXYZ234567A",
        allow_lucky_drop=True,
        discount_amount=Decimal("0.00"),
        min_spend=Decimal("0.00"),
        expires_at=now + timedelta(days=30),
    )
    test_db.add_all([
        user,
        direct_acct,
        drop_acct,
        SystemSetting(key="coupon_drop_probability", value="100"),
        SystemSetting(key="coupon_dynamic_drop", value="false"),
        SystemSetting(key="coupon_account_drop_share", value="100"),
    ])
    test_db.commit()

    headers = _login_user(test_db, user, client)
    redeem_res = client.post(
        "/api/v1/user/coupons/redeem",
        json={"code": direct_acct.code},
        headers=headers,
    ).json()
    assert redeem_res["success"] is True

    st = client.get("/api/v1/user/coupons/drop-status", headers=headers).json()
    assert st["eligible_for_account"] is True
    assert st["has_stock"] is True
    trig = client.post("/api/v1/user/coupons/record-drop-trigger", json={"page": "/products"}, headers=headers).json()
    assert trig["eligible"] is True
    claim = client.post("/api/v1/user/coupons/claim-drop", json={"claim_token": trig["claim_token"]}, headers=headers).json()
    assert claim["success"] is True
    assert claim["coupon"]["code"] == drop_acct.code
