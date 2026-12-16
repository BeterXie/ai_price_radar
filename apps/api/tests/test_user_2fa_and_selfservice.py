from __future__ import annotations

import os
from datetime import datetime, timezone
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.config import get_settings
from app.database import Base, get_db
from app.main import app
from app.models import RelayStation, Shop, SourceIntake, User, UserTotpEntry
from app.services.auth import create_user_session, get_issued_session_token
from app.services.credential_crypto import decrypt_secret, encrypt_secret, is_encrypted_secret
from app.services.db_migration import ensure_user_2fa_and_selfservice


@pytest.fixture
def test_db(bot_encryption_key):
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
        yield test_db

    app.dependency_overrides[get_db] = override_get_db
    yield TestClient(app)
    app.dependency_overrides.clear()


def _login_as(client: TestClient, db, *, email: str, nickname: str = "tester") -> User:
    user = User(email=email, nickname=nickname)
    db.add(user)
    db.flush()
    session = create_user_session(db, user, ip_address="127.0.0.1", user_agent="pytest")
    token = get_issued_session_token(session)
    db.commit()
    client.cookies.set(get_settings().session_cookie_name, token)
    return user


def test_user_2fa_crud_encryption_and_sync(client: TestClient, test_db):
    owner = _login_as(client, test_db, email="owner@example.com")

    # Empty initially
    res = client.get("/api/v1/user/2fa")
    assert res.status_code == 200
    assert res.headers.get("cache-control") == "no-store"
    assert res.json() == {"items": [], "count": 0}

    # Create single 2FA entry (whitespace/lowercase/padding normalized)
    create_res = client.post(
        "/api/v1/user/2fa",
        json={
            "name": "OpenAI 主号",
            "issuer": "OpenAI",
            "secret": "jbsw y3dp-ehpk 3pxp====",
            "note": "主账号",
        },
    )
    assert create_res.status_code == 201
    created = create_res.json()
    assert created["name"] == "OpenAI 主号"
    assert created["secret"] == "JBSWY3DPEHPK3PXP"

    # Equivalent Base32 encoding with non-canonical trailing bits deduplicates cleanly
    equiv_a = client.post("/api/v1/user/2fa", json={"name": "Equiv A", "secret": "AAAAAAAAAA"})
    assert equiv_a.status_code == 201
    equiv_b = client.post("/api/v1/user/2fa", json={"name": "Equiv B", "secret": "AAAAAAAAAB"})
    assert equiv_b.status_code == 200
    assert equiv_b.json()["id"] == equiv_a.json()["id"]
    assert equiv_b.json()["secret"] == "AAAAAAAAAA"
    client.delete(f"/api/v1/user/2fa/{equiv_a.json()['id']}")

    # Stored encrypted at rest
    row = test_db.scalar(select(UserTotpEntry).where(UserTotpEntry.id == created["id"]))
    assert row is not None
    assert is_encrypted_secret(row.encrypted_secret)
    assert "JBSWY3DPEHPK3PXP" not in row.encrypted_secret
    assert decrypt_secret(row.encrypted_secret) == "JBSWY3DPEHPK3PXP"

    # Sync local cache entries: duplicate secret preserves server name, new secret added
    sync_res = client.post(
        "/api/v1/user/2fa/sync",
        json={
            "entries": [
                {"name": "旧本地名", "secret": "JBSWY3DPEHPK3PXP"},
                {"name": "Claude 备用", "secret": "MFRGGZDFMZTWQ2LK"},
            ]
        },
    )
    assert sync_res.status_code == 200
    body = sync_res.json()
    assert body["count"] == 2
    by_secret = {item["secret"]: item for item in body["items"]}
    assert by_secret["JBSWY3DPEHPK3PXP"]["name"] == "OpenAI 主号"
    assert by_secret["MFRGGZDFMZTWQ2LK"]["name"] == "Claude 备用"

    # Update name and reject secret collision
    patch_res = client.patch(
        f"/api/v1/user/2fa/{created['id']}",
        json={"name": "OpenAI Pro"},
    )
    assert patch_res.status_code == 200
    assert patch_res.json()["name"] == "OpenAI Pro"

    dup_res = client.patch(
        f"/api/v1/user/2fa/{created['id']}",
        json={"secret": "MFRGGZDFMZTWQ2LK"},
    )
    assert dup_res.status_code == 409

    # Another user cannot read, update, or delete owner's 2FA entries
    _login_as(client, test_db, email="other@example.com")
    assert client.get("/api/v1/user/2fa").json()["count"] == 0
    assert client.patch(f"/api/v1/user/2fa/{created['id']}", json={"name": "hijack"}).status_code == 404
    assert client.delete(f"/api/v1/user/2fa/{created['id']}").status_code == 404

    # Back to owner and delete
    session = create_user_session(test_db, owner, ip_address="127.0.0.1", user_agent="pytest")
    token = get_issued_session_token(session)
    test_db.commit()
    client.cookies.set(get_settings().session_cookie_name, token)
    del_res = client.delete(f"/api/v1/user/2fa/{created['id']}")
    assert del_res.status_code == 200
    assert client.get("/api/v1/user/2fa").json()["count"] == 1


