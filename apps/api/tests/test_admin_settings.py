import pytest
from fastapi import HTTPException, Response
from pydantic import ValidationError
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.database import Base
from app.routers.admin import get_admin_settings, update_admin_settings
from app.routers.public import alipay_packet, meta
from app.schemas import AdminSettingsUpdate, AlipayPacket

# Solid 384 px PNG fixture. The real campaign code belongs in admin settings.
PACKET_PNG = (
    "iVBORw0KGgoAAAANSUhEUgAAAYAAAAGAAQMAAACeCSf8AAAAA1BMVEX///+nxBvIAAAACXBIWXMAAA"
    "PoAAAD6AG1e1JrAAAAKElEQVR4nO3BAQEAAACCIP+vbkhAAQAAAAAAAAAAAAAAAAAAAAAAfBlJgAAB"
    "PXsumgAAAABJRU5ErkJggg=="
)


def test_packet_visibility_and_persistence():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        original = get_admin_settings(db)
        assert not original.alipay_packet.enabled
        assert not meta(db).alipay_packet_enabled
        assert alipay_packet(Response(), db) is None
        assert not original.alipay_packet_png
        with pytest.raises(HTTPException) as exc:
            update_admin_settings(AdminSettingsUpdate(alipay_packet=AlipayPacket(enabled=True)), db)
        assert exc.value.status_code == 422

        packet = AlipayPacket(enabled=True, headline="  扫码参与  ", badge="")
        update_admin_settings(AdminSettingsUpdate(alipay_packet=packet, alipay_packet_png=PACKET_PNG), db)
        assert meta(db).alipay_packet_enabled
        assert PACKET_PNG not in meta(db).model_dump_json()
        response = Response()
        public = alipay_packet(response, db)
        assert public.headline == "扫码参与"
        assert public.badge == ""
        assert public.png == PACKET_PNG
        assert response.headers["Cache-Control"] == "no-store"

        update_admin_settings(AdminSettingsUpdate(ad_slots_enabled=False), db)
        assert not meta(db).alipay_packet_enabled
        assert alipay_packet(Response(), db) is None
        assert get_admin_settings(db).alipay_packet == packet
        update_admin_settings(AdminSettingsUpdate(ad_slots_enabled=True), db)
        assert meta(db).alipay_packet_enabled
        assert alipay_packet(Response(), db).headline == packet.headline
        packet.enabled = False
        update_admin_settings(AdminSettingsUpdate(alipay_packet=packet), db)
        assert not meta(db).alipay_packet_enabled
        assert alipay_packet(Response(), db) is None


@pytest.mark.parametrize("invalid", [
    {"alipay_packet_png": "https://example.com/image.png"},
    {"alipay_packet_png": "aGVsbG8="},
    {"alipay_packet_png": "a" * 400_001},
    {"alipay_packet": {"title": "   "}},
    {"alipay_packet": {"description": "长" * 101}},
])
def test_packet_rejects_bad_settings(invalid):
    with pytest.raises(ValidationError):
        AdminSettingsUpdate(**invalid)


def test_admin_settings_advertise_toggle():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        # 1. Default should be False
        default_settings = get_admin_settings(db=db)
        assert default_settings.advertise_enabled is False

        public_meta = meta(db=db)
        assert public_meta.advertise_enabled is False

        # 2. Toggle to True
        updated = update_admin_settings(payload=AdminSettingsUpdate(advertise_enabled=True), db=db)
        assert updated.advertise_enabled is True

        read_again = get_admin_settings(db=db)
        assert read_again.advertise_enabled is True

        public_meta_on = meta(db=db)
        assert public_meta_on.advertise_enabled is True

        # 3. Toggle back to False
        updated_off = update_admin_settings(payload=AdminSettingsUpdate(advertise_enabled=False), db=db)
        assert updated_off.advertise_enabled is False

        public_meta_off = meta(db=db)
        assert public_meta_off.advertise_enabled is False


def test_admin_settings_site_notice():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        # 1. Default should be enabled with default text
        default_settings = get_admin_settings(db=db)
        assert default_settings.site_notice_enabled is True
        assert default_settings.site_notice_badge == "最新动态"
        assert "16688" in default_settings.site_notice_title

        public_meta = meta(db=db)
        assert public_meta.site_notice is not None
        assert public_meta.site_notice.enabled is True
        assert "16688" in public_meta.site_notice.title

        # 2. Update notice text and toggle
        update_admin_settings(
            payload=AdminSettingsUpdate(
                site_notice_enabled=False,
                site_notice_badge="紧急维护",
                site_notice_title="系统将在今日 24:00 维护",
                site_notice_content="请广大用户提前安排。",
                site_notice_link_text="详情",
                site_notice_link_url="/maintenance",
            ),
            db=db,
        )

        read_again = get_admin_settings(db=db)
        assert read_again.site_notice_enabled is False
        assert read_again.site_notice_badge == "紧急维护"
        assert read_again.site_notice_title == "系统将在今日 24:00 维护"
        assert read_again.site_notice_content == "请广大用户提前安排。"
        assert read_again.site_notice_link_text == "详情"
        assert read_again.site_notice_link_url == "/maintenance"

        public_meta_updated = meta(db=db)
        assert public_meta_updated.site_notice is not None
        assert public_meta_updated.site_notice.enabled is False
        assert public_meta_updated.site_notice.badge == "紧急维护"
        assert public_meta_updated.site_notice.title == "系统将在今日 24:00 维护"


def test_admin_settings_community_toggle():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        # Default
        default_settings = get_admin_settings(db=db)
        assert default_settings.community_enabled is True
        assert default_settings.community_title == "加入 AI 比价交流群"
        assert default_settings.community_qq_group == "938741334"

        public_meta = meta(db=db)
        assert public_meta.community_notice is not None
        assert public_meta.community_notice.enabled is True
        assert public_meta.community_notice.qq_group == "938741334"

        # Update
        update_admin_settings(
            payload=AdminSettingsUpdate(
                community_enabled=False,
                community_title="官方微信群",
                community_desc="扫码进群",
                community_qq_group="123456",
                community_btn_text="立即加群",
            ),
            db=db,
        )

        read_again = get_admin_settings(db=db)
        assert read_again.community_enabled is False
        assert read_again.community_title == "官方微信群"
        assert read_again.community_qq_group == "123456"

        public_meta_updated = meta(db=db)
        assert public_meta_updated.community_notice is not None
        assert public_meta_updated.community_notice.enabled is False
        assert public_meta_updated.community_notice.title == "官方微信群"


def test_admin_settings_bot_toggle():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        # 1. Default should be True
        default_settings = get_admin_settings(db=db)
        assert default_settings.bot_enabled is True

        public_meta = meta(db=db)
        assert public_meta.bot_enabled is True

        # 2. Toggle to False
        updated = update_admin_settings(payload=AdminSettingsUpdate(bot_enabled=False), db=db)
        assert updated.bot_enabled is False

        read_again = get_admin_settings(db=db)
        assert read_again.bot_enabled is False

        public_meta_off = meta(db=db)
        assert public_meta_off.bot_enabled is False

        # 3. Toggle back to True
        updated_on = update_admin_settings(payload=AdminSettingsUpdate(bot_enabled=True), db=db)
        assert updated_on.bot_enabled is True

        public_meta_on = meta(db=db)
        assert public_meta_on.bot_enabled is True


