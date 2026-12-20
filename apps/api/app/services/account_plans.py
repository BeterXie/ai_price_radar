"""Account tiers shared by ingestion and admin reclassification.

Model names and delivery forms are not account tiers. Resolve from the title
first; a broad shop category must never override an explicit SKU variant.
"""
from __future__ import annotations

import re

SUBSCRIPTION_MARKERS = ("会员", "订阅", "套餐", "代充", "直充", "月卡", "年卡", "日卡", "subscription")

# Merchant titles keep their original spelling; catalog identifiers use one tier.
LEGACY_PLAN_ALIASES = {
    "chatgpt-pro-5x": "chatgpt-pro-100",
    "chatgpt-pro-20x": "chatgpt-pro-200",
}
CATALOG_IMPORT_LOCK_KEY = 0x415052494D504F52


def canonical_product_slug(slug: str) -> str:
    value = slug.strip().casefold()
    return LEGACY_PLAN_ALIASES.get(value, value)


# Existing service products use stable slugs, but do not belong to the OpenAI brand filter.
CHATGPT_ACCESS_SERVICE_PRODUCT = (
    "chatgpt-access-service", "接码 / 验证", "OpenAI / ChatGPT 接码",
    "适用于 ChatGPT / OpenAI 的注册验证、手机号接码与开通服务", "service",
    "聚合明确用于 ChatGPT 或 OpenAI 的手机接码、验证与开通服务公开报价。",
)


# Auxiliary catalog products are deliberately separate from AI account plans.
# They must never become AI subscriptions because of supported-service names.
AUXILIARY_PRODUCTS = [
    ("email-gmail", "邮箱", "Gmail / Google 邮箱", "Gmail、Google 邮箱与相关账号交付", "account", "聚合 Gmail / Google 邮箱公开报价，保留账号形态、收件能力和质保信息。"),
    ("email-outlook", "邮箱", "Outlook / Hotmail 邮箱", "Outlook、Hotmail / Microsoft 邮箱交付", "account", "聚合 Outlook / Hotmail 邮箱公开报价，保留账号形态、收件能力和质保信息。"),
    ("email-education", "邮箱", "教育邮箱", "Edu、教育或学校邮箱交付", "account", "聚合教育邮箱公开报价，保留学校域名、有效期和使用限制信息。"),
    ("email-icloud", "邮箱", "iCloud 邮箱", "iCloud / Apple 邮箱交付", "account", "聚合 iCloud 邮箱公开报价，保留收件、分裂和有效期等原始说明。"),
    ("email-account", "邮箱", "其他邮箱", "域名、企业及其他邮箱交付", "account", "聚合未能归入具体服务商的邮箱公开报价。"),
    ("verification-google", "接码 / 验证", "Google / Gemini 验证", "Google、Gmail 或 Gemini 的短信验证与接码", "service", "聚合明确面向 Google、Gmail 或 Gemini 的验证与接码服务。"),
    ("verification-claude", "接码 / 验证", "Claude / Anthropic 验证", "Claude 或 Anthropic 的短信验证与接码", "service", "聚合明确面向 Claude 或 Anthropic 的验证与接码服务。"),
    ("verification-cursor", "接码 / 验证", "Cursor 验证", "Cursor 的短信验证与接码", "service", "聚合明确面向 Cursor 的验证与接码服务。"),
    ("verification-social", "接码 / 验证", "社媒验证", "Instagram、Threads、Facebook、TikTok、Discord 等社媒验证", "service", "聚合明确面向社交平台的短信验证、接码和验证服务。"),
    ("verification-paypal", "接码 / 验证", "PayPal 验证", "PayPal 的短信验证与接码", "service", "聚合明确面向 PayPal 的验证与接码服务。"),
    ("verification-general", "接码 / 验证", "通用接码", "未指定目标平台的短信、手机号和验证码服务", "service", "聚合未指定目标平台的通用验证与接码服务。"),
    ("verification-kyc", "接码 / 验证", "真人 / KYC 验证", "真人、实名和 KYC 验证服务", "service", "聚合真人、实名和 KYC 相关验证服务，并保留原始说明。"),
    ("virtual-card", "虚拟卡", "虚拟卡", "VISA、MasterCard、VCC 和预付虚拟卡", "card", "聚合虚拟卡和预付卡公开报价，保留地区、额度、有效期和使用限制。"),
    ("gift-card", "礼品卡", "礼品卡", "Apple、平台及通用礼品卡", "card", "聚合礼品卡和充值卡公开报价，保留面额、地区和兑换限制。"),
    ("social-media-account", "社媒账号", "社媒账号", "Instagram、Facebook、TikTok、Discord、Telegram 等账号", "account", "聚合社交媒体账号公开报价，保留地区、养号、2FA 和质保说明。X 普通账号沿用 X 品牌下的独立分类。"),
    ("apple-id-account", "Apple ID", "Apple ID / 苹果账号", "Apple ID 与苹果账号交付", "account", "聚合 Apple ID 公开报价，保留地区、独享、资料修改和质保说明。"),
    ("vps", "VPS", "VPS / 云服务器", "VPS、轻量服务器和云主机服务", "service", "聚合 VPS、轻量服务器和云主机公开报价，保留配置、带宽、流量和周期。"),
]