def test_merchant_shop_selfservice_matches_email_and_updates_public_shop(client: TestClient, test_db):
    # Pre-existing shop and historical intake created before merchant registered
    shop = Shop(
        token="MERCHANT01",
        name="旧店铺名",
        source_url="https://pay.ldxp.cn/shop/MERCHANT01",
        platform="ldxp",
        status="active",
        is_visible=True,
    )
    intake = SourceIntake(
        source_type="ldxp",
        declared_platform="ldxp",
        detected_platform="ldxp",
        source_key="MERCHANT01",
        source_url="https://pay.ldxp.cn/shop/MERCHANT01",
        shop_name="旧店铺名",
        contact_email="Merchant@Example.com",
        origin="manual",
        status="published",
    )
    # Single-product intake should NOT allow editing whole shop
    goods_intake = SourceIntake(
        source_type="16688",
        declared_platform="16688",
        detected_platform="16688",
        source_key="https://www.16688.store/goods/G123",
        source_url="https://www.16688.store/goods/G123",
        shop_name="单品申请",
        contact_email="merchant@example.com",
        origin="manual",
        status="published",
    )
    # Rejected intake cannot be edited
    rejected_intake = SourceIntake(
        source_type="ldxp",
        declared_platform="ldxp",
        detected_platform="ldxp",
        source_key="REJECTED01",
        source_url="https://pay.ldxp.cn/shop/REJECTED01",
        shop_name="已驳回店",
        contact_email="merchant@example.com",
        origin="manual",
        status="rejected",
    )
    test_db.add_all([shop, intake, goods_intake, rejected_intake])
    test_db.commit()

    # Merchant later registers with matching verified email (different case)
    user = _login_as(client, test_db, email="merchant@example.com")

    res = client.get("/api/v1/user/shops")
    assert res.status_code == 200
    items = {item["intake_id"]: item for item in res.json()["items"]}
    assert intake.id in items
    assert items[intake.id]["shop_token"] == "MERCHANT01"
    assert items[intake.id]["can_edit"] is True
    assert items[goods_intake.id]["can_edit"] is False
    assert items[rejected_intake.id]["can_edit"] is False

    # Update shop name and public description
    patch_res = client.patch(
        f"/api/v1/user/shops/{intake.id}",
        json={"shop_name": "星辰 AI 专营店", "description": "主营 ChatGPT Plus / Claude Pro，24 小时自动发货。"},
    )
    assert patch_res.status_code == 200
    updated = patch_res.json()
    assert updated["shop_name"] == "星辰 AI 专营店"
    assert updated["description"] == "主营 ChatGPT Plus / Claude Pro，24 小时自动发货。"

    test_db.refresh(shop)
    test_db.refresh(intake)
    assert shop.name == "星辰 AI 专营店"
    assert shop.custom_name == "星辰 AI 专营店"
    assert shop.description == "主营 ChatGPT Plus / Claude Pro，24 小时自动发货。"
    assert intake.submitted_by == user.id

    # Public shop detail endpoint returns the updated description and name
    pub = client.get("/api/v1/shops/MERCHANT01")
    assert pub.status_code == 200
    assert pub.json()["name"] == "星辰 AI 专营店"
    assert pub.json()["description"] == "主营 ChatGPT Plus / Claude Pro，24 小时自动发货。"

    # Single-product and rejected intakes reject PATCH
    assert client.patch(f"/api/v1/user/shops/{goods_intake.id}", json={"description": "x"}).status_code == 400
    assert client.patch(f"/api/v1/user/shops/{rejected_intake.id}", json={"description": "x"}).status_code == 400

    # Other users cannot view or edit this merchant's shops
    _login_as(client, test_db, email="intruder@example.com")
    assert client.get("/api/v1/user/shops").json()["count"] == 0
    assert client.patch(f"/api/v1/user/shops/{intake.id}", json={"shop_name": "hijack"}).status_code == 404


