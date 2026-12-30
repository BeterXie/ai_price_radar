from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from ..database import get_db
from ..home_banner_schemas import (
    HomeBannerAdmin, HomeBannerAdminList, HomeBannerContent, HomeBannerContentPage, HomeBannerInput, HomeBannerList,
    HomeBannerOrder, HomeBannerSettings, HomeBannerSettingsUpdate, HomeBannerToggle,
)
from ..models import AdSlot, CommunitySkill, SystemSetting
from ..schemas import PromoClickResponse
from ..security import require_admin
from ..services.community_skills import list_community_skills
from ..services.home_banners import (
    AUTOPLAY_KEY, ENABLED_KEY, MOTION_KEY, PLACEMENT, admin_banner, banner_rows,
    article_banner_media, banner_settings, lock_banner_config, public_banners, validate_banner,
)
from .public import _enforce_client_rate_limit

router = APIRouter(prefix="/api/v1/home-banners", tags=["home banners"])
admin_router = APIRouter(prefix="/api/v1/admin/home-banners", tags=["admin"], dependencies=[Depends(require_admin)])


def require_banner(db: Session, slot_id: int) -> AdSlot:
    slot = db.get(AdSlot, slot_id) if 0 < slot_id <= 2**63 - 1 else None
    if slot is None or slot.placement != PLACEMENT:
        raise HTTPException(404, "首页轮播内容不存在")
    return slot


@router.get("", response_model=HomeBannerList)
def get_banners(response: Response, db: Session = Depends(get_db)):
    response.headers["Cache-Control"] = "no-store"
    return public_banners(db)


@router.post("/{slot_id}/click", response_model=PromoClickResponse)
def click_banner(slot_id: int, request: Request, db: Session = Depends(get_db)):
    if slot_id not in {item.id for item in public_banners(db).items}:
        raise HTTPException(404, "首页轮播内容未展示")
    _enforce_client_rate_limit(request, db, namespace=f"home-banner-click:{slot_id}",
                               max_requests=5, window_seconds=60, detail="点击过于频繁，请稍后再试")
    db.execute(update(AdSlot).where(AdSlot.id == slot_id).values(click_count=AdSlot.click_count + 1))
    db.commit()
    db.expire_all()
    return PromoClickResponse(status="ok", click_count=require_banner(db, slot_id).click_count)


@admin_router.get("", response_model=HomeBannerAdminList)
def list_banners(response: Response, db: Session = Depends(get_db)):
    response.headers["Cache-Control"] = "no-store"
    return HomeBannerAdminList(**banner_settings(db).model_dump(), items=[admin_banner(db, slot) for slot in banner_rows(db)])


@admin_router.patch("/settings", response_model=HomeBannerSettings)
def update_settings(payload: HomeBannerSettingsUpdate, db: Session = Depends(get_db)):
    lock_banner_config(db)
    changes = {}
    if payload.enabled is not None:
        changes[ENABLED_KEY] = "true" if payload.enabled else "false"
    if payload.autoplay is not None:
        changes[AUTOPLAY_KEY] = "true" if payload.autoplay else "false"
    if payload.motion is not None and payload.motion.model_fields_set:
        current = banner_settings(db).motion
        changes[MOTION_KEY] = current.model_copy(update=payload.motion.model_dump(exclude_unset=True)).model_dump_json()
    for key, value in changes.items():
        setting = db.get(SystemSetting, key)
        if setting is None:
            db.add(SystemSetting(key=key, value=value))
        else:
            setting.value = value
    db.commit()
    return banner_settings(db)


@admin_router.get("/contents", response_model=HomeBannerContentPage)
def search_content(q: str = Query(default="", max_length=100), db: Session = Depends(get_db)):
    page = list_community_skills(db, search=q or None, page_size=20, visible_only=True)
    markdown = dict(db.execute(select(CommunitySkill.id, func.substr(CommunitySkill.content_markdown, 1, 32768))
                               .where(CommunitySkill.id.in_([item.id for item in page.items]))).all()) if page.items else {}
    return HomeBannerContentPage(**page.model_dump(exclude={"items"}), items=[
        HomeBannerContent(**item.model_dump(), **article_banner_media(markdown.get(item.id, ""))) for item in page.items
    ])


@admin_router.post("/order", response_model=HomeBannerAdminList)
def reorder(payload: HomeBannerOrder, response: Response, db: Session = Depends(get_db)):
    lock_banner_config(db)
    rows = {slot.id: slot for slot in banner_rows(db)}
    if len(set(payload.ids)) != len(payload.ids) or set(payload.ids) != set(rows):
        raise HTTPException(409, "内容列表已变化，请刷新后重新排序")
    for position, slot_id in enumerate(payload.ids):
        rows[slot_id].sort_order = position
    db.commit()
    return list_banners(response, db)


@admin_router.post("", response_model=HomeBannerAdmin, status_code=201)
def create_banner(payload: HomeBannerInput, db: Session = Depends(get_db)):
    lock_banner_config(db)
    validate_banner(db, payload)
    position = max((row.sort_order for row in banner_rows(db)), default=-1) + 1
    slot = AdSlot(**payload.model_dump(), placement=PLACEMENT, sort_order=position)
    db.add(slot)
    db.commit()
    db.refresh(slot)
    return admin_banner(db, slot)


@admin_router.put("/{slot_id}", response_model=HomeBannerAdmin)
def replace_banner(slot_id: int, payload: HomeBannerInput, db: Session = Depends(get_db)):
    lock_banner_config(db)
    slot = require_banner(db, slot_id)
    validate_banner(db, payload, slot_id)
    for name, value in payload.model_dump().items():
        setattr(slot, name, value)
    db.commit()
    db.refresh(slot)
    return admin_banner(db, slot)


@admin_router.patch("/{slot_id}", response_model=HomeBannerAdmin)
def toggle_banner(slot_id: int, payload: HomeBannerToggle, db: Session = Depends(get_db)):
    lock_banner_config(db)
    slot = require_banner(db, slot_id)
    values = HomeBannerInput.model_validate(slot).model_dump()
    values["is_enabled"] = payload.is_enabled
    try:
        draft = HomeBannerInput.model_validate(values)
    except ValueError as exc:
        raise HTTPException(422, "发布内容不完整，请先编辑并保存") from exc
    return replace_banner(slot_id, draft, db)


@admin_router.delete("/{slot_id}", status_code=204)
def delete_banner(slot_id: int, db: Session = Depends(get_db)):
    lock_banner_config(db)
    db.delete(require_banner(db, slot_id))
    db.commit()
    return Response(status_code=204)
