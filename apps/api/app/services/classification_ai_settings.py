"""Admin-managed async classification LLM configuration with bot_ai_settings fallback."""
from __future__ import annotations

import json
import logging
from typing import Literal

from pydantic import SecretStr
from sqlalchemy import func, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from ..models import ClassificationDecision, SystemSetting
from ..schemas import (
    ClassificationAISettings,
    ClassificationAISettingsOut,
    ClassificationAISettingsUpdate,
)
from . import bot_ai_settings
from .credential_crypto import decrypt_secret, encrypt_secret, is_encrypted_secret

logger = logging.getLogger(__name__)
SETTING_KEY = "classification_ai"
EffectiveSource = Literal["dedicated", "bot_ai", "disabled"]


class ClassificationAIConfig(ClassificationAISettings):
    api_key: SecretStr = SecretStr("")


class ClassificationAIConfigurationError(RuntimeError):
    pass


def read_stored_config(db: Session) -> ClassificationAIConfig:
    row = db.get(SystemSetting, SETTING_KEY)
    return ClassificationAIConfig.model_validate_json(row.value) if row else ClassificationAIConfig()


def get_min_auto_approve_confidence(db: Session) -> int:
    """Return configured LLM auto-approve threshold (default 85), safely falling back."""
    try:
        with db.begin_nested():
            row = db.get(SystemSetting, SETTING_KEY)
            if row is None:
                return 85
            return int(ClassificationAIConfig.model_validate_json(row.value).min_auto_approve_confidence)
    except Exception:
        return 85


def _has_usable_bot_ai(db: Session) -> tuple[bool, bot_ai_settings.BotAIConfig]:
    try:
        bot = bot_ai_settings.read_stored_config(db)
    except Exception:
        return False, bot_ai_settings.BotAIConfig()
    usable = bool(bot.enabled and bot.base_url and bot.model and bot.api_key.get_secret_value())
    return usable, bot


def _has_dedicated_credentials(config: ClassificationAIConfig) -> bool:
    return bool(config.base_url and config.model and config.api_key.get_secret_value())


def public_config(db: Session, config: ClassificationAIConfig | None = None) -> ClassificationAISettingsOut:
    stored = config or read_stored_config(db)
    bot_available, bot = _has_usable_bot_ai(db)
    dedicated_ready = _has_dedicated_credentials(stored)
    if not stored.enabled:
        effective_source: EffectiveSource = "disabled"
        effective_model = ""
    elif dedicated_ready:
        effective_source = "dedicated"
        effective_model = stored.model
    elif stored.use_bot_ai_fallback and bot_available:
        effective_source = "bot_ai"
        effective_model = bot.model
    else:
        effective_source = "disabled"
        effective_model = ""

    pending_count = 0
    needs_manual_count = 0
    resolved_count = 0
    try:
        rows = db.execute(
            select(ClassificationDecision.status, func.count(ClassificationDecision.id))
            .group_by(ClassificationDecision.status)
        ).all()
        counts = {str(status): int(count) for status, count in rows}
        pending_count = counts.get("pending", 0)
        needs_manual_count = counts.get("needs_manual", 0) + counts.get("failed", 0)
        resolved_count = counts.get("resolved", 0)
    except SQLAlchemyError:
        pass

    return ClassificationAISettingsOut(
        **stored.model_dump(exclude={"api_key"}),
        api_key_configured=bool(stored.api_key.get_secret_value()),
        bot_ai_fallback_available=bot_available,
        effective_source=effective_source,
        effective_model=effective_model,
        pending_count=pending_count,
        needs_manual_count=needs_manual_count,
        resolved_count=resolved_count,
    )