def test_merchant_can_retry_after_publisher_releases_intake():
    url = os.getenv("TEST_POSTGRES_URL") or os.getenv("SITE_TEST_DATABASE_URL")
    if not url:
        pytest.skip("Requires two independent PostgreSQL transactions")

    schema = "shop_edit_" + uuid4().hex
    admin = create_engine(url)
    engine = create_engine(url, connect_args={"options": f"-csearch_path={schema} -cstatement_timeout=5000"})
    sqlstates = []

    @event.listens_for(engine, "handle_error")
    def record_contention(context):
        sqlstates.append(getattr(context.original_exception, "sqlstate", None))

    with admin.begin() as conn:
        conn.exec_driver_sql(f"CREATE SCHEMA {schema}")
    try:
        Base.metadata.create_all(engine)
        factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
        with factory() as db, factory() as publisher:
            client = TestClient(app)
            app.dependency_overrides[get_db] = lambda: db
            owner = _login_as(client, db, email="merchant@example.com")
            shop = Shop(token="dujiao-next-demo", source_url="https://demo.example/", platform="dujiao_next",
                        name="示例店", description="原简介", status="success")
            intake = SourceIntake(source_type="dujiao_next", detected_platform="dujiao_next",
                                  source_key=shop.source_url, source_url=shop.source_url,
                                  contact_email=owner.email, origin="manual", status="published",
                                  shop_description="原简介")
            db.add_all([shop, intake])
            db.commit()
            path = f"/api/v1/user/shops/{intake.id}"
            publisher.scalar(select(SourceIntake).where(SourceIntake.id == intake.id).with_for_update())
            response = client.patch(path, json={"description": "新简介"})
            assert response.status_code == 503
            assert sqlstates == ["55P03"]  # lock_timeout, not statement_timeout
            assert response.headers["Retry-After"] == "60"
            assert "稍后重试" in response.json()["detail"]
            publisher.rollback()
            db.refresh(shop)
            db.refresh(intake)
            assert shop.description == intake.shop_description == "原简介"
            assert intake.submitted_by is None
            response = client.patch(path, json={"description": "新简介"})
            assert response.status_code == 200
            assert response.json()["description"] == "新简介"
            db.refresh(shop)
            db.refresh(intake)
            assert shop.description == intake.shop_description == "新简介"
    finally:
        app.dependency_overrides.pop(get_db, None)
        engine.dispose()
        with admin.begin() as conn:
            conn.exec_driver_sql(f"DROP SCHEMA {schema} CASCADE")
        admin.dispose()