AUXILIARY_DELIVERY_TYPES = {
    "email-gmail": "finished_account",
    "email-outlook": "finished_account",
    "email-education": "finished_account",
    "email-icloud": "finished_account",
    "email-account": "finished_account",
    "verification-google": "verification_service",
    "verification-claude": "verification_service",
    "verification-cursor": "verification_service",
    "verification-social": "verification_service",
    "verification-paypal": "verification_service",
    "verification-general": "verification_service",
    "verification-kyc": "verification_service",
    "virtual-card": "virtual_card",
    "gift-card": "gift_card",
    "social-media-account": "finished_account",
    "apple-id-account": "finished_account",
    "vps": "hosting_service",
}


def is_auxiliary_product(slug: str) -> bool:
    """Mailboxes, verification/SMS services, cards and similar supporting goods.

    Search demotes these for brand queries: a Gmail account or a Gemini SMS
    verification is not what someone typing "gemini" is comparing.
    """
    return (
        slug in AUXILIARY_DELIVERY_TYPES
        or slug == CHATGPT_ACCESS_SERVICE_PRODUCT[0]
        or slug.endswith("-access-service")
        or slug.startswith(("verification-", "email-"))
    )


# Existing public slugs remain identifiers; their labels describe the actual plan.
PLAN_PRODUCTS = [
    ("chatgpt-pro", "OpenAI", "ChatGPT Pro（档位未注明）", "未注明 Pro 100 / 200 / 500；不猜测档位"),
    ("chatgpt-pro-100", "OpenAI", "ChatGPT Pro 100", "合并 Pro 100 与旧称 Pro 5x 的订阅报价"),
    ("chatgpt-pro-200", "OpenAI", "ChatGPT Pro 200", "合并 Pro 200 与旧称 Pro 20x 的订阅报价"),
    ("chatgpt-pro-500", "OpenAI", "ChatGPT Pro 500", "官方 $500/月档位"),
    ("chatgpt-pro-5x", "OpenAI", "ChatGPT Pro 5x（旧标记）", "仅有商家 5x 标记，尚不能确认当前官方档位"),
    ("chatgpt-pro-20x", "OpenAI", "ChatGPT Pro 20x（旧标记）", "仅有商家 20x 标记，尚不能确认当前官方档位"),
    ("chatgpt-business", "OpenAI", "ChatGPT Business", "Business / 原 Team 团队套餐"),
    ("chatgpt-edu", "OpenAI", "ChatGPT Edu", "明确标注 Edu 的教育套餐"),
    ("chatgpt-enterprise", "OpenAI", "ChatGPT Enterprise", "企业套餐"),
    ("claude-pro", "Claude", "Claude Pro", "Pro 个人套餐；不等同于 Max 5x"),
    ("claude-max-5x", "Claude", "Claude Max 5x", "Max 5x 用量档位"),
    ("claude-pro-20x", "Claude", "Claude Max 20x", "Max 20x 用量档位"),
    ("claude-max", "Claude", "Claude Max（倍率未注明）", "不猜测 5x / 20x"),
    ("claude-enterprise", "Claude", "Claude Enterprise", "企业套餐"),
    ("claude-subscription", "Claude", "Claude 订阅（等级未注明）", "已标注订阅，但不能确认具体套餐"),
    ("gemini-plus", "Gemini", "Google AI Plus", "Google AI Plus 账号套餐"),
    ("gemini-pro", "Gemini", "Google AI Pro", "Google AI Pro 账号套餐；不是 Pro 模型名"),
    ("gemini-ultra", "Gemini", "Google AI Ultra（倍率未注明）", "Ultra 套餐；不猜测倍率"),
    ("gemini-ultra-5x", "Gemini", "Google AI Ultra 5x", "明确标注 Ultra 5x"),
    ("gemini-ultra-20x", "Gemini", "Google AI Ultra 20x", "明确标注 Ultra 20x"),
    ("gemini-subscription", "Gemini", "Google AI 订阅（等级未注明）", "不能仅凭 Google One AI 推断等级"),
    ("gemini-advanced", "Gemini", "Gemini Advanced（历史名称）", "保留明确 Advanced 标记；不推断当前套餐权益"),
    ("grok-heavy", "Grok", "SuperGrok Heavy", "独立于 SuperGrok 的 Heavy 套餐"),
    ("grok-plus", "Grok", "Grok Plus", "Plus 套餐"),
    ("grok-premium", "Grok", "Grok Premium", "Premium 套餐"),
    ("grok-plan-super", "Grok", "Grok Super", "Super 套餐；不等同于旧 SuperGrok"),
    ("grok-ultra", "Grok", "Grok Ultra", "Ultra 套餐"),
    ("grok-team", "Grok", "Grok Teams", "Teams 团队套餐"),
    ("grok-enterprise", "Grok", "Grok Enterprise", "Enterprise 企业套餐"),
    ("grok-subscription", "Grok", "Grok 订阅（等级未注明）", "已标注订阅，但不能确认具体套餐"),
    ("x-subscription-plus", "X", "The X Subscription Plus", "X / Grok / Cursor 统一订阅 Plus"),
    ("x-subscription-premium", "X", "The X Subscription Premium", "统一订阅 Premium；区别于原 X Premium"),
    ("x-subscription-super", "X", "The X Subscription Super", "X / Grok / Cursor 统一订阅 Super"),
    ("x-subscription-ultra", "X", "The X Subscription Ultra", "X / Grok / Cursor 统一订阅 Ultra"),
    ("x-subscription-teams", "X", "The X Subscription Teams", "统一订阅团队套餐"),
    ("x-subscription-enterprise", "X", "The X Subscription Enterprise", "统一订阅企业套餐"),
    ("cursor-pro-plus", "Cursor", "Cursor Pro+", "Pro Plus 个人套餐"),
    ("cursor-ultra", "Cursor", "Cursor Ultra", "Ultra；套餐版本以来源说明为准"),
    ("cursor-plus", "Cursor", "Cursor Plus", "Plus 套餐"),
    ("cursor-premium", "Cursor", "Cursor Premium", "Premium 套餐"),
    ("cursor-super", "Cursor", "Cursor Super", "Super 套餐"),
    ("cursor-business", "Cursor", "Cursor Teams / Business", "团队席位；区别于个人套餐"),
    ("cursor-enterprise", "Cursor", "Cursor Enterprise", "企业套餐"),
    ("cursor-subscription", "Cursor", "Cursor 订阅（等级未注明）", "不把日卡或未注明等级的订阅当作 Pro"),
    ("muse-subscription", "MUSE", "Muse AI 订阅（等级未注明）", "商家声明的订阅；官方等级尚未核实"),
    ("jev-subscription", "JEV", "JEV 订阅（等级未注明）", "商家声明的订阅；官方等级尚未核实"),
]


