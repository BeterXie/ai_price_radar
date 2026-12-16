"""On-demand second opinion. No application credentials or raw listing text in the prompt."""
from __future__ import annotations

import json
import re

import httpx
from pydantic import BaseModel, Field, SecretStr, StrictStr

from .account_plans import canonical_product_slug
from .classifier import BRAND_MARKERS, normalize_title

# Only known product terms can leave the API. Preserve order and negations so
# "不含 Plus" is distinct from "已开通 Plus", including on unreviewed listings.
_TERMS = {
    *[term for terms in BRAND_MARKERS.values() for term in terms],
    "plus", "puls", "plsu", "free", "pro", "go", "max", "ultra", "business",
    "enterprise", "team", "edu", "k12", "premium", "api", "5x", "20x", "100刀",
    "200刀", "500刀", "100美元", "200美元", "500美元", "额度", "中转", "反代",
    "成品账号", "成品号", "半成品", "账号", "账密", "独享", "拼车", "共享", "接码服务",
    "仅售", "只提供", "没有", "未开通", "未订阅", "未升级", "不含", "非", "不是", "不包含",
    "不带", "并非", "无订阅", "未激活", "不含会员", "仅发", "只售", "自行订阅", "自行升级",
    "无需", "无须", "不用", "不必", "不需要", "需要", "需",
    "资格号", "资格", "可升级", "升级专用", "自行开通", "白号", "普号", "底号", "免费",
    "接码", "接马", "接🐎", "已接码", "已接马", "已接🐎", "未接码", "未接马", "未接🐎",
    "手机验证", "提链", "支付链接", "邮箱", "gmail", "outlook", "icloud", "邮箱交付",
    "充值", "直充", "代充", "重置号", "附赠", "赠送", "已订阅", "已开通", "会员",
    "订阅", "月卡", "年卡", "日抛", "试用", "验证服务", "质保首登", "邀请码", "团队",
}
_TERM_PATTERN = re.compile("|".join(map(re.escape, sorted(_TERMS, key=lambda t: (-len(t), t)))))
_HINTS = {
    "chatgpt-plus": "Subscribed ChatGPT Plus, including pre-made accounts, trials or recharge. Verification status or email delivery doesn't change the plan.",
    "chatgpt-account": "ChatGPT Free or a base account. Only eligible for upgrade or registration, no paid plan included.",
    "chatgpt-access-service": "Only phone verification, payment link or activation help. No account or subscription included.",
    "email-account": "Only a mailbox is sold. No AI account.",
}


class ReviewUnavailable(Exception):
    """Never pass upstream bodies, headers or request exceptions to the client."""


class _Choice(BaseModel):
    choice: StrictStr
    confidence: float = Field(strict=True, ge=0, le=1, allow_inf_nan=False)


def _terms(text: str) -> list[str]:
    return _TERM_PATTERN.findall(normalize_title(text[:512]))[:30]


def review_listing(
    *, title: str, category: str, rule_slug: str | None, current_slug: str | None,
    products: dict[str, tuple[str, str]], key: SecretStr,
) -> dict:
    title_terms, category_terms = _terms(title), _terms(category)
    if not title_terms and not category_terms:
        return {"suggestion": None, "confidence": None, "needs_review": True}

    brands = {products[s][0] for s in (rule_slug, current_slug) if s in products}
    terms = set(title_terms + category_terms)
    likely = [rule_slug, current_slug]
    if terms.intersection({"chatgpt", "gpt", "codex", "openai", "plus", "free"}) or "OpenAI" in brands:
        likely.extend(_HINTS)
    # Prefer the two existing interpretations, then plans of the same brand.
    likely.extend(s for s, (brand, _) in products.items() if brand in brands or brand.casefold() in terms)
    slugs = list(dict.fromkeys(s for s in likely if s in products and canonical_product_slug(s) == s))[:12]
    if not slugs:
        return {"suggestion": None, "confidence": None, "needs_review": True}
    options = {f"p{i}": slug for i, slug in enumerate(slugs)}
    criteria = {label: _HINTS.get(slug, products[slug][1]) for label, slug in options.items()}
    criteria["other"] = "Insufficient evidence, a different brand or none of these products."
    payload = {
        "model": "jev-latest",
        "state": json.dumps({"title_terms": title_terms, "category_terms": category_terms}, ensure_ascii=False),
        "questions": {"plan": {
            "type": "choice",
            "instructions": "Which product is sold? Use the ordered Chinese title terms first. Ignore optional extras and login instructions. Choose other when unclear.",
            "criteria": criteria,
        }},
    }
    try:
        with httpx.Client(timeout=httpx.Timeout(8.0, connect=3.0), follow_redirects=False, trust_env=False) as client:
            response = client.post(
                "https://llmp.org/v1/systemone",
                headers={"Authorization": f"Bearer {key.get_secret_value().strip()}"},
                json=payload,
            )
            response.raise_for_status()
            answer = _Choice.model_validate(response.json()["answers"]["plan"])
            if answer.choice not in criteria:
                raise ValueError("Unrecognized choice")
    except (httpx.HTTPError, KeyError, TypeError, ValueError):
        raise ReviewUnavailable from None
    selected = options.get(answer.choice)
    return {
        "suggestion": selected,
        "confidence": answer.confidence,
        "needs_review": not selected or answer.confidence < 0.85 or selected != rule_slug or selected != current_slug,
    }