def test_relay_operator_selfservice_updates_key_and_profile_without_admin_fields(client: TestClient, test_db):
    station = RelayStation(
        name="旧中转站",
        url="https://relay.example.com",
        tagline="旧简介",
        description="旧描述",
        price_note="1:1",
        billing_note="按量计费",
        base_url="https://api.relay.example.com",
        encrypted_api_key=encrypt_secret("sk-old-secret-12345"),
        probe_protocol="openai",
        probe_model="gpt-4o-mini",
        monitor_enabled=True,
        monitor_revision=1,
        review_status="approved",
        is_enabled=True,
        is_sponsored=False,
        contact_email="RelayOwner@Example.com",
    )
    test_db.add(station)
    test_db.commit()

    user = _login_as(client, test_db, email="relayowner@example.com")

    res = client.get("/api/v1/user/relays")
    assert res.status_code == 200
    data = res.json()
    assert data["count"] == 1
    assert data["items"][0]["has_api_key"] is True
    assert "encrypted_api_key" not in data["items"][0]
    assert "sk-old-secret-12345" not in res.text

    # Admin-only fields must be rejected (extra="forbid")
    forbid_res = client.patch(
        f"/api/v1/user/relays/{station.id}",
        json={"is_sponsored": True},
    )
    assert forbid_res.status_code == 422

    # Changing landing URL is not allowed via self-service
    url_res = client.patch(
        f"/api/v1/user/relays/{station.id}",
        json={"url": "https://evil.example.com"},
    )
    assert url_res.status_code == 422

    # Explicit nulls on non-nullable fields are ignored safely instead of causing a 500
    null_res = client.patch(
        f"/api/v1/user/relays/{station.id}",
        json={"name": None, "description": None},
    )
    assert null_res.status_code == 200
    assert null_res.json()["name"] == "旧中转站"

    # Valid update of profile + API key rotates encrypted key & bumps monitor_revision
    patch_res = client.patch(
        f"/api/v1/user/relays/{station.id}",
        json={
            "name": "新中转站",
            "tagline": "直连高速稳定",
            "description": "支持 Claude / GPT-5 全系模型。",
            "price_note": "2 元 / 刀",
            "billing_note": "按 Token 计费",
            "tags": ["高并发", "稳定"],
            "groups": [{"id": "default", "name": "默认分组", "ratio": 1.0, "description": "官方直连"}],
            "api_key": "sk-new-rotated-secret-999",
            "probe_model": "gpt-4.1-mini",
        },
    )
    assert patch_res.status_code == 200
    updated = patch_res.json()
    assert updated["name"] == "新中转站"
    assert updated["description"] == "支持 Claude / GPT-5 全系模型。"
    assert updated["has_api_key"] is True
    assert "sk-new-rotated-secret-999" not in patch_res.text

    test_db.refresh(station)
    assert station.submitted_by == user.id
    assert station.monitor_revision == 2
    assert decrypt_secret(station.encrypted_api_key) == "sk-new-rotated-secret-999"
    assert station.is_sponsored is False

    # Other user cannot touch it
    _login_as(client, test_db, email="other-relay@example.com")
    assert client.get("/api/v1/user/relays").json()["count"] == 0
    assert client.patch(f"/api/v1/user/relays/{station.id}", json={"description": "hack"}).status_code == 404


def test_v30_migration_is_idempotent_on_sqlite():
    engine = create_engine("sqlite://")
    with engine.begin() as conn:
        conn.exec_driver_sql("CREATE TABLE users (id INTEGER PRIMARY KEY)")
        conn.exec_driver_sql("CREATE TABLE shops (id INTEGER PRIMARY KEY, token VARCHAR(128), name TEXT, source_url TEXT)")
        conn.exec_driver_sql("CREATE TABLE source_intakes (id INTEGER PRIMARY KEY, source_type VARCHAR(30), source_key VARCHAR(300), source_url TEXT, shop_name TEXT, contact_email VARCHAR(200))")
        ensure_user_2fa_and_selfservice(conn)
        # Running twice must succeed cleanly
        ensure_user_2fa_and_selfservice(conn)
        shop_cols = {r[1] for r in conn.exec_driver_sql("PRAGMA table_info(shops)").fetchall()}
        intake_cols = {r[1] for r in conn.exec_driver_sql("PRAGMA table_info(source_intakes)").fetchall()}
        totp_cols = {r[1] for r in conn.exec_driver_sql("PRAGMA table_info(user_totp_entries)").fetchall()}
    assert {"custom_name", "description"} <= shop_cols
    assert {"shop_description", "submitted_by"} <= intake_cols
    assert {"user_id", "name", "encrypted_secret", "secret_fingerprint", "digits", "period"} <= totp_cols
    engine.dispose()