def product_definitions(definitions: list[tuple]) -> list[tuple]:
    result = {row[0]: row for row in definitions}
    for slug, brand, name, subtitle in PLAN_PRODUCTS:
        result[slug] = (slug, brand, name, subtitle, "subscription", f"聚合 {name} 的公开报价。{subtitle}。")
    for row in AUXILIARY_PRODUCTS:
        result[row[0]] = row
    result["chatgpt-access-service"] = CHATGPT_ACCESS_SERVICE_PRODUCT
    result["chatgpt-k12"] = (
        "chatgpt-k12", "OpenAI", "ChatGPT K12（商家标记）", "商家 K12 标签；不等同于 Business / Edu",
        "subscription", "保留明确标注 K12 的商家报价；该标签不代表已核验的官方套餐。",
    )
    for brand, label in (("muse", "MUSE"), ("jev", "JEV")):
        for suffix, name, kind, subtitle in (
            ("account", "账号", "account", "基础账号、成品号；不按附带模型或 Token 数推断套餐"),
            ("api-credit", "API Key / 额度", "api", "API Key 与额度商品；不等同于账号订阅"),
            ("invite", "邀请码 / 激活码", "service", "邀请或激活类商品；不等同于付费订阅"),
            ("access-service", "验证 / 接码", "service", "明确用于该品牌的验证与接码服务"),
        ):
            slug = f"{brand}-{suffix}"
            category = "接码 / 验证" if suffix == "access-service" else label
            result[slug] = (slug, category, f"{label} {name}", subtitle, kind, f"聚合 {label} {name}的公开报价。{subtitle}。")
    return list(result.values())


