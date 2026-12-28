from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from .schemas import _clean_public_link


class NoticeHighlight(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    title: str = Field(min_length=1, max_length=60)
    content: str = Field(default="", max_length=300)


class NoticeAction(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    label: str = Field(min_length=1, max_length=30)
    url: str = Field(min_length=1, max_length=1000)

    @field_validator("url")
    @classmethod
    def clean_url(cls, value):
        cleaned = _clean_public_link(value)
        if not cleaned:
            raise ValueError("请填写站内路径或 HTTPS 链接")
        return cleaned


class FeatureNoticeInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    enabled: bool = False
    badge: str = Field(default="网站动态", max_length=30)
    title: str = Field(default="", max_length=80)
    content: str = Field(default="", max_length=600)
    highlights: list[NoticeHighlight] = Field(default_factory=list, max_length=2)
    actions: list[NoticeAction] = Field(default_factory=list, max_length=2)

    @model_validator(mode="after")
    def require_title(self):
        if self.enabled and not self.title:
            raise ValueError("开启自动弹窗前请填写标题")
        return self


class FeatureNoticeOut(FeatureNoticeInput):
    revision: str