def test_totp_sync_rejects_overflow_atomically(client: TestClient, test_db, monkeypatch):
    from app.services import user_selfservice

    monkeypatch.setattr(user_selfservice, "MAX_USER_TOTP_ENTRIES", 2)
    _login_as(client, test_db, email="cap@example.com")

    # Save 1 entry first
    r1 = client.post("/api/v1/user/2fa", json={"name": "One", "secret": "JBSWY3DPEHPK3PXP"})
    assert r1.status_code == 201

    # Syncing 2 new entries exceeds cap (1 + 2 > 2) and must fail atomically without partial insert
    r_sync = client.post(
        "/api/v1/user/2fa/sync",
        json={
            "entries": [
                {"name": "Two", "secret": "MFRGGZDFMZTWQ2LK"},
                {"name": "Three", "secret": "GEZDGNBVGY3TQOJQ"},
            ]
        },
    )
    assert r_sync.status_code == 400
    assert client.get("/api/v1/user/2fa").json()["count"] == 1


def test_shop_ownership_blocks_same_origin_subpath_and_trailing_slash_hijack(client: TestClient, test_db):
    shop = Shop(
        token="wc-example",
        name="原站主商店",
        source_url="https://shop.example.com/",
        platform="woocommerce",
        status="active",
        is_visible=True,
    )
    first_owner_intake = SourceIntake(
        source_type="woocommerce",
        declared_platform="woocommerce",
        detected_platform="woocommerce",
        source_key="https://shop.example.com/store",
        source_url="https://shop.example.com/store",
        shop_name="原站主商店",
        contact_email="real-owner@example.com",
        origin="manual",
        status="published",
    )
    later_attacker_intake = SourceIntake(
        source_type="woocommerce",
        declared_platform="woocommerce",
        detected_platform="woocommerce",
        source_key="https://shop.example.com/other-path",
        source_url="https://shop.example.com/other-path",
        shop_name="冒充者",
        contact_email="attacker@example.com",
        origin="manual",
        status="pending_review",
    )
    test_db.add_all([shop, first_owner_intake, later_attacker_intake])
    test_db.commit()

    # Later attacker submitting a different subpath on the same origin must NOT link to or mutate the real owner's Shop
    _login_as(client, test_db, email="attacker@example.com")
    res = client.get("/api/v1/user/shops")
    assert res.status_code == 200
    assert res.json()["items"][0]["is_shop_linked"] is False
    assert res.json()["items"][0]["shop_token"] == ""

    patch_res = client.patch(
        f"/api/v1/user/shops/{later_attacker_intake.id}",
        json={"shop_name": "被篡改店名", "description": "恶意简介"},
    )
    assert patch_res.status_code == 200
    test_db.refresh(shop)
    assert shop.name == "原站主商店"
    assert shop.custom_name == ""
    assert shop.description == ""


def test_totp_expected_user_header_rejects_cross_tab_account_mismatch(client: TestClient, test_db):
    user_a = _login_as(client, test_db, email="tab-a@example.com")
    user_b = _login_as(client, test_db, email="tab-b@example.com")

    # Cookie now belongs to user_b, but stale tab sends X-Expected-User-Id of user_a -> 409
    mismatch_get = client.get("/api/v1/user/2fa", headers={"X-Expected-User-Id": str(user_a.id)})
    assert mismatch_get.status_code == 409

    mismatch_post = client.post(
        "/api/v1/user/2fa",
        headers={"X-Expected-User-Id": str(user_a.id)},
        json={"name": "CrossTab", "secret": "JBSWY3DPEHPK3PXP"},
    )
    assert mismatch_post.status_code == 409

    # Non-ASCII Latin-1 header bytes (e.g. b"\xb2" -> '²' where str.isdigit() is True)
    # and oversized digit strings (>4300 digits) must return 409 instead of 500.
    unicode_digit = client.get("/api/v1/user/2fa", headers=[(b"x-expected-user-id", b"\xb2")])
    assert unicode_digit.status_code == 409

    oversized_digits = client.get("/api/v1/user/2fa", headers={"X-Expected-User-Id": "9" * 5000})
    assert oversized_digits.status_code == 409

    # Matching header succeeds cleanly
    ok_res = client.post(
        "/api/v1/user/2fa",
        headers={"X-Expected-User-Id": str(user_b.id)},
        json={"name": "ValidTab", "secret": "JBSWY3DPEHPK3PXP"},
    )
    assert ok_res.status_code == 201