def _word(text: str, word: str) -> bool:
    return bool(re.search(rf"(?<![a-z0-9])(?:{word})(?![a-z0-9])", text, re.I))


# "(原Heavy)" or "原30刀老Super" names the plan's former label, not the sold tier.
FORMER_GROK_PLAN_RE = re.compile(
    r"原\s*(?:\d+\s*(?:刀|美元|美金|\$)\s*)?(?:老\s*)?"
    r"(?:super\s*grok|grok\s*(?:heavy|super|premium|plus|ultra)|heavy|super|premium|plus|ultra)"
)


GEMINI_MODEL_VERSION_RE = re.compile(r"gemini\s*\d+(?!\d|\s*(?:个月|年|天|周))")
GEMINI_NEGATED_MULTIPLIER_RE = re.compile(
    r"(?:不支持|不能|不可|无法|不含|不是|非|无)[^，,。；;()（）【】]{0,16}?(?:(?:20|5)\s*(?:x|倍)|(?<![a-z0-9])x\s*(?:20|5))(?![\d.])"
)
GEMINI_PLAN_COMMERCE_WORDS = (*SUBSCRIPTION_MARKERS, "成品", "充值", "卡充", "卡冲", "卡密", "cdk", "季卡", "半年卡", "续费", "家庭组")


def _has_gemini_plan_commerce(text: str) -> bool:
    return any(word in text for word in GEMINI_PLAN_COMMERCE_WORDS) or bool(
        re.search(r"(?<!\d)(?:1|3|6|12|18)\s*个月|(?<!\d)1\s*年|一个月|三个月|半年|一年", text)
    )


def _is_gemini_auth_only(text: str) -> bool:
    if "仅认证" in text:
        return True
    return "学生认证" in text and not any(word in text for word in ("绑卡一条龙", "包绑卡", "含绑卡", "成品", "直充", "直冲", "代充"))


_NEGATED_ACCOUNT_TIER_RE = re.compile(
    r"(?:非|不是|并非|不含|不包含|不带|无)\s*"
    r"(?:(?:claude|cursor|gemini|grok)\s*)?"
    r"(?:team(?:s)?|business|enterprise|max\s*(?:5\s*[x×倍]|20\s*[x×倍])?|ultra(?:\s*(?:(?:5|20)\s*[x×倍]|x\s*(?:5|20)))?|20\s*[x×倍]|5\s*[x×倍]|pro\+|pro\s*plus|pro|plus|super|heavy|拼车)",
    re.IGNORECASE,
)
_SUPPORT_TEAM_PHRASE_RE = re.compile(
    r"(?:售后|客服|技术|运营|专业|官方|人工|服务|支持|维护|研发|指导)\s*团队",
    re.IGNORECASE,
)
_FORMER_GEMINI_PLAN_RE = re.compile(
    r"[（(]?\s*原\s*(?:名\s*)?(?:gemini\s*)?advanced\s*[）)]?",
    re.IGNORECASE,
)