def prepare_config(
    payload: ClassificationAISettingsUpdate,
    stored: ClassificationAIConfig,
    *,
    bot_ai_available: bool = False,
) -> ClassificationAIConfig:
    """Resolve a draft without saving it; a blank key preserves the stored key."""
    replacement = payload.api_key.get_secret_value().strip() if payload.api_key else ""
    if replacement and payload.clear_api_key:
        raise ValueError("不能同时填写新密钥和清除密钥")
    if replacement and (not replacement.isascii() or any(char.isspace() or ord(char) < 32 or ord(char) == 127 for char in replacement)):
        raise ValueError("密钥格式无效，请检查是否包含空白字符")
    encrypted = stored.api_key.get_secret_value()
    if payload.base_url != stored.base_url and encrypted and not replacement and not payload.clear_api_key:
        raise ValueError("更换接口地址时，请同时填写该接口的密钥，或清除旧密钥")
    if payload.clear_api_key:
        api_key = ""
    elif replacement:
        api_key = replacement
    else:
        if encrypted and not is_encrypted_secret(encrypted):
            raise ClassificationAIConfigurationError("已保存的密钥格式无效，请重新填写密钥")
        api_key = decrypt_secret(encrypted)

    config = ClassificationAIConfig(
        **payload.model_dump(exclude={"api_key", "clear_api_key"}),
        api_key=SecretStr(api_key),
    )
    has_any_dedicated = bool(config.base_url or config.model or api_key)
    has_full_dedicated = bool(config.base_url and config.model and api_key)
    if has_any_dedicated and not has_full_dedicated:
        raise ValueError("填写独立 AI 配置时，请同时提供接口地址、模型和密钥（或全部清空以回退到现有 AI 配置）")
    if config.enabled and not has_full_dedicated and not (config.use_bot_ai_fallback and bot_ai_available):
        # Allow enabling with fallback turned on even before bot_ai is configured,
        # so admins can toggle the feature without being blocked when fallback is selected.
        if not config.use_bot_ai_fallback:
            raise ValueError("已关闭回退复用，启用分类 AI 前请填写完整的独立接口地址、模型和密钥")
    return config


def save_config(db: Session, config: ClassificationAIConfig) -> None:
    data = config.model_dump(exclude={"api_key"})
    data["api_key"] = encrypt_secret(config.api_key.get_secret_value())
    row = db.get(SystemSetting, SETTING_KEY)
    if row is None:
        row = SystemSetting(key=SETTING_KEY)
        db.add(row)
    row.value = json.dumps(data, ensure_ascii=False)
    db.commit()


def resolve_runtime_config(
    db: Session,
    draft: ClassificationAIConfig | None = None,
) -> tuple[ClassificationAIConfig | None, EffectiveSource]:
    """Return decrypted runtime config and source ('dedicated', 'bot_ai', or 'disabled')."""
    try:
        stored = draft or read_stored_config(db)
        if not stored.enabled:
            return None, "disabled"

        if _has_dedicated_credentials(stored):
            if draft is not None:
                return stored, "dedicated"
            encrypted = stored.api_key.get_secret_value()
            if encrypted and not is_encrypted_secret(encrypted):
                raise ValueError("unencrypted classification AI credential")
            return stored.model_copy(update={"api_key": SecretStr(decrypt_secret(encrypted))}), "dedicated"

        if stored.use_bot_ai_fallback:
            usable, bot = _has_usable_bot_ai(db)
            if usable:
                encrypted = bot.api_key.get_secret_value()
                if encrypted and not is_encrypted_secret(encrypted):
                    raise ValueError("unencrypted bot AI credential")
                decrypted = decrypt_secret(encrypted)
                merged = stored.model_copy(
                    update={
                        "base_url": bot.base_url,
                        "model": bot.model,
                        "api_style": bot.api_style,
                        "api_key": SecretStr(decrypted),
                    }
                )
                return merged, "bot_ai"
        return None, "disabled"
    except (SQLAlchemyError, ValueError, RuntimeError) as exc:
        logger.warning("Classification AI configuration unavailable: %s", type(exc).__name__)
        raise ClassificationAIConfigurationError("分类 AI 配置暂时无法读取") from None