def test_unapproved_intake_cannot_mutate_existing_discovered_shop(client: TestClient, test_db):
    # Shop exists from automatic discovery / admin import with NO prior manual intake.
    discovered_shop = Shop(
        token="disc-shop",
        name="自动发现的原始店铺",
        source_url="https://discovered.example.com/store",
        platform="woocommerce",
        status="active",
        is_visible=True,
    )
    unreviewed_intake = SourceIntake(
        source_type="woocommerce",
        declared_platform="woocommerce",
        detected_platform="woocommerce",
        source_key="https://discovered.example.com/store/",
        source_url="https://discovered.example.com/store/",
        shop_name="未审核提交",
        contact_email="unverified-claimant@example.com",
        origin="manual",
        status="submitted",
    )
    test_db.add_all([discovered_shop, unreviewed_intake])
    test_db.commit()

    _login_as(client, test_db, email="unverified-claimant@example.com")
    res = client.get("/api/v1/user/shops")
    assert res.status_code == 200
    assert res.json()["items"][0]["is_shop_linked"] is False
    assert res.json()["items"][0]["shop_token"] == ""

    patch_res = client.patch(
        f"/api/v1/user/shops/{unreviewed_intake.id}",
        json={"shop_name": "恶意篡改名", "description": "恶意简介"},
    )
    assert patch_res.status_code == 200
    # Draft on the user's own intake updates, but the live public Shop remains untouched!
    test_db.refresh(discovered_shop)
    assert discovered_shop.name == "自动发现的原始店铺"
    assert discovered_shop.custom_name == ""
    assert discovered_shop.description == ""


def test_relay_base_url_change_requires_new_api_key_when_key_already_stored(client: TestClient, test_db):
    user = _login_as(client, test_db, email="relay-sec@example.com")
    station = RelayStation(
        name="安全测试中转站",
        url="https://relay-sec.example.com",
        base_url="https://api.relay-sec.example.com/v1",
        encrypted_api_key=encrypt_secret("sk-admin-configured-secret"),
        probe_protocol="openai",
        probe_model="gpt-4o-mini",
        monitor_enabled=True,
        monitor_revision=1,
        review_status="approved",
        is_enabled=True,
        submitted_by=user.id,
        contact_email="relay-sec@example.com",
    )
    test_db.add(station)
    test_db.commit()
    test_db.refresh(station)

    # Attempting to point base_url at another origin without submitting a new api_key must be blocked (400)
    hijack_res = client.patch(
        f"/api/v1/user/relays/{station.id}",
        json={"base_url": "https://evil.example.org/v1"},
    )
    assert hijack_res.status_code == 400
    test_db.refresh(station)
    assert station.base_url == "https://api.relay-sec.example.com/v1"
    assert decrypt_secret(station.encrypted_api_key) == "sk-admin-configured-secret"
    assert station.monitor_revision == 1

    # Clearing base_url without rotating api_key is also blocked (prevents 2-step credential exfiltration)
    clear_res = client.patch(
        f"/api/v1/user/relays/{station.id}",
        json={"base_url": ""},
    )
    assert clear_res.status_code == 400

    # Submitting the canonically equivalent base_url without a new api_key is still allowed
    noop_res = client.patch(
        f"/api/v1/user/relays/{station.id}",
        json={"base_url": "https://API.relay-sec.example.com/v1/", "tagline": "同源不触发重新填密钥"},
    )
    assert noop_res.status_code == 200
    test_db.refresh(station)
    assert station.tagline == "同源不触发重新填密钥"
    assert decrypt_secret(station.encrypted_api_key) == "sk-admin-configured-secret"

    # Submitting a new base_url TOGETHER with a fresh api_key succeeds and rotates the credential
    rotate_res = client.patch(
        f"/api/v1/user/relays/{station.id}",
        json={
            "base_url": "https://api2.relay-sec.example.com/v1",
            "api_key": "sk-user-supplied-new-secret",
        },
    )
    assert rotate_res.status_code == 200
    test_db.refresh(station)
    assert station.base_url == "https://api2.relay-sec.example.com/v1"
    assert decrypt_secret(station.encrypted_api_key) == "sk-user-supplied-new-secret"
    assert station.monitor_revision == 2