def _tier(brand: str, text: str) -> str | None:
    text = _SUPPORT_TEAM_PHRASE_RE.sub(" ", text)
    text = _NEGATED_ACCOUNT_TIER_RE.sub(" ", text)
    if brand == "gemini":
        without_former = _FORMER_GEMINI_PLAN_RE.sub(" ", text)
        if re.search(r"(?<![a-z0-9])(?:plus|pro|ultra)(?![a-z])", without_former, re.I):
            text = without_former
    if brand in ("claude", "cursor", "grok"):
        if _word(text, "enterprise") or "企业版" in text:
            return f"{brand}-enterprise"
        if _word(text, "team(?:s)?|business") or any(x in text for x in ("团队版", "团队套餐", "团队会员")):
            return {"claude": "claude-team", "cursor": "cursor-business", "grok": "grok-team"}[brand]
    if brand == "claude":
        is_credit = any(w in text for w in ("额度", "余额")) or _word(text, "api|apikey|token|key")
        if re.search(r"(?<!\d)(?:20\s*(?:x|倍)|x\s*20)(?!\d)", text) or (
            not is_credit
            and re.search(r"(?<!\d)200\s*(?:刀|美元|美金|usd|\$)(?!\d)|(?:\$|usd\s*)200(?!\d)", text, re.I)
        ):
            return "claude-pro-20x"
        if re.search(r"(?<!\d)(?:5\s*(?:x|倍)|x\s*5)(?!\d)", text) or (
            not is_credit
            and re.search(r"(?<!\d)100\s*(?:刀|美元|美金|usd|\$)(?!\d)|(?:\$|usd\s*)100(?!\d)", text, re.I)
        ):
            return "claude-max-5x"
        if _word(text, "max"):
            return "claude-max"
        if _word(text, "pro"):
            return "claude-pro"
    elif brand == "gemini":
        if _word(text, "advanced"):
            return "gemini-advanced"
        if _is_gemini_auth_only(text):
            return None
        mult_text = GEMINI_NEGATED_MULTIPLIER_RE.sub(" ", text)
        has_20x = bool(re.search(r"(?<![\d.])20\s*(?:x|倍)(?![\d.])|(?:(?<![a-z0-9])|(?<=ultra))x\s*20(?![\d.])", mult_text))
        has_5x = bool(re.search(r"(?<![\d.])5\s*(?:x|倍)(?![\d.])|(?:(?<![a-z0-9])|(?<=ultra))x\s*5(?![\d.])", mult_text))
        has_ultra = bool(re.search(r"(?:(?<=gemini)|(?<![a-z0-9]))(?:ultra|ulrta|ultar)(?=[0-9]|(?![a-z]))", text))
        has_pro = bool(re.search(r"(?:(?<=gemini)|(?<![a-z0-9]))pro(?![a-z])", text))
        has_plus = bool(re.search(r"(?:(?<=gemini)|(?<![a-z0-9]))plus(?![a-z])", text))
        plan_commerce = _has_gemini_plan_commerce(text)
        # Explicit Ultra 5x/20x multiplier plans (including typos/compact spellings like
        # "geminiultra20x", "Gemini Ultra Antigravity X20", "Gemini ulrta20x家庭组").
        if has_ultra and (has_20x or has_5x) and "模型" not in text:
            return "gemini-ultra-20x" if has_20x else "gemini-ultra-5x"
        # "Gemini 5x 100刀套餐" / "Gemini AI 5X 会员充值" / "Gemini 20x家庭组"
        if (has_20x or has_5x) and "模型" not in text and (
            plan_commerce or bool(re.search(r"(?:google|gemini)\s*ai|(?<![\d.])(?:100|200)\s*(?:刀|美元|美金|\$)", text))
        ):
            return "gemini-ultra-20x" if has_20x else "gemini-ultra-5x"
        official_plan = re.search(
            r"google\s*(?:one\s*)?ai\s*(?:plus|pro|ultra)(?![a-z])|(?:gemini\s*)?ultra\s*(?:(?:5|20)\s*(?:x|倍)|x\s*(?:5|20))(?![a-z0-9.])",
            mult_text,
        )
        # Gemini Pro / Ultra also name models. A model version or bare model
        # access does not establish a Google AI account subscription.
        is_model_version = bool(GEMINI_MODEL_VERSION_RE.search(text))
        if not official_plan and (is_model_version or "模型" in text or not plan_commerce):
            return None
        if has_ultra:
            if has_20x:
                return "gemini-ultra-20x"
            if has_5x:
                return "gemini-ultra-5x"
            return "gemini-ultra"
        if has_plus:
            return "gemini-plus"
        # "Gemini 2.5 Pro" names a model, not a subscription.
        if re.search(r"google\s*(?:one\s*)?ai\s*pro|gemini\s*pro(?![a-z])", text) or (
            not is_model_version and has_pro and plan_commerce
        ):
            return "gemini-pro"
    elif brand == "grok":
        if re.search(r"(?:(?<=super)|(?<![a-z0-9]))heavy(?![a-z0-9])", text):
            return "grok-heavy"
        if "旧版" in text and re.search(r"(?<![a-z0-9])super(?![a-z])", text):
            # The retired $30 SuperGrok is sold as "旧版 Super".
            return "grok-super"
        # The first tier named is the sold plan; "原 Gr0k Super" is a former
        # name and "Super Grok Ultra" names the Ultra tier, not SuperGrok.
        candidates = []
        for index, (pattern, slug) in enumerate((
            (r"super\s*gro(?:k)?(?![a-z])(?!\s*[【\[(（]?\s*(?:grok\s*)?(?:ultra|premium|plus)(?![a-z]))", "grok-super"),
            (r"grok\s*super(?![a-z])", "grok-plan-super"),
            (r"(?<![a-z0-9])ultra(?![a-z])", "grok-ultra"),
            (r"(?<![a-z0-9])premium(?![a-z])", "grok-premium"),
            (r"(?<![a-z0-9])plus(?![a-z])", "grok-plus"),
            (r"(?<![a-z0-9])super(?!\s*gro)(?![a-z])", "grok-plan-super"),
        )):
            match = re.search(pattern, text)
            if match:
                candidates.append((match.start(), index, slug))
        if candidates:
            return min(candidates)[2]
    elif brand == "cursor":
        if _word(text, "ultra"):
            return "cursor-ultra"
        if re.search(r"(?<![a-z])pro\s*(?:\+|plus)(?![a-z])", text):
            return "cursor-pro-plus"
        for word in ("premium", "super", "plus", "pro"):
            if _word(text, word):
                return f"cursor-{word}"
    if brand in ("claude", "cursor") and "团队" in text:
        return {"claude": "claude-team", "cursor": "cursor-business"}[brand]
    return None


