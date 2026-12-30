from datetime import datetime, timezone
import re
from urllib.parse import quote

from fastapi import HTTPException
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from ..home_banner_schemas import (
    HomeBannerAdmin, HomeBannerInput, HomeBannerList, HomeBannerMotion, HomeBannerPublic, HomeBannerSettings, clean_banner_video,
)
from ..models import AdSlot, CommunitySkill, SystemSetting
from .promo import AD_SLOTS_ENABLED_KEY, _as_utc, is_ad_live, public_link, setting_enabled

PLACEMENT = "home_banner"
ENABLED_KEY = "home_banner_enabled"
AUTOPLAY_KEY = "home_banner_autoplay"
MOTION_KEY = "home_banner_motion"
MAX_ACTIVE_BANNERS = 4


def lock_banner_config(db: Session) -> None:
    # One transaction lock works even before any banners/settings exist.
    # SQLite is used only by the single-writer local preview/tests.
    if db.get_bind().dialect.name == "postgresql":
        db.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:identity, 0))"),
                   {"identity": "pricememo:home-banner-config"})

# Same linked-poster contract as the article renderer; no embeds or page scraping.
_ARTICLE_VIDEO = re.compile(
    r'\[!\[[^\]\n]*\]\((/article-media/[\w-]+\.(?:webp|jpg|png))\)\]'
    r'\((/article-media/[\w-]+\.mp4)(?:\s+"[^"\n]*")?\)'
)


def article_banner_media(markdown: str) -> dict[str, str]:
    match = _ARTICLE_VIDEO.search(markdown[:32768])
    return {"video_url": match[2], "video_poster_url": match[1]} if match else {}


def banner_settings(db: Session) -> HomeBannerSettings:
    rows = dict(db.execute(
        select(SystemSetting.key, SystemSetting.value)
        .where(SystemSetting.key.in_((ENABLED_KEY, AUTOPLAY_KEY, MOTION_KEY)))
    ).all())
    try:
        motion = HomeBannerMotion.model_validate_json(rows.get(MOTION_KEY) or "{}")
    except ValueError:
        # An invalid motion setting must not take the entire carousel offline.
        motion = HomeBannerMotion()
    truthy = {"1", "true", "yes", "on"}
    return HomeBannerSettings(
        enabled=(rows.get(ENABLED_KEY) or "").strip().lower() in truthy,
        autoplay=(rows.get(AUTOPLAY_KEY) or "true").strip().lower() in truthy,
        motion=motion,
    )


def content_available(db: Session, slot: AdSlot) -> bool:
    if slot.content_id is None:
        return True
    content = db.get(CommunitySkill, slot.content_id)
    return bool(content and content.is_visible)


def admin_banner(db: Session, slot: AdSlot) -> HomeBannerAdmin:
    return HomeBannerAdmin.model_validate(slot).model_copy(update={"content_available": content_available(db, slot)})


def banner_rows(db: Session) -> list[AdSlot]:
    return list(db.scalars(select(AdSlot).where(AdSlot.placement == PLACEMENT).order_by(AdSlot.sort_order, AdSlot.id)))


def validate_banner(db: Session, payload: HomeBannerInput, slot_id: int | None = None) -> None:
    if payload.content_id is not None:
        content = db.get(CommunitySkill, payload.content_id)
        if payload.is_enabled and (content is None or not content.is_visible):
            raise HTTPException(422, "关联内容已撤下或不存在，请重新选择后发布")
    now = datetime.now(timezone.utc)
    if payload.is_enabled and (payload.ends_at is None or payload.ends_at > now):
        enabled = [row for row in banner_rows(db) if row.id != slot_id and row.is_enabled and
                   (row.ends_at is None or _as_utc(row.ends_at) > now)]
        if len(enabled) >= MAX_ACTIVE_BANNERS:
            raise HTTPException(422, f"最多启用 {MAX_ACTIVE_BANNERS} 条未过期内容，请先停用一条")


def public_banners(db: Session) -> HomeBannerList:
    settings = banner_settings(db)
    result = HomeBannerList(**settings.model_dump())
    if not settings.enabled:
        return result
    ads_enabled = setting_enabled(db, AD_SLOTS_ENABLED_KEY)
    for slot in banner_rows(db):
        if not is_ad_live(slot) or slot.content_type not in ("sponsor", "news", "recommendation"):
            continue
        if slot.content_type == "sponsor" and (not ads_enabled or not slot.sponsor_name.strip()):
            continue
        link = public_link(slot.link_url)
        if slot.content_id is not None:
            content = db.get(CommunitySkill, slot.content_id)
            if content is None or not content.is_visible:
                continue
            link = "/skills/" + quote(content.slug, safe="")
        if not link:
            continue
        image = public_link(slot.image_url)
        mobile_image = public_link(slot.mobile_image_url)
        if slot.image_only and not (image or mobile_image):
            continue
        try:
            video = "" if slot.image_only else clean_banner_video(slot.video_url)
        except ValueError:
            video = ""
        result.items.append(HomeBannerPublic(
            id=slot.id, content_type=slot.content_type,
            theme=slot.theme if slot.theme in ("jade", "blue", "sand") else "jade",
            title=slot.title, description=slot.description, sponsor_name=slot.sponsor_name,
            cta_text=slot.cta_text, link_url=link, image_url=image,
            mobile_image_url=mobile_image, image_alt=slot.image_alt,
            logo_url=public_link(slot.logo_url),
            video_url=video, video_autoplay=slot.video_autoplay, image_only=slot.image_only,
            navigation_mode=slot.navigation_mode if slot.navigation_mode in ("radial", "expand", "fade", "direct", "new_tab") else "direct",
            published_at=slot.published_at,
        ))
        if len(result.items) == MAX_ACTIVE_BANNERS:
            break
    return result