def test_totp_sync_reraises_integrity_error_when_raced_row_vanishes(test_db, monkeypatch):
    import pytest
    from sqlalchemy.exc import IntegrityError
    from app.schemas import UserTotpCreate
    from app.services.user_selfservice import sync_user_totp_entries

    user = User(email="sync-race@example.com", nickname="RaceUser", is_active=True)
    test_db.add(user)
    test_db.commit()
    test_db.refresh(user)

    orig_flush = test_db.flush
    triggered = {"done": False}

    def flaky_flush(*args, **kwargs):
        if not triggered["done"]:
            triggered["done"] = True
            raise IntegrityError("INSERT INTO user_totp_entries ...", {}, Exception("UNIQUE constraint failed"))
        return orig_flush(*args, **kwargs)

    monkeypatch.setattr(test_db, "flush", flaky_flush)

    # When IntegrityError happens and re-query returns None (e.g. concurrent delete),
    # sync_user_totp_entries must re-raise instead of silently succeeding without saving.
    with pytest.raises(IntegrityError):
        sync_user_totp_entries(
            test_db,
            user,
            [UserTotpCreate(name="LostOnRace", secret="JBSWY3DPEHPK3PXP")],
        )
    test_db.rollback()
    assert test_db.query(UserTotpEntry).filter_by(user_id=user.id).count() == 0


def test_422_validation_errors_redact_plaintext_secrets_on_2fa_and_relay_endpoints(client: TestClient, test_db):
    user = _login_as(client, test_db, email="redact@example.com")
    station = RelayStation(
        name="脱敏测试站",
        url="https://redact.example.com",
        base_url="https://api.redact.example.com/v1",
        probe_protocol="openai",
        probe_model="gpt-4o-mini",
        review_status="approved",
        is_enabled=True,
        submitted_by=user.id,
        contact_email="redact@example.com",
    )
    test_db.add(station)
    test_db.commit()
    test_db.refresh(station)

    # 1. Container-level max_length (>200) error on /2fa/sync must not echo plaintext secrets
    canary_secret = "JBSWY3DPEHPK3PXP"
    overflow_payload = {"entries": [{"name": f"K{i}", "secret": canary_secret} for i in range(201)]}
    sync_422 = client.post("/api/v1/user/2fa/sync", json=overflow_payload)
    assert sync_422.status_code == 422
    assert canary_secret not in sync_422.text
    for err in sync_422.json()["detail"]:
        assert "input" not in err

    # 2. Invalid single 2FA secret must not echo input
    bad_totp = "INVALID-SECRET-CANARY-999!"
    post_422 = client.post("/api/v1/user/2fa", json={"name": "Bad", "secret": bad_totp})
    assert post_422.status_code == 422
    assert bad_totp not in post_422.text
    for err in post_422.json()["detail"]:
        assert "input" not in err

    # 3. Invalid relay API key (control char) must not echo plaintext api_key
    bad_relay_key = "sk-leak-canary-secret\x07xyz"
    relay_422 = client.patch(f"/api/v1/user/relays/{station.id}", json={"api_key": bad_relay_key})
    assert relay_422.status_code == 422
    assert "sk-leak-canary-secret" not in relay_422.text
    for err in relay_422.json()["detail"]:
        assert "input" not in err