def account_plan(brand: str, title: str, category: str, description: str = "") -> str | None:
    title = title.replace("×", "x").replace("✖", "x")
    category = category.replace("×", "x").replace("✖", "x")
    if brand == "grok":
        without_former = FORMER_GROK_PLAN_RE.sub(" ", title)
        if _tier(brand, without_former):
            title = without_former
    # Do not promote free / upgrade-ready accounts or auth-only services via category/description.
    if any(x in title for x in ("底号", "可升级", "不含会员", "未订阅", "不含订阅", "不带订阅", "免费账号", "免费账户", "普通账号", "普通帐号", "普号", "白号")) or re.search(r"(?<!到期)无订阅", title) or _word(title, "free|hobby"):
        return f"{brand}-account"
    if brand == "gemini" and _is_gemini_auth_only(title):
        return "gemini-account"
    explicit = None
    if " · " in title:
        prefix, variant = title.rsplit(" · ", 1)
        prefix = prefix.strip()
        variant = variant.strip()
        if variant:
            explicit = _tier(brand, variant)
            if (
                explicit is None
                and brand == "gemini"
                and prefix
                and _has_gemini_plan_commerce(prefix)
                and "模型" not in prefix
                and not GEMINI_MODEL_VERSION_RE.search(prefix)
            ):
                # Short SKU suffix (e.g. "Gemini Ultra 5x/20x 会员充值 · 5x") inherits
                # subscription commerce context without competing tiers from the parent title.
                explicit = _tier(brand, f"{variant} 订阅")
    if explicit is None:
        explicit = _tier(brand, title)
    if brand == "gemini" and explicit is None and (
        GEMINI_MODEL_VERSION_RE.search(title) or re.search(r"gemini\s*(?:pro|ultra|flash)(?![a-z])", title)
    ):
        # An explicit model SKU must not be promoted by a broad paid category
        # or a generic marketing description after title matching declined it.
        if any(word in title for word in SUBSCRIPTION_MARKERS):
            return "gemini-subscription"
        return "gemini-account"
    explicit = explicit or _tier(brand, category)
    if explicit:
        return explicit
    # Descriptions may describe a single SKU; generic feature lists must not
    # promote an otherwise unidentified account to a paid tier.
    brands = [name for name in ("claude", "gemini", "grok", "cursor", "chatgpt") if name in description]
    if brands == [brand] and any(word in description for word in ("本商品", "商品内容", "会员", "订阅", "成品", "subscription")):
        described = _tier(brand, description)
        if described:
            return described
    if any(word in title for word in (*SUBSCRIPTION_MARKERS, "google one ai")):
        return f"{brand}-subscription"
    return None


