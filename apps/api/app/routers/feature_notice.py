import json
from uuid import uuid4

from fastapi import APIRouter, Depends, Response
from sqlalchemy.orm import Session

from ..database import get_db
from ..feature_notice_schemas import FeatureNoticeInput, FeatureNoticeOut
from ..models import SystemSetting
from ..security import require_admin

router = APIRouter(prefix="/api/v1/feature-notice", tags=["feature notice"])
admin_router = APIRouter(prefix="/api/v1/admin/feature-notice", tags=["admin"], dependencies=[Depends(require_admin)])
SETTING_KEY = "feature_notice"


def read_notice(db: Session) -> FeatureNoticeOut:
    saved = db.get(SystemSetting, SETTING_KEY)
    if saved:
        return FeatureNoticeOut.model_validate_json(saved.value)
    # Keep the retired message as an editable draft, without enabling it.
    return FeatureNoticeOut(
        revision="skills_benchmark_v3753", enabled=False, badge="AI 资讯与教程",
        title="同一个提示词，模型表现如何？",
        highlights=[
            {"title": "对比模型输出", "content": "并排查看不同模型生成的“鹈鹕骑自行车”，比较画面细节和动作。"},
            {"title": "查找开源技能", "content": "浏览设计、浏览器自动化和代码审查工具，查看安装命令与使用说明。"},
        ],
        actions=[
            {"label": "查看模型对比", "url": "/skills/pelican-bicycle-benchmark"},
            {"label": "浏览开源技能", "url": "/tools?category=skills"},
        ],
    )


@router.get("", response_model=FeatureNoticeOut)
@admin_router.get("", response_model=FeatureNoticeOut)
def get_notice(response: Response, db: Session = Depends(get_db)):
    response.headers["Cache-Control"] = "no-store"
    return read_notice(db)


@admin_router.put("", response_model=FeatureNoticeOut)
def save_notice(payload: FeatureNoticeInput, response: Response, db: Session = Depends(get_db)):
    current = read_notice(db)
    changed = payload.model_dump(exclude={"enabled"}) != current.model_dump(exclude={"enabled", "revision"})
    updated = FeatureNoticeOut(**payload.model_dump(), revision=uuid4().hex if changed else current.revision)
    row = db.get(SystemSetting, SETTING_KEY)
    if row is None:
        row = SystemSetting(key=SETTING_KEY)
        db.add(row)
    row.value = json.dumps(updated.model_dump(), ensure_ascii=False)
    db.commit()
    response.headers["Cache-Control"] = "no-store"
    return updated