def test_relay_update_reloads_latest_committed_state_preventing_mismatched_base_url_and_key(test_db):
    from sqlalchemy import update
    from app.schemas import UserRelayStationUpdate
    from app.services.user_selfservice import SelfServiceError, update_user_relay

    user = User(email="relay-race@example.com", nickname="RelayRace", is_active=True)
    test_db.add(user)
    test_db.commit()
    test_db.refresh(user)

    station = RelayStation(
        name="并发测试站",
        url="https://race-relay.example.com",
        base_url="https://u1.example.com/v1",
        encrypted_api_key=encrypt_secret("sk-k0"),
        probe_protocol="openai",
        probe_model="gpt-4o-mini",
        monitor_enabled=True,
        monitor_revision=1,
        review_status="approved",
        is_enabled=True,
        submitted_by=user.id,
        contact_email="relay-race@example.com",
    )
    test_db.add(station)
    test_db.commit()
    test_db.refresh(station)

    # Preload stale ORM state (U1 / K0) in this session, then simulate Request A
    # committing (U2 / K2) directly in the database before Request B runs.
    assert station.base_url == "https://u1.example.com/v1"
    test_db.execute(
        update(RelayStation)
        .where(RelayStation.id == station.id)
        .values(
            base_url="https://u2.example.com/v1",
            encrypted_api_key=encrypt_secret("sk-k2"),
            monitor_revision=2,
        )
    )

    # Case 1: Request B submits (U1, K1) -> populate_existing reloads U2 first so
    # base_url=U1 IS written alongside K1, producing consistent (U1, K1) instead of (U2, K1).
    out = update_user_relay(
        test_db,
        user,
        station.id,
        UserRelayStationUpdate(base_url="https://u1.example.com/v1", api_key="sk-k1"),
    )
    test_db.commit()
    test_db.refresh(station)
    assert out.base_url == "https://u1.example.com/v1"
    assert station.base_url == "https://u1.example.com/v1"
    assert decrypt_secret(station.encrypted_api_key) == "sk-k1"

    # Case 2: Request A again updates DB to (U2, K2) behind the stale ORM cache;
    # Request B submits only base_url=U1 (without api_key) -> must be rejected (400)
    # because populate_existing sees the latest base_url is U2 != U1.
    test_db.execute(
        update(RelayStation)
        .where(RelayStation.id == station.id)
        .values(
            base_url="https://u2.example.com/v1",
            encrypted_api_key=encrypt_secret("sk-k2"),
        )
    )
    try:
        update_user_relay(
            test_db,
            user,
            station.id,
            UserRelayStationUpdate(base_url="https://u1.example.com/v1"),
        )
        assert False, "Expected SelfServiceError when stale base_url diverges from latest committed base_url"
    except SelfServiceError as exc:
        assert exc.status_code == 400
    test_db.refresh(station)
    assert station.base_url == "https://u2.example.com/v1"
    assert decrypt_secret(station.encrypted_api_key) == "sk-k2"


def test_earlier_unapproved_intake_cannot_block_later_approved_merchant_ownership(client: TestClient, test_db):
    shop = Shop(
        token="wc-approved-owner",
        name="原店铺",
        source_url="https://approved-shop.example.com/",
        platform="woocommerce",
        status="active",
        is_visible=True,
    )
    earlier_unapproved = SourceIntake(
        source_type="woocommerce",
        declared_platform="woocommerce",
        detected_platform="woocommerce",
        source_key="https://approved-shop.example.com/early-subpath",
        source_url="https://approved-shop.example.com/early-subpath",
        shop_name="早期未审核申请",
        contact_email="unapproved-early@example.com",
        origin="manual",
        status="pending_review",
    )
    later_approved = SourceIntake(
        source_type="woocommerce",
        declared_platform="woocommerce",
        detected_platform="woocommerce",
        source_key="https://approved-shop.example.com/official",
        source_url="https://approved-shop.example.com/official",
        shop_name="获批正牌商家",
        contact_email="approved-merchant@example.com",
        origin="manual",
        status="published",
    )
    test_db.add_all([shop, earlier_unapproved, later_approved])
    test_db.commit()

    # Later admin-approved merchant must be linked and able to update the live Shop
    _login_as(client, test_db, email="approved-merchant@example.com")
    res = client.get("/api/v1/user/shops")
    assert res.status_code == 200
    assert res.json()["items"][0]["is_shop_linked"] is True
    assert res.json()["items"][0]["shop_token"] == "wc-approved-owner"

    patch_res = client.patch(
        f"/api/v1/user/shops/{later_approved.id}",
        json={"shop_name": "正牌商家新名", "description": "官方直营公开说明"},
    )
    assert patch_res.status_code == 200
    test_db.refresh(shop)
    assert shop.custom_name == "正牌商家新名"
    assert shop.description == "官方直营公开说明"