def merge_legacy_plan_offers(db, products: dict, offer_model) -> int:
    """Rename catalog membership without reclassifying or refreshing an offer."""
    from sqlalchemy import update

    db.flush()
    changed = 0
    for legacy_slug, canonical_slug in LEGACY_PLAN_ALIASES.items():
        legacy = products.get(legacy_slug)
        canonical = products.get(canonical_slug)
        if legacy is None or canonical is None:
            continue
        result = db.execute(
            update(offer_model)
            .where(offer_model.product_id == legacy.id)
            .values(product_id=canonical.id, updated_at=offer_model.updated_at)
        )
        changed += result.rowcount
        legacy.is_visible = False
    db.flush()
    return changed


def _lock_pending_plan_merge(db) -> None:
    """Use the publisher's transaction lock only while legacy data needs moving."""
    from sqlalchemy import select, text
    from ..models import Offer, Product, UserProductSubscription

    if db.get_bind().dialect.name != "postgresql":
        return
    legacy_ids = select(Product.id).where(Product.slug.in_(LEGACY_PLAN_ALIASES))
    pending = db.scalar(select(Product.id).where(
        Product.slug.in_(LEGACY_PLAN_ALIASES), Product.is_visible.is_(True),
    ).limit(1)) or db.scalar(select(Offer.id).where(Offer.product_id.in_(legacy_ids)).limit(1))
    pending = pending or db.scalar(select(UserProductSubscription.id).where(
        UserProductSubscription.product_slug.in_(LEGACY_PLAN_ALIASES),
    ).limit(1))
    canonical_count = len(list(db.scalars(select(Product.id).where(
        Product.slug.in_(LEGACY_PLAN_ALIASES.values()),
    ))))
    if pending or canonical_count < len(LEGACY_PLAN_ALIASES):
        db.execute(text("SELECT pg_advisory_xact_lock(:key)"), {"key": CATALOG_IMPORT_LOCK_KEY})


def _merge_legacy_plan_subscriptions(db) -> None:
    from sqlalchemy import select, update
    from sqlalchemy.exc import IntegrityError
    from ..models import CommunitySkill, UserProductSubscription

    for legacy_slug, canonical_slug in LEGACY_PLAN_ALIASES.items():
        legacy_subscriptions = list(db.scalars(select(UserProductSubscription).where(
            UserProductSubscription.product_slug == legacy_slug,
        ).order_by(UserProductSubscription.id).with_for_update()))
        for subscription in legacy_subscriptions:
            canonical_query = select(UserProductSubscription).where(
                UserProductSubscription.user_id == subscription.user_id,
                UserProductSubscription.product_slug == canonical_slug,
            ).with_for_update()
            if db.scalar(canonical_query) is not None:
                # An explicit follow of the new name keeps its settings unchanged.
                db.delete(subscription)
                continue
            try:
                with db.begin_nested():
                    db.execute(update(UserProductSubscription).where(
                        UserProductSubscription.id == subscription.id,
                        UserProductSubscription.product_slug == legacy_slug,
                    ).values(product_slug=canonical_slug, updated_at=UserProductSubscription.updated_at))
            except IntegrityError:
                # A concurrent POST may have inserted the canonical row after
                # the lookup; its explicit preferences still take precedence.
                if db.scalar(canonical_query) is None:
                    raise
                db.delete(subscription)
        db.execute(update(CommunitySkill).where(
            CommunitySkill.related_product_slug == legacy_slug,
        ).values(related_product_slug=canonical_slug, updated_at=CommunitySkill.updated_at))
    db.flush()


def ensure_account_plans(db) -> None:
    from sqlalchemy import select
    from ..models import Offer, Product

    _lock_pending_plan_merge(db)
    existing = {row.slug: row for row in db.scalars(select(Product))}
    for slug, brand, name, subtitle, kind, description in product_definitions([]):
        product = existing.get(slug)
        if product is None:
            product = Product(slug=slug)
            db.add(product)
            existing[slug] = product
        product.platform = brand
        product.display_name = name
        product.subtitle = subtitle
        product.product_type = kind
        product.description = description
        product.search_keywords = [brand, name]
        if slug == "chatgpt-pro":
            # Earlier seed/import code forcibly hid this category.
            product.is_visible = True
    if merge_legacy_plan_offers(db, existing, Offer):
        from .catalog import clear_price_trend_cache
        clear_price_trend_cache()
    _merge_legacy_plan_subscriptions(db)
