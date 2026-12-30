from datetime import datetime, timezone
from typing import Literal
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from .schemas import CommunitySkillPageOut, CommunitySkillSummaryOut, _clean_public_link

BannerNavigation = Literal["radial", "expand", "fade", "direct", "new_tab"]


def clean_banner_video(value: str) -> str:
    cleaned = _clean_public_link(value) or ""
    if cleaned and not urlsplit(cleaned).path.lower().endswith((".mp4", ".webm")):
        raise ValueError("请填写 MP4 或 WebM 视频文件地址")
    return cleaned


class HomeBannerInput(BaseModel):
    model_config = ConfigDict(from_attributes=True, extra="forbid")

    content_type: Literal["sponsor", "news", "recommendation"] = "recommendation"
    theme: Literal["jade", "blue", "sand"] = "jade"
    title: str = Field(min_length=1, max_length=28)
    description: str = Field(default="", max_length=60)
    sponsor_name: str = Field(default="", max_length=60)
    cta_text: str = Field(default="了解详情", min_length=1, max_length=10)
    link_url: str = Field(default="", max_length=1000)
    image_url: str = Field(default="", max_length=1000)
    mobile_image_url: str = Field(default="", max_length=1000)
    logo_url: str = Field(default="", max_length=1000)
    image_alt: str = Field(default="", max_length=160)
    video_url: str = Field(default="", max_length=1000)
    video_autoplay: bool = True
    image_only: bool = False
    navigation_mode: BannerNavigation = "radial"
    content_id: int | None = Field(default=None, gt=0, le=2**31 - 1)
    published_at: datetime | None = None
    starts_at: datetime | None = None
    ends_at: datetime | None = None
    is_enabled: bool = False

    @field_validator("title", "description", "sponsor_name", "cta_text", "image_alt", mode="before")
    @classmethod
    def strip_text(cls, value):
        return value.strip() if isinstance(value, str) else value

    @field_validator("link_url", "image_url", "mobile_image_url", "logo_url")
    @classmethod
    def validate_link(cls, value: str) -> str:
        return _clean_public_link(value) or ""

    @field_validator("video_url")
    @classmethod
    def validate_video(cls, value: str) -> str:
        return clean_banner_video(value)

    @field_validator("starts_at", "ends_at", "published_at")
    @classmethod
    def utc_time(cls, value: datetime | None) -> datetime | None:
        if value is None:
            return None
        return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)

    @model_validator(mode="after")
    def validate_content(self):
        if self.starts_at and self.ends_at and self.ends_at <= self.starts_at:
            raise ValueError("结束时间必须晚于开始时间")
        if self.content_type == "sponsor" and self.content_id is not None:
            raise ValueError("赞助内容请使用独立推广链接")
        if self.is_enabled:
            if self.image_only and not (self.image_url or self.mobile_image_url):
                raise ValueError("纯图片 Banner 发布前请填写图片地址")
            if not self.link_url and self.content_id is None:
                raise ValueError("发布前请填写跳转链接或关联站内内容")
            if self.content_type == "sponsor" and not self.sponsor_name:
                raise ValueError("赞助内容必须填写赞助商名称")
        return self


class HomeBannerAdmin(HomeBannerInput):
    id: int
    sort_order: int
    click_count: int = 0
    content_available: bool = True


class HomeBannerPublic(BaseModel):
    id: int
    content_type: Literal["sponsor", "news", "recommendation"]
    theme: Literal["jade", "blue", "sand"]
    title: str
    description: str
    sponsor_name: str
    cta_text: str
    link_url: str
    image_url: str
    mobile_image_url: str
    logo_url: str
    image_alt: str
    video_url: str
    video_autoplay: bool
    image_only: bool
    navigation_mode: BannerNavigation
    published_at: datetime | None = None


class HomeBannerContent(CommunitySkillSummaryOut):
    video_url: str = ""
    video_poster_url: str = ""


class HomeBannerContentPage(CommunitySkillPageOut):
    items: list[HomeBannerContent]


class HomeBannerMotion(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    interval_ms: int = Field(default=7000, ge=2000, le=60000)
    transition_ms: int = Field(default=220, ge=0, le=1500)
    shrink_enabled: bool = True
    shrink_delay_ms: int = Field(default=5000, ge=0, le=30000)
    shrink_duration_ms: int = Field(default=2600, ge=100, le=10000)
    settled_height: Literal["compact", "standard", "tall"] = "standard"


class HomeBannerSettings(BaseModel):
    enabled: bool = False
    autoplay: bool = True
    motion: HomeBannerMotion = Field(default_factory=HomeBannerMotion)


class HomeBannerSettingsUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    enabled: bool | None = None
    autoplay: bool | None = None
    motion: HomeBannerMotion | None = None


class HomeBannerList(HomeBannerSettings):
    items: list[HomeBannerPublic] = Field(default_factory=list)


class HomeBannerAdminList(HomeBannerSettings):
    items: list[HomeBannerAdmin] = Field(default_factory=list)


class HomeBannerOrder(BaseModel):
    ids: list[int] = Field(min_length=1, max_length=1000)


class HomeBannerToggle(BaseModel):
    is_enabled: bool
