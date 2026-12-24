from __future__ import annotations

import hashlib
import html
from html.parser import HTMLParser
import re
from dataclasses import dataclass, field
from functools import lru_cache

if __package__:
    from .account_plans import AUXILIARY_DELIVERY_TYPES, account_plan
else:  # The isolated source detector packages these two modules together.
    from account_plans import AUXILIARY_DELIVERY_TYPES, account_plan


@dataclass(slots=True)
class Classification:
    slug: str | None
    tags: list[str]
    risk_flags: list[str]
    confidence: int
    delivery_type: str
    is_comparable: bool
    service_period: str
    warranty: str
    use_scenarios: list[str]
    item_fingerprint: str
    review_reasons: list[str] = field(default_factory=list)


BRAND_MARKERS = {
    "chatgpt": [
        "chatgpt", "chat gpt", "openai", "open ai", "oai", "gpt", "chat plus", "codex",
        "g free", "g-free", "gfree", "g*p free",
        "g-p-t", "g-pt", "gp t", "g-p·t", "g·p·t", "chat g", "chatg"
    ],
    "claude": ["claude", "克劳德"],
    "gemini": ["gemini", "google one ai", "google ai", "谷歌ai", "谷歌 ai"],
    "grok": ["supergrok", "super grok", "grok", "x.ai", "x ai", "xai", "super gro"],
    "x": ["x premium", "xpremium", "twitter", "推特", "x账号", "x 账号", "x帐号", "x 帐号", "x平台", "x 平台", "x account", "x subscription", "x 统一订阅", "x统一订阅", "x plus", "x super", "x ultra", "x teams", "x enterprise"],
    "cursor": ["cursor", "cursor ai", "cursor pro", "cursor business"],
    "muse": ["muse.ai", "muse ai", "muse"],
    "jev": ["jev"],
    # Recognize an explicitly sold unsupported brand before considering a
    # category or a description listing the models it can access.
    "perplexity": ["perplexity", "pplx"],
}

AUXILIARY_EMAIL_MARKERS = [
    "邮箱", "邮件", "email", "gmail", "outlook", "hotmail", "icloud", "ic邮箱",
    "微软邮箱", "谷歌邮箱", "谷歌邮件", "教育邮箱", "edu邮箱", "域名邮箱", "企业邮箱",
]
AUXILIARY_VERIFICATION_MARKERS = [
    "接码", "接马", "验证码", "短信验证", "手机验证", "短信接收", "接收验证码", "接收验证",
    "验证服务", "真人验证", "实名验证", "kyc", "提链", "扫码对接", "二维码生成",
]
AUXILIARY_VIRTUAL_CARD_MARKERS = [
    "虚拟卡", "virtual card", "virtualcard", "vcc", "预付卡", "0刀卡", "一刀卡", "0美元卡",
    "visa卡", "mastercard卡",
]
AUXILIARY_GIFT_CARD_MARKERS = ["礼品卡", "gift card", "giftcard", "充值卡"]
AUXILIARY_SOCIAL_MARKERS = [
    "instagram", "threads", "facebook", "tiktok", "discord", "telegram", "whatsapp", "社媒账号", "社交账号",
    "twitter", "推特", "小红书",
]
AUXILIARY_ACCOUNT_MARKERS = ["账号", "帐号", "成品", "普号", "老号", "白号", "满月白", "账号密码", "登录", "收件箱", "2fa"]
AUXILIARY_APPLE_ID_MARKERS = ["apple id", "appleid", "苹果id", "苹果账号", "苹果账户"]
AUXILIARY_VPS_MARKERS = ["vps", "云服务器", "轻量服务器", "云主机"]

CHATGPT_API_MARKERS = ["openai api", "open ai api", "gpt api", "api额度", "api 额度", "api余额", "api 余额", "api key", "apikey"]
OAI_API_RE = re.compile(r"(?<![a-z0-9])oai\s*(?:官方)?\s*api(?![a-z])")


def _has_chatgpt_api_marker(text: str) -> bool:
    return _contains(text, CHATGPT_API_MARKERS) or bool(OAI_API_RE.search(normalize_title(text)))
CHATGPT_K12_MARKERS = ["chatgpt team", "gpt team", "business", "k12", "团队", "车位", "母号", "自动拉", "团队邀请"]
CHATGPT_PRO_MARKERS = ["chatgpt pro", "gpt pro", "200刀"]
CHATGPT_PLUS_MARKERS = [
    "chatgpt plus", "gpt plus", "chat plus", "plus", "puls", "plsu",
    "codex plus", "codexplus", "codex plus账号", "codexplus账号", "codex独享", "codex 独享"
]
CHATGPT_GO_MARKERS = ["chatgpt go", "gpt go", "openai go", "go会员", "go订阅", "codex go", "go菲区", "go cdk"]
CHATGPT_FREE_MARKERS = [
    "chatgpt free", "gpt free", "g free", "g-free", "gfree",
    "codex free", "codex-free", "codexfree", "codex【free", "codex 【free",
    "free账号", "free号", "free 账号", "free 号", "免费账号", "普通账号", "普通号", "普号", "白号",
    "free账密", "free-账密", "free 账密", "free成品", "free 成品", "free底号", "free 底号",
    "outlook free", "icloud free", "gmail free", "yahoo free",
    "福利号", "资格号", "体验号",
    "可升级plus", "可升plus", "升级plus", "可开plus", "开plus专用", "开通plus专用", "开通plus必备", "升级专用", "plus底号", "好底号", "未绑卡",
    "不含plus", "不含 plus", "不是plus", "不是 plus", "非plus", "非 plus", "无plus", "无 plus"
]
CHATGPT_NON_PRODUCT_MARKERS = ["镜像站", "教程", "使用指南", "购买指南", "攻略", "授权神器", "自动化授权", "拿货交流群", "货源交流群"]
CHATGPT_AMBIGUOUS_CREDIT_MARKERS = ["刀额度", "美元额度"]
IMPLICIT_CHATGPT_MARKERS = ["成品", "半成品", "首登", "卡充", "官充"]
NON_TARGET_PLUS_MARKERS = [
    "百度", "网盘", "小红书", "加速器", "梯子", "夸克", "迅雷", "网易云音乐", "京东plus", "京东 plus",
    "youtube", "netflix", "spotify", "office", "wps",
    "steam", "notion", "disney", "duolingo", "wechat", "微信", "windsurf", "copilot", "poe",
    "midjourney", "suno", "capcut", "剪映", "canva", "adobe", "figma", "telegram", "tg",
]
PLATFORM_16688 = "16688"
RELAY_MARKERS = ["中转", "反代", "sub2api", "倍率", "分组"]
SHARED_POOL_MARKERS = ["号池", "共享池", "共享号", "拼车池", "拼车", "共享账号", "多人共享", "车位", "车号"]
TRIAL_MARKERS = ["日抛", "体验版", "体验号", "试用号", "小时号"]
NO_ACCOUNT_DELIVERY_MARKERS = ["不交付账号", "不提供账号", "不含账号", "没有账号", "无账号", "非账号交付"]
GENERIC_EMAIL_MARKERS = ["gmail", "谷歌邮箱", "谷歌邮件", "谷歌账号", "outlook", "hotmail", "icloud", "ic邮箱", "微软邮箱"]
CATEGORY_COMMERCE_MARKERS = [
    "plus", "pro", "team", "business", "max", "advanced", "ultra", "super", "heavy",
    "会员", "订阅", "代充", "直充", "充值", "接码", "接马", "实卡号码", "实卡", "号码",
    "提链", "提炼", "支付链接", "底号", "api", "key", "token", "额度", "成品", "账号", "首登"
]
CHATGPT_SERVICE_MARKERS = [
    "代接码", "代接马", "手机接码", "实卡接码", "一次性接码", "接码服务", "接码卡密", "纯接码", "接马服务",
    "短信代接", "代接短信", "接验证码", "接收验证码", "接收验证", "自助接收验证码", "短信验证", "手机验证", "提链", "扫码对接", "二维码生成",
    "cyber认证", "persona认证",
    "提炼", "代提链", "直卡支付链接", "支付链接", "卡头开通plus必备", "开通plus必备", "提炼cdk",
    "实卡号码", "无限接马", "无限接码", "一次性接马"
]
CHATGPT_PRODUCT_MARKERS = [
    "成品", "半成品", "账号", "已注册", "会员", "订阅", "代充", "直充", "充值", "白号", "普号",
    "邮箱直登", "重置号", "反代", "已接码", "已接马", "已接🐎",
    "未接码", "未接马", "未接🐎", "免接码", "免接马", "账密", "发货格式", "直登", "原生支付",
    "独享", "自用", "直卡", "新号", "首登"
]
CHATGPT_EXPLICIT_PRODUCT_MARKERS = [
    "成品", "半成品", "账号", "已注册", "会员", "充值", "代充", "直充", "卡密", "cdk", "兑换码",
    "重置号", "已接码", "已接马", "已接🐎", "未接码", "未接马"
]


SMS_STATUS_RE = re.compile(
    r"已接(?:长效|短效|实体|国外|美国)?[码马🐎]"
    r"|未接[码马🐎吗]"
    r"|免接[码马🐎]"
    r"|不接[码马🐎]"
    r"|无接[码马🐎]"
    r"|不用接[码马🐎]"
    r"|不要接[码马🐎]"
    r"|无须接[码马🐎]"
    r"|无需接[码马🐎]"
    r"|没(?:有)?接[码马🐎]"
    r"|[包含带]接[码马🐎]"
    r"|双[\s\-]?接[\s\-]?[码马🐎]"
    r"|需(?:要)?(?:自行)?(?:手机)?接[码马🐎](?:申诉)?"
    r"|自行接[码马🐎]"
    r"|邮箱(?:可)?接[码马🐎]"
    r"|可接[码马🐎]"
    r"|对接[码马🐎]"
    r"|接[码马🐎]\s*free"
)
PAYMENT_PHYSICAL_CARD_RE = re.compile(
    r"实卡(?:渠道|直绑|绑定|付款|支付|代付|代充|充值|开卡|开通|自充|官充|手搓|独享)"
    r"|(?:银行|物理|越南|美国|美区|日区|港卡|实体银行|正规)实卡"
)
SUPPORT_TEAM_RE = re.compile(
    r"(?:售后|客服|技术|运营|专业|官方|人工|服务|支持|维护|研发|指导)\s*团队"
    r"|(?:退出|加入过|切回个人|离开)\s*team"
)
NEGATED_TIER_RE = re.compile(
    r"(?:非|不是|并非|不含|不包含|不带|除|不是真)\s*"
    r"(?:(?:chatgpt|gpt|openai|claude|cursor|gemini|grok)\s*)?"
    r"(?:team|business|k12|edu|enterprise|pro\s*(?:100|200|500|5\s*[x×倍]|20\s*[x×倍]|50\s*[x×倍])?|(?:100|200|500)\s*(?:刀|美元|美金|\$)\s*pro|max\s*(?:5\s*[x×倍]|20\s*[x×倍])?|ultra(?:\s*(?:(?:5|20)\s*[x×倍]|x\s*(?:5|20)))?|20\s*[x×倍]|5\s*[x×倍]|拼车)",
    re.IGNORECASE,
)
URL_TEXT_RE = re.compile(r"https?://[^\s<>\"'）)】\]]+", re.IGNORECASE)
_HTML_SKIP_TAGS = frozenset({"script", "style"})
_HTML_BREAK_TAGS = frozenset({"br", "p", "div", "li", "tr", "h1", "h2", "h3", "h4", "h5", "h6"})


class _ClassificationHTMLTextExtractor(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self._skip_depth = 0
        self._parts: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        lowered = tag.lower()
        if lowered in _HTML_SKIP_TAGS:
            self._skip_depth += 1
        elif lowered == "br" and self._skip_depth == 0:
            self._parts.append("\n")

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag.lower() in _HTML_BREAK_TAGS and self._skip_depth == 0:
            self._parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        lowered = tag.lower()
        if lowered in _HTML_SKIP_TAGS:
            if self._skip_depth > 0:
                self._skip_depth -= 1
        elif lowered in _HTML_BREAK_TAGS and self._skip_depth == 0:
            self._parts.append("\n")

    def handle_data(self, data: str) -> None:
        if self._skip_depth == 0 and data:
            self._parts.append(data)

    def text(self) -> str:
        return " ".join(self._parts)


def _strip_html_for_classification(value: str) -> str:
    """Convert raw HTML/CSS markup into plain text before brand/tier matching."""
    text = str(value or "")
    if "<" not in text and "&" not in text and "http" not in text.casefold():
        return text
    if "<" in text:
        parser = _ClassificationHTMLTextExtractor()
        parser.feed(text)
        parser.close()
        text = parser.text()
    else:
        text = html.unescape(text)
    text = URL_TEXT_RE.sub(" ", text)
    return text
SMS_ACTION_RE = re.compile(
    r"(?<![直对已未免不双可])接(?:(?:美国|英国|国外|海外|全球|国内|香港|台湾|日本|韩国|印尼|印度|越南|菲律宾|欧洲|实体|实卡|单次|一次|一次性|长效|短效|手机|短信|验证|辅助){0,2})[码马🐎]"
)
ATTACHED_ELIGIBILITY_RE = re.compile(
    r"(?:赠|赠送|附赠|送|附带|请?自带|自备|需自带|需要自带)[^，,。；;|｜\s]{0,6}资格号"
)
UPGRADE_CREDIT_RE = re.compile(r"可?升级抵扣")


def _strip_attached_eligibility(text: str) -> str:
    return ATTACHED_ELIGIBILITY_RE.sub(" ", text)


def _is_chatgpt_service(text: str) -> bool:
    without_status = SMS_STATUS_RE.sub(" ", normalize_title(text))
    without_status = PAYMENT_PHYSICAL_CARD_RE.sub(" ", without_status)
    if _contains(without_status, CHATGPT_SERVICE_MARKERS):
        return True
    return bool(SMS_ACTION_RE.search(without_status))


TAG_RULES = {
    "Team": ["team", "团队", "车位"],
    "Business": ["business"],
    "K12": ["k12"],
    "邀请": ["邀请", "自动拉", "拉入"],
    "母号": ["母号"],
    "子号": ["子号"],
    "成品号": ["成品号", "账号密码", "普号", "白号"],
    "已接码": ["已接码", "已接马", "已接🐎", "已绑手机", "已绑定手机"],
    "带RT": ["带rt", "含rt", "有rt", "带 rt"],
    "Sub2API": ["sub2api", "sub2", "cpa格式", "cpa"],
    "Codex": ["codex"],
    "代充": ["代充"],
    "直充": ["直充"],
    "卡密": ["卡密", "cdk", "兑换码"],
    "API": ["api", "apikey", "api key"],
    "自动发货": ["自动发货", "秒发"],
    "月付": ["月卡", "一个月", "1个月", "30天"],
    "年付": ["年卡", "一年", "12个月", "365天"],
}

RISK_RULES = {
    "无售后": ["无售后", "不售后", "售出不退"],
    "无质保": ["无质保", "不质保"],
    "仅首登保障": ["质保首登", "仅首登", "首登售后"],
    "账号密码交付": ["账号密码", "邮箱密码", "成品号"],
    "团队席位": ["团队邀请", "车位", "自动拉", "拉入团队"],
    "限制退款": ["买错不退", "不可退款", "售出不退"],
    "共享号池": SHARED_POOL_MARKERS,
    "中转服务": RELAY_MARKERS,
    "体验或日抛": TRIAL_MARKERS,
}

COMPARABLE_DELIVERY_TYPES = {
    "subscription_recharge",
    "finished_account",
    "semi_finished_account",
    "session_token",
    "team_seat",
    "card_code",
    "api_credit",
    "verification_service",
    "virtual_card",
    "gift_card",
    "hosting_service",
}


# Merchants hide brand names with zero-width characters or full-width Latin.
INVISIBLE_CHARS_RE = re.compile("[\u00ad\u200b-\u200f\u2060\ufeff]")
FULLWIDTH_ALNUM = {code: code - 0xFEE0 for code in range(0xFF10, 0xFF5B) if chr(code).isalnum()}


def _normalize_text(value: str) -> str:
    value = INVISIBLE_CHARS_RE.sub("", value).translate(FULLWIDTH_ALNUM).casefold()
    value = re.sub(r"[\s_\-—|/\\]+", " ", value)
    return re.sub(r"\s+", " ", value).strip()


# The same rules and description are normalized hundreds of times per item.
# Keep long descriptions out of the much larger rule and short-title cache.
_short_text = lru_cache(maxsize=1024)(_normalize_text)
_long_text = lru_cache(maxsize=32)(_normalize_text)


def normalize_title(value: str) -> str:
    text = str(value or "")
    if len(text) <= 256:
        return _short_text(text)
    if len(text) <= 16384:
        return _long_text(text)
    return _normalize_text(text)


def _extract(mapping: dict[str, list[str]], text: str) -> list[str]:
    result: list[str] = []
    for label, needles in mapping.items():
        if any(normalize_title(needle) in text for needle in needles):
            result.append(label)
    return result


def _contains(text: str, needles: list[str]) -> bool:
    norm = normalize_title(text)
    return any(normalize_title(needle) in norm for needle in needles)


def _active_verification_text(text: str) -> str:
    value = normalize_title(text)
    value = re.sub(r"(?:已|免|无需|不需|无需再)(?:完成|通过|过)?\s*(?:kyc|真人验证|实名验证)", "", value)
    value = SMS_STATUS_RE.sub(" ", value)
    return value


def _verification_category_targets(category_text: str) -> set[str]:
    targets: set[str] = set()
    if _contains(category_text, ["cursor"]):
        targets.add("cursor")
    if _contains(category_text, ["claude", "anthropic", "克劳德"]):
        targets.add("claude")
    if _contains(category_text, ["google", "gmail", "谷歌", "gemini"]):
        targets.add("google")
    if _contains(category_text, ["paypal"]):
        targets.add("paypal")
    if _contains(category_text, AUXILIARY_SOCIAL_MARKERS + ["meta", "tg"]):
        targets.add("social")
    return targets


def _classify_auxiliary_identity(
    title_text: str,
    category_text: str,
    description_text: str,
    brand: str | None,
) -> tuple[str, bool] | None:
    """Identify the item being sold; attachments and marketing are not identity."""
    # Descriptions commonly list payment methods, contact channels or supported
    # services. They cannot establish a new auxiliary product's identity.
    if brand in {"chatgpt", "codex"} and _implicit_free_account(title_text, category_text, description_text):
        return None
    if brand in {"chatgpt", "codex"} and "企业邮箱" not in title_text and re.search(r"(?<![a-z])(?:\d+\s*x\s*)?(?:team|business|plus|pro|go|k12)(?![a-z])", title_text):
        return None
    title = re.split(r"附赠|附带|赠送|兼送|附(?=[a-z])|可用于|适用于|用于|支持|只保证|[【\[(（][^】\])）]{0,20}注册.{0,20}专用|注册.{0,20}专用|(?:可|适合|支持)注册", title_text, maxsplit=1)[0]
    primary_brand = _first_title_brand(_strip_exclusions(title))
    account = _contains(title, ["成品", "账密", "普号", "老号", "白号", "账号密码"]) or bool(re.search(r"成\s*品(?:账)?号", title))
    email_product = _contains(title, ["邮箱", "邮件", "email"])
    phone_service = _contains(title, ["实卡", "手机号", "手机验证", "短信", "换号"]) or bool(
        re.search(r"(?:google|谷歌|gmail)\s*(?:邮箱)?\s*接[码马]", title)
    )
    verification = _active_verification_text(title)
    kyc = re.search(r"(?<![a-z])kyc(?![a-z])|真人验证|实名验证", verification)
    recharge = re.search(r"代充|直充|充值", title)
    if primary_brand and kyc and recharge and (
        recharge.start() < kyc.start()
        or re.search(r"(?:需(?:要)?|必须|强制|要求)[^，。|]{0,20}(?:kyc|真人验证|实名验证)", title)
    ):
        # A prerequisite or included check does not turn a subscription into a
        # separately sold verification service.
        return None
    if not account and (not email_product or phone_service) and not _contains(title, CHATGPT_NON_PRODUCT_MARKERS) and (
        _contains(verification, AUXILIARY_VERIFICATION_MARKERS) or bool(SMS_ACTION_RE.search(verification))
    ):
        if re.search(r"(?<![a-z])kyc(?![a-z])|真人验证|实名验证", verification):
            return "verification-kyc", True
        title_target = "gemini" if re.search(r"google|gmail|谷歌", title) else None
        if primary_brand is None and title_target is None:
            if _contains(title, ["所有app", "全平台", "通用", "任意", "各平台", "多平台", "全业务", "全项目"]) or len(_verification_category_targets(category_text)) >= 2:
                return "verification-general", True
        target = primary_brand or title_target or brand
        services = {
            "claude": "verification-claude", "cursor": "verification-cursor",
            "gemini": "verification-google", "muse": "muse-access-service",
            "jev": "jev-access-service", "x": "verification-social",
        }
        if target == "chatgpt":
            # Existing OpenAI rules distinguish accounts and payment helpers.
            return None
        if target in services:
            return services[target], True
        identity = title if re.search(r"google|gmail|谷歌|paypal|anthropic|instagram|facebook|threads|tiktok|discord|telegram", title) else category_text
        if _contains(identity, ["google", "gmail", "谷歌"]):
            return "verification-google", True
        if "anthropic" in identity:
            return "verification-claude", True
        if "paypal" in identity:
            return "verification-paypal", True
        if _contains(identity, AUXILIARY_SOCIAL_MARKERS + ["meta"]):
            return "verification-social", True
        return "verification-general", True

    # Prefer explicit item nouns over incidental AI names in card restrictions
    # or server deployment examples, while preserving an AI item sold first.
    for slug, markers in (
        ("gift-card", AUXILIARY_GIFT_CARD_MARKERS),
        ("virtual-card", AUXILIARY_VIRTUAL_CARD_MARKERS),
        ("vps", AUXILIARY_VPS_MARKERS),
        ("apple-id-account", AUXILIARY_APPLE_ID_MARKERS),
    ):
        positions = [
            match.start()
            for marker in markers
            for match in re.finditer(
                (r"(?<!\d)" if marker == "0刀卡" else "")
                + re.escape(normalize_title(marker))
                + (r"(?!密|冲|充)" if marker == "充值卡" else ""),
                title,
            )
        ]
        if slug == "virtual-card" and primary_brand and _contains(title, ["账号", "帐号", "成品号"]) and re.search(r"卡(?:支付|过验证)", title):
            continue
        brand_positions = [_brand_position(title, primary_brand, marker) for marker in BRAND_MARKERS.get(primary_brand, [])]
        brand_positions = [position for position in brand_positions if position >= 0]
        if positions:
            prefix = title[:min(positions)]
            sold_ai_item = bool(primary_brand) and (
                _contains(prefix, ["账号", "成品", "会员", "订阅", "代充", "直充"])
                or bool(re.search(r"(?<![a-z])(?:plus|pro|max|ultra|premium|team)(?![a-z])", prefix))
            )
            if not sold_ai_item or not brand_positions or min(positions) < min(brand_positions):
                return slug, True

    if _contains(category_text, AUXILIARY_APPLE_ID_MARKERS) and re.search(r"(?:id|商店)\s*(?:账号|帐号)", title):
        return "apple-id-account", True
    social = _contains(title, AUXILIARY_SOCIAL_MARKERS) or bool(re.search(r"(?<![a-z0-9])x\s*(?:账号|帐号)", title))
    if not social and brand is None and _contains(category_text, ["telegram", "电报账号", "电宝账号"]):
        social = True
    if social and primary_brand != "x" and _contains(title, AUXILIARY_ACCOUNT_MARKERS):
        if primary_brand not in (None, "x") or re.search(r"premium|subscription|twitter blue|蓝标|蓝v|会员", title):
            return None
        return "social-media-account", True

    email_noun = _contains(title, ["邮箱", "邮件", "email"])
    email_provider = _contains(title, ["gmail", "outlook", "hotmail", "icloud", "谷歌账号"])
    # These titles name the account first and describe the registration email afterwards.
    if re.match(r"^(?:【[^】]+】\s*)?id\s*[账帐]号", title) and re.search(r"可下(?:载)?\s*app", title):
        return "apple-id-account", True
    if re.match(r"^gro(?:\s|[|｜])", title) and "邮箱注册" in title and _contains(title, ["普通号", "普号"]):
        if brand == "grok" or re.match(r"^gr[0o]k?(?:\s|$)", category_text):
            return "grok-account", True
    if re.search(r"(?:github|netflix|spotify|microsoft teams|wps|百度网盘)\s*[^，。|]{0,20}(?:账号|帐号|会员|订阅)", title):
        return None
    if primary_brand or (brand and not email_noun and not email_provider):
        return None
    # Preserve implicit Plus account titles such as “谷歌邮件 成品 Plus”.
    if brand == "chatgpt" and _contains(title, ["plus", "puls", "plsu"]) and _contains(title, ["成品", "首登", "原生支付"]):
        return None
    if not (email_noun or email_provider and _contains(title, AUXILIARY_ACCOUNT_MARKERS)):
        return None
    if _contains(title, ["资格号", "已注册gqt"]):
        return None
    if _contains(title, ["api", "额度", "余额"]) and not email_noun:
        return None
    identity = title if email_noun or email_provider else category_text
    identity = re.sub(r"(?:不是|非|不含|不带|不送|没有)\s*(?:gmail|google|谷歌|outlook|hotmail|icloud|edu)", "", identity)
    if re.search(r"(?<![a-z])edu(?![a-z])|教育邮箱|学校邮箱", identity):
        return "email-education", True
    if _contains(identity, ["icloud", "ic邮箱"]):
        return "email-icloud", True
    if _contains(identity, ["outlook", "hotmail", "微软邮箱", "microsoft"]):
        return "email-outlook", True
    if _contains(identity, ["gmail", "谷歌", "google"]):
        return "email-gmail", True
    return "email-account", True


def _strip_exclusions(text: str) -> str:
    value = re.sub(r"(?:除|不可|不支持|排除|不含|不是|非|无)\s*(?:codex|plus|puls|plsu)", "", text, flags=re.IGNORECASE)
    # Strip negated brand mentions such as "不是GPT｜Grok Plus" so the negated brand does not steal identity.
    value = re.sub(
        r"(?:非|不是|并非|不含|不包含|除)\s*(?:chatgpt|chat\s*gpt|openai|gpt|claude|gemini|grok|cursor)(?![a-z])",
        " ",
        value,
        flags=re.IGNORECASE,
    )
    return value


def _strip_supported_models_clause(text: str) -> str:
    """Remove parenthetical or trailing '支持/包含/内置 <model>' clauses when detecting primary brand."""
    return re.sub(
        r"(?:[（(【\[]\s*|(?:^|[\s，,。；;|｜]))(?:支持|内置|聚合|接入|可调用|可切换|兼容|适配)(?:最新|全部|全系列|多模型)?[^）)】\]，,。；;|｜]{0,40}[）)】\]]?",
        " ",
        text,
    )


# Grok spelled with separators, digits or masks (Gr0k, G.rok, Gro k, Gro*,
# Gork, GoK). Bare "Gro" / "Supergro" stays platform-specific unless the
# category itself already establishes Grok.
_GROK_SEPARATOR = r"[\s.·•*,，、。'’`()（）]{0,3}"
_GROK_START = r"(?:(?<=super)|(?<![a-z0-9]))"
GROK_ALIAS_RE = re.compile(
    rf"{_GROK_START}g{_GROK_SEPARATOR}r{_GROK_SEPARATOR}[o0]{_GROK_SEPARATOR}k(?![a-z])"
    rf"|{_GROK_START}(?:gork|g2ok|gok)(?![a-z])"
    r"|(?<![a-z0-9])gro\*"
    r"|格洛克"
)
BARE_GRO_ALIAS_RE = re.compile(
    r"(?<=super)gro(?![a-z])"
    r"|(?<![a-z0-9])gro(?=\s+(?:plus|premium|super|ultra|heavy)(?![a-z]))"
)
# Obfuscated GPT spellings (G!P!T, G.P.T, G*P*T, G匹替, G皮踢, GP踢).
GPT_ALIAS_RE = re.compile(
    r"(?<![a-z0-9])g[!！.·•*]+p[!！.·•*]+t(?![a-z])"
    r"|(?<![a-z0-9])(?:g\s*匹\s*替|g\s*皮\s*踢|gp\s*踢)"
)


def _canonical_brand_aliases(text: str) -> str:
    text = GROK_ALIAS_RE.sub("grok", text)
    return GPT_ALIAS_RE.sub("gpt", text)


# "1000美元+赠送100美元兑换码" sells a credit balance; the amount is never a plan price.
DOLLAR_CREDIT_CODE_RE = re.compile(r"(?<![\d.])\d+(?:\.\d+)?\s*(?:美元|美金|刀|usd|\$)\s*(?:新用户)?\s*(?:体验)?\s*兑换码")
DOLLAR_CREDIT_RE = re.compile(r"(?<![\d.])\d+(?:\.\d+)?\s*(?:美元|美金|刀|usd|\$)\s*(?:新用户)?\s*(?:体验)?\s*(?:兑换码|额度|余额)")
DOLLAR_AMOUNT_RE = re.compile(r"(?<![\d.])\d+(?:\.\d+)?\s*(?:美元|美金|刀|usd|\$)")
PLAN_WORD_RE = re.compile(
    r"(?<![a-z])(?:plus|pro|max|ultra|premium|super|heavy|team|teams|business|enterprise|go|k12|edu)(?![a-z])"
    r"|(?<!\d)(?:5|20|50)\s*(?:x|倍)(?!\d)"
    r"|会员|订阅|席位|月卡|年卡|成品|家庭组"
)
CREDIT_ACCOUNT_RE = re.compile(r"账号|帐号|账户|普号|(?<![a-z])free(?![a-z])")


def _is_dollar_credit_code(title_text: str) -> bool:
    return (
        bool(DOLLAR_CREDIT_CODE_RE.search(title_text))
        and not PLAN_WORD_RE.search(title_text)
        and not CREDIT_ACCOUNT_RE.search(title_text)
    )


def _is_dollar_credit(title_text: str) -> bool:
    # "Codex Free 账号｜10$ 额度" sells an account that carries credit.
    return (
        bool(DOLLAR_CREDIT_RE.search(title_text))
        and not PLAN_WORD_RE.search(title_text)
        and not CREDIT_ACCOUNT_RE.search(title_text)
    )


QUOTA_DOLLAR_RE = re.compile(
    r"(?:额度|余额)\s*[|｜:：\-]?\s*\d+(?:\.\d+)?\s*(?:美元|美金|刀|usd|\$)"
    r"|(?<![\d.])\d+(?:\.\d+)?\s*(?:美元|美金|刀|usd|\$)\s*(?:新用户)?\s*(?:体验)?\s*(?:兑换码|额度|余额)"
)


def _brand_api_identity(identity_text: str, title_text: str) -> bool:
    # "Gro2API" names an account export format, not an API product.
    if re.search(r"(?<!\d)api(?![a-z])|apikey|api key", identity_text) or _is_dollar_credit(title_text):
        return True
    if "额度" not in identity_text:
        return False
    # "额度是plus15倍" or "Claude Max 20x 月卡 200美元，20倍高额度" describes a plan's
    # quota (with its list price); only a dollar balance tied directly to 额度/余额
    # (e.g. "Max额度｜150美金" or "150美金额度") sells credit.
    return not PLAN_WORD_RE.search(title_text) or bool(QUOTA_DOLLAR_RE.search(title_text))


TUTORIAL_ATTACHMENT_RE = re.compile(
    r"(?:附|带|内附|附带|赠|送|含|带有|包括|配合|看|参考)\s*(?:完整|详细|图文|保姆|小白|登录|使用|中文|操作|激活|配置|新手)?\s*(?:视频|图文)?\s*(?:教程|指南|方法)"
)

TUTORIAL_STANDALONE_MARKERS = [
    "保姆教程", "保姆级教程", "图文教程", "文字教程", "视频教程", "使用指南", "购买指南",
    "注册教程", "开通教程", "订阅教程", "修改教程", "搭建教程", "配置教程", "破甲教程",
    "接马教程", "接码教程", "手把手", "使用教程", "操作教程", "激活教程", "使用方法",
    "教程持续更新", "指南教程", "完整教程", "详细教程", "焚诀教程", "手搓"
]


def _is_non_product(title_text: str, category_text: str = "", description_text: str = "") -> bool:
    t_l = normalize_title(title_text)
    c_l = normalize_title(category_text)
    d_l = normalize_title(description_text)

    if any(m in c_l for m in ["教程", "反代教程"]):
        return True
    if any(m in d_l for m in ["【测试商品】", "仅图文教程", "本商品为教程", "不会发货，不要购买"]):
        return True

    if t_l.startswith("【教程】") or t_l.startswith("[教程]") or t_l.startswith("教程"):
        return True

    if any(k in t_l for k in ["教程", "指南", "攻略"]):
        t_without_attachment = TUTORIAL_ATTACHMENT_RE.sub(" ", t_l)
        if any(m in t_without_attachment for m in TUTORIAL_STANDALONE_MARKERS):
            return True
        if re.search(r"(?:教程|指南|攻略)\s*(?:[！!。.\-_【】\[\]()（）]|\b|$)", t_without_attachment):
            return True

    direct_title_rejects = [
        "不要拍", "不要购买", "不可拍", "测试商品", "测试号", "非商品", "买了不发", "防失联", "补差价", "专拍",
        "接码渠道", "接码平台", "接码地址", "手把手",
        "邀请返利", "推广返利", "邀请推广", "邀请额度", "额度增加", "邀请资格",
        "优惠链接", "提取链接",
        "【非卡】", "[非卡]", "卡台渠道推荐",
        "注册机", "自动注册", "授权神器", "自动化授权", "协议控制台",
        "没办法登陆", "没办法登录", "无法直接登陆", "无法直接登录", "是封号的", "已封号",
    ]
    if any(m in t_l for m in direct_title_rejects):
        return True
    if re.search(r"(?<![无不非免没未])死号", t_l):
        return True
    return False


def _norm_multiplier_symbols(text: str) -> str:
    return re.sub(r"\s+", " ", text).replace("×", "x").replace("✖", "x").replace("倍", "x").replace("\ufe0f", "").casefold()


def _pro_multiplier(text: str) -> int | None:
    norm = _norm_multiplier_symbols(text)
    norm = re.sub(r"(?:不支持|不能|不可|无法|不含|不是|非)[^，,。；;()（）【】]{0,16}?(?:50|20|5)\s*x", "", norm)

    price_hits: list[tuple[int, int]] = []
    for pattern, mult in (
        (r"(?<![\d.])100\s*(?:刀|美金|\$)(?![\d.])|(?:(?<![a-z0-9])|(?<=pro))x\s*100(?![\d.])", 5),
        (r"(?<![\d.])200\s*(?:刀|美金|\$)(?![\d.])|(?:(?<![a-z0-9])|(?<=pro))x\s*200(?![\d.])", 20),
        (r"(?<![\d.])500\s*(?:刀|美金|\$)(?![\d.])|(?:(?<![a-z0-9])|(?<=pro))x\s*500(?![\d.])", 50),
    ):
        for match in re.finditer(pattern, norm):
            price_hits.append((match.start(), mult))
    if price_hits:
        return max(price_hits)[1]

    mult_hits: list[tuple[int, int]] = []
    for pattern, mult in (
        (r"(?<![\d.])5\s*x(?![\d.])|(?:(?<![a-z0-9])|(?<=pro))x\s*5(?![\d.])", 5),
        (r"(?<![\d.])20\s*x(?![\d.])|(?:(?<![a-z0-9])|(?<=pro))x\s*20(?![\d.])|(?<![\d.])20\s*x(?=200)", 20),
        (r"(?<![\d.])50\s*x(?![\d.])|(?:(?<![a-z0-9])|(?<=pro))x\s*50(?![\d.])", 50),
    ):
        for match in re.finditer(pattern, norm):
            mult_hits.append((match.start(), mult))
    if mult_hits:
        return max(mult_hits)[1]

    return None


def _delivery_description(value: str) -> str:
    # Usage warnings describe forbidden actions, not what the shop delivers.
    # Preserve inline text and comma-separated warnings as one sentence.
    plain = re.sub(r"</?(?:p|div|h[1-6]|li|br|tr)\b[^>]*>", "\n", html.unescape(value), flags=re.IGNORECASE)
    plain = re.sub(r"<[^>]+>", "", plain)
    clauses = re.split(r"[。！？；;\n\r]+", plain)
    return " ".join(clause for clause in clauses if not re.search(
        r"禁止|严禁|请勿|切勿|不要|不得|避免|不建议|不能|不允许|不支持|不可|"
        r"风险|风控|封号原因|封号情况|违规|违反|不在质保|无法质保|不保|不质保|不售后|"
        r"不(?:属于|在).{0,12}(?:质保|售后|保障)|❌|🈲|🚫|请选择|可选择其他|本店另有|可直接看|"
        r"频繁|多\s*ip|异常使用|号池.{0,20}(?:订单|发货)|告别拼车|若是.{0,10}试用号|"
        r"日抛.{0,20}(?:价格|退款|都不给)|反代教程|"
        r"退出\s*team|切回个人",
        clause,
        re.IGNORECASE,
    ))


def _delivery_type(text: str, *, description: bool = False) -> str:
    # A subscription describes the entitlement, not who supplies the account.
    # Ignore explicit denials before looking for the actual delivery evidence.
    text = re.sub(r"(?:无需|无须|不用|不需要)\s*(?:提供|提交|发送)?\s*(?:账号密码|邮箱密码|账密)", " ", text)
    text = re.sub(
        r"(?:不是|并非|非|不允许|不支持|不提供|不需要|不包含|不含|禁止|严禁|无需|无须|不|无)\s*"
        r"(?:(?:0\s*[元刀]\s*(?:试用的)?|普通|家庭组|低质量)\s*)?"
        r"(?:多人共享|共享账号|共享号|共享池|共享|号池|拼车|车位|中转|反代|代充|直充|充值|成品账号|成品号|成品|日抛|体验号|试用号|api\s*额度)",
        " ",
        text,
    )
    if description:
        text = re.sub(r"(?<!只)(?:可|支持)反代|可以直接导入中转站", " ", text)
    account_markers = [
        "成品", "半成品", "账号", "首登", "已接码", "已接马", "已接🐎", "未接码", "免接码",
        "账号密码", "密码", "账密", "独享", "重置号", "邮箱直登", "原生支付", "gmail", "outlook", "自用", "质保首登"
    ]
    if _contains(text, ["只能反代", "无账号和密码", "无账号密码", "没有账号密码", "没有邮箱账密", "只可反代", "反代专用", "json发货", "仅支持反代", "仅反代"]) or re.search(r"(?:sub2api|json).{0,8}(?:格式发货|发货)|只能.{0,5}反代", text):
        return "session_token"
    if _contains(text, RELAY_MARKERS) and _contains(text, NO_ACCOUNT_DELIVERY_MARKERS):
        return "relay_api"
    if not description and _contains(text, ["kyc认证", "kyc 认证", "kyc 代认证", "手机号验证", "一次性验证", "接玛"]) and not _contains(text, ["免", "成品", "账号", "帐号", "会员", "已接", "普号", "白号", "老号"]):
        return "verification_service"
    team_markers = ["团队邀请", "team seat", "自动拉", "拉入团队", "拉你加入空间", "子号", "席位"]
    if not description:
        team_markers.append("team")
        # A workspace purchased on the buyer's account is still a recharge.
        if _contains(text, ["代充", "直充", "直冲"]):
            team_markers.remove("席位")
    if _contains(text, team_markers) and not _contains(text, ["家庭组", "拼车"]):
        return "team_seat"
    shared_evidence = not description or len(text) < 200 or bool(re.search(
        r"(?:[2-9二三四五六七八九十]\s*人(?:共享|车)|共享\s*\d+\s*天|随机分配|家庭组车位|共享账号这个生意|(?:商品|产品|提供|交付).{0,8}(?:共享|拼车))", text,
    ))
    if shared_evidence and (_contains(text, SHARED_POOL_MARKERS) or re.search(r"[2-9二三四五六七八九十]\s*人车", text)):
        return "shared_pool"
    if _is_chatgpt_service(text) and not _contains(text, ["成品", "账号密码", "密码", "账密", "发货格式", "格式说明", "邮箱直登", "无账号密码", "反代", "重置号", "未接码", "未接马", "未接🐎"]) and not (description and _contains(text, ["充值", "代充", "直充", "会员", "订阅"])):
        return "verification_service"
    relay_markers = ["中转", "反代"] if description else RELAY_MARKERS
    if _contains(text, relay_markers) and not _contains(text, account_markers):
        return "relay_api"
    recharge_markers = [
        "官方充值", "官方直充", "直充", "直冲", "代充", "充值", "卡充", "卡冲", "卡付",
        "官充", "代付", "充自己账号", "充自己号", "充到你号", "充你的号", "充你号", "充您号", "充您的号",
    ]
    if _contains(text, ["api额度", "api 额度", "api余额", "api 余额", "api key", "apikey", "token额度", "key额度", "key 额度"]) and not (description and _contains(text, recharge_markers)):
        return "api_credit"
    trial_text = re.sub(r"(?:0\s*[元刀]\s*)?试用号可以支付", "", text)
    if _contains(trial_text, TRIAL_MARKERS):
        return "trial_account"
    if re.search(r"免费(?:版)?账号\s*[+＋]\s*充值卡密", text):
        return "semi_finished_account"
    if _contains(_strip_attached_eligibility(text), ["半成品", "首登号", "资格号", "未接码", "未接马", "未接🐎", "需自行接马", "需自行接码", "需自行接🐎"]):
        return "semi_finished_account"
    if _contains(text, ["成品", "重置号", "邮箱直登", "订阅号"]):
        return "finished_account"
    if _contains(text, recharge_markers):
        return "subscription_recharge"
    if _contains(text, ["卡密", "cdk", "兑换码", "领取链接", "兑换链接", "激活链接"]):
        return "card_code"
    if re.search(r"(?:自有|自己(?:的)?|您(?:的)?|你(?:的)?|本人(?:的)?|自备|已有)\s*(?:[a-z]+\s*)?账号", text):
        return "unknown"
    if _contains(text, ["账密", "账号密码", "邮箱密码", "已接码", "已接马", "已接🐎", "已绑手机", "已绑定手机", "free号", "普号", "白号", "独享账号", "账号", "原生支付", "独享", "自用", "gmail", "outlook", "icloud", "保首登", "质保首登"]) or ("邮箱" in text and "密码" in text):
        return "finished_account"
    if _contains(text, relay_markers):
        return "relay_api"
    return "unknown"



def _service_period(text: str) -> str:
    if _contains(text, ["年卡", "一年", "年付"]) or re.search(r"(?<!\d)(?:1\s*年|12\s*个月|365\s*天)", text):
        return "one_year"
    if _contains(text, ["六个月", "半年", "半年卡"]) or re.search(r"(?<!\d)6\s*个月", text):
        return "six_months"
    if _contains(text, ["三个月", "季度", "季卡"]) or re.search(r"(?<!\d)3\s*个月", text):
        return "three_months"
    if _contains(text, ["月卡", "一个月", "月付"]) or re.search(r"(?<!\d)(?:1\s*个月|(?:2[0-9]|3[0-1])\s*天)", text):
        return "one_month"
    if re.search(r"(?<!\d)15\s*天", text):
        return "fifteen_days"
    if _contains(text, ["周卡", "一周"]) or re.search(r"(?<!\d)(?:1\s*周|7\s*天)", text):
        return "one_week"
    if _contains(text, ["日抛", "一天"]) or re.search(r"(?<!\d)(?:1\s*天|24\s*(?:小时|h))", text):
        return "one_day"
    return "unknown"


def _warranty(text: str) -> str:
    if _contains(text, ["无质保", "不质保"]):
        return "none"
    if _contains(text, ["质保首登", "仅首登", "首登售后", "首登质保"]):
        return "first_login"
    durations = (
        ("subscription_term", r"(?:(?:2[0-9]|3[0-1])\s*天|1\s*个月|一个月|(?<![\d个])月)"),
        ("one_hour", r"(?:1|一)\s*小时"),
        ("one_day", r"(?:24\s*小时|(?:1|一)\s*天)"),
        ("three_days", r"(?:3|三)\s*天"),
        ("seven_days", r"(?:7|七)\s*天"),
        ("fifteen_days", r"(?:15|十五)\s*天"),
    )
    for warranty, duration in durations:
        if re.search(rf"质保[^\d]{{0,4}}(?<!\d){duration}|(?<!\d){duration}[^\d]{{0,4}}质保", text):
            return warranty
    if _contains(text, ["全程质保", "订阅期质保", "质保到期"]):
        return "subscription_term"
    return "unknown"


def _use_scenarios(text: str) -> list[str]:
    rules = [
        ("web", ["网页", "web"]),
        ("desktop", ["客户端", "app", "桌面端"]),
        ("codex", ["codex", "sub2api", "sub2", "cpa", "带rt"]),
        ("api", ["api", "apikey", "api key"]),
        ("relay", ["中转", "反代"]),
    ]
    return [label for label, markers in rules if _contains(text, markers)]



def _fingerprint_component(value: str) -> str:
    value = re.sub(r"<[^>]+>", " ", value.casefold())
    value = re.sub(r"(?<!\d)\d{1,2}\s*[./-]\s*\d{1,2}(?!\d)", " ", value)
    value = re.sub(r"(?<!\d)\d{1,2}\s*点(?!\d)", " ", value)
    return re.sub(r"[\W_]+", "", value, flags=re.UNICODE)


def _item_fingerprint(title: str, description: str, slug: str | None, delivery_type: str, period: str, warranty: str) -> str:
    payload = "|".join([
        slug or "unclassified",
        _fingerprint_component(title),
        _fingerprint_component(description)[:2000],
        delivery_type,
        period,
        warranty,
    ])
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _sku_variant_parts(text: str) -> tuple[str, str] | None:
    if " · " not in text:
        return None
    prefix, variant = text.rsplit(" · ", 1)
    prefix = prefix.strip()
    variant = variant.strip()
    if not prefix or not variant:
        return None
    return prefix, variant


def _is_multi_tier_blank_account_variant(text: str) -> bool:
    parts = _sku_variant_parts(text)
    if parts is None:
        return False
    prefix, variant = parts
    if _chatgpt_tier_core(variant) is not None:
        return False
    norm_prefix = _norm_multiplier_symbols(prefix)
    tier_mentions = re.findall(
        r"(?<![a-z])(?:plus|pro\s*(?:5|20|50)\s*x|pro\s*(?:100|200|500))(?![a-z0-9])",
        norm_prefix,
        re.I,
    )
    return _contains(variant, ["新账号", "新帐号", "新帳號", "空白号", "空号", "普号", "白号", "free"]) and len(tier_mentions) >= 2


def _chatgpt_tier(text: str, *, allow_variant_split: bool = True) -> str | None:
    if _contains(text, ["(cx", "中转站", "中转", "不限时"]):
        return None
    if "plus分组" in text or "api分组" in text or "中转分组" in text:
        return None
    if allow_variant_split:
        parts = _sku_variant_parts(text)
        if parts is not None:
            _, variant = parts
            if _is_multi_tier_blank_account_variant(text):
                return None
            variant_tier = _chatgpt_tier_core(variant)
            if variant_tier is not None:
                return variant_tier
    return _chatgpt_tier_core(text)


def _chatgpt_tier_core(text: str) -> str | None:
    if _contains(text, ["(cx", "中转站", "不限时"]):
        return None
    if "plus分组" in text or "api分组" in text or "中转分组" in text:
        return None

    # Free accounts or upgrade helper底号 or link tools must not be classified into Plus/Pro
    free_check_text = UPGRADE_CREDIT_RE.sub(" ", _strip_attached_eligibility(text))
    free_check_text = re.sub(r"已(?:经)?开通(?=\s*plus)", "", free_check_text)
    free_check_text = re.sub(r"(?:无需|无须|不用|不必|不需要)\s*(?:自行)?(?:升级|开通|订阅)(?=\s*plus)", "", free_check_text)
    free_check_text = re.sub(
        r"(?:帮(?:你|您)?|代(?:为)?|为你|为您)\s*(?:升级|开通)\s*plus",
        " ",
        free_check_text,
    )
    # Recharge services frequently mention buyer prerequisites ("支持普号/白号/未绑卡").
    if _contains(free_check_text, ["直充", "直冲", "代充", "官充", "卡充"]):
        free_check_text = re.sub(
            r"(?:支持|适用于?|限|仅限|需(?:要)?|可充|针对)[^，,。；;|｜）)\]]{0,24}(?:普号|普通号|白号|未绑卡|free号?|免费账号)",
            " ",
            free_check_text,
        )
    if _contains(free_check_text, CHATGPT_FREE_MARKERS) or _contains(free_check_text, [
        "可升级", "开plus专用", "开通plus专用", "开通plus必备", "提链", "提炼", "支付链接", "直卡支付链接",
        "自行开通plus", "开通plus"
    ]):
        return None

    # Strip negated plan references ("非Team", "不是200刀Pro") and support-team boilerplate
    # after the Free/base-account gate has already inspected exclusions.
    tier_clean = SUPPORT_TEAM_RE.sub(" ", text)
    tier_clean = NEGATED_TIER_RE.sub(" ", tier_clean)

    # A Team account can describe its quota without being an API balance SKU.
    if (
        re.search(r"(?<![a-z])(?:\d+x\s*)?team(?![a-z])", tier_clean)
        and _contains(tier_clean, ["头车", "首车", "账密", "踢", "席位", "拼车"])
        and not _contains(tier_clean, ["enterprise", "企业版", "k12"])
        and not re.search(r"(?<![a-z])edu(?![a-z])", tier_clean)
    ):
        return "chatgpt-business"

    # Quotas (10刀, 50刀, 100刀, etc. combined with quota/api/token terms)
    if any(re.search(rf"(?<!\d){q}\s*(?:刀|美金|\$)(?!\d)", tier_clean) for q in [5, 10, 15, 25, 30, 50, 100, 120, 150, 200, 300, 500, 1000]):
        if any(w in tier_clean for w in ["额度", "余额", "api", "key", "token", "sol", "image"]):
            return None

    if _contains(tier_clean, ["enterprise", "企业版"]):
        return "chatgpt-enterprise"
    if "k12" in tier_clean:
        return "chatgpt-k12"
    if re.search(r"(?<![a-z])edu(?![a-z])", tier_clean) and not re.search(r"(?<![a-z])edu\s*邮箱", tier_clean):
        return "chatgpt-edu"
    has_team_word = bool(re.search(r"(?<![a-z])team(?![a-z])", tier_clean))
    has_business_marker = (
        has_team_word
        or _contains(tier_clean, ["chatgpt team", "gpt team", "business", "k12", "团队", "车位", "母号", "自动拉", "团队邀请"])
        or any(w in tier_clean for w in ["子号", "团队邀请"])
    )
    has_weekly_quota = any(w in tier_clean for w in ["周额", "周限额"])
    # "ChatGPT Plus 周额度" describes a Plus account's weekly limit, not a Team/Business plan.
    if has_business_marker or (has_weekly_quota and not _contains(tier_clean, CHATGPT_PLUS_MARKERS)):
        return "chatgpt-business"

    priced_plan = _pro_price_tier(tier_clean)
    if priced_plan:
        return priced_plan

    multiplier = _pro_multiplier(tier_clean)
    if multiplier in (5, 20, 50):
        if any(w in tier_clean for w in ["额度", "美金", "team", "子号", "中转", "号池", "api"]):
            return None
        if multiplier == 50:
            return "chatgpt-pro-500"
        return "chatgpt-pro-20x" if multiplier == 20 else "chatgpt-pro-5x"

    if _contains(tier_clean, ["chatgpt pro", "gpt pro", "chatgpt-pro", "gpt-pro", "codex pro", "codex-pro"]):
        if any(w in tier_clean for w in ["team", "周额", "周限额", "子号", "额度", "美金", "号池", "中转", "api"]):
            return None
        return "chatgpt-pro"
    if "200刀" in tier_clean and not any(w in tier_clean for w in ["team", "周额", "周限额", "子号", "额度", "美金", "号池", "中转", "api"]):
        return "chatgpt-pro-20x"

    if _contains(tier_clean, CHATGPT_PLUS_MARKERS):
        quota_text = tier_clean
        if _contains(tier_clean, ["成品", "独享账号", "卡密", "邮箱", "实卡"]) and not _contains(tier_clean, ["api", "余额", "token"]):
            quota_text = re.sub(r"(?:满|周)额度?|额度(?:量大|高|足|管饱)", " ", quota_text)
        if any(w in quota_text for w in ["周限额", "子号", "额度", "中转"]) or re.search(r"(?<![a-z])team(?![a-z])", quota_text):
            return None
        if re.search(r"(?<!\d)(?:1|2|3|4|5|6|7|8|9|10|15|25|30|50|100|200|300|500|1000)\s*[刀$]", tier_clean):
            if not re.search(r"(?<!\d)20\s*[刀$]", tier_clean):
                return None
        if re.search(r"\bapi\b", tier_clean, re.IGNORECASE) and not _contains(tier_clean, ["代充", "直充", "充值", "月卡", "30天", "成品", "sub2"]):
            return None
        return "chatgpt-plus"

    return None


_STRICT_LEFT_BOUNDARY_MARKERS = frozenset({
    "oai", "xai", "x ai", "x.ai", "g free", "gfree", "g p t", "g pt", "gp t",
    "chat plus", "chat g", "chatg",
})
_STRICT_BOTH_BOUNDARY_MARKERS = frozenset({"oai", "xai", "x ai", "x.ai", "chat g", "chatg"})


def _brand_position(text: str, brand: str, marker: str) -> int:
    marker = normalize_title(marker)
    if brand in {"muse", "jev", "perplexity", "x"} or marker in _STRICT_BOTH_BOUNDARY_MARKERS:
        match = re.search(rf"(?<![a-z0-9]){re.escape(marker)}(?![a-z])", text)
        return match.start() if match else -1
    if marker in _STRICT_LEFT_BOUNDARY_MARKERS:
        match = re.search(rf"(?<![a-z0-9]){re.escape(marker)}", text)
        return match.start() if match else -1
    return text.find(marker)


def _explicit_brands(text: str) -> list[str]:
    return [brand for brand, markers in BRAND_MARKERS.items() if any(_brand_position(text, brand, marker) >= 0 for marker in markers)]


def _first_title_brand(text: str) -> str | None:
    positions: list[tuple[int, str]] = []
    for brand, markers in BRAND_MARKERS.items():
        for marker in markers:
            position = _brand_position(text, brand, marker)
            if position >= 0:
                positions.append((position, brand))
    return min(positions)[1] if positions else None



def _implicit_free_account(title: str, category: str, description: str) -> bool:
    if not (
        re.search(r"(?<![a-z])free(?![a-z])", title)
        and _contains(title, ["已接马", "已接码", "接马free", "接码free"])
        and _contains(title, ["2fa", "账密", "rt号", "家宽"])
    ):
        return False
    description = html.unescape(re.sub(r"<[^>]+>", " ", description))
    return bool(re.search(r"(?:codex|chatgpt|gpt)\s*free", description) or (category == "free" and re.search(r"rt\s*(?:老)?号", title)))


def _detect_brand(title_text: str, category_text: str, description_text: str = "") -> str | None:
    clean_title = _strip_exclusions(title_text)
    clean_category = _strip_exclusions(category_text)

    # For multi-SKU titles ("ChatGPT Plus / Claude Pro · Claude Pro 1个月"),
    # resolve the explicit brand from the variant suffix first.
    parts = _sku_variant_parts(clean_title)
    if parts is not None:
        _, variant = parts
        variant_brands = _explicit_brands(_strip_supported_models_clause(variant))
        if len(variant_brands) == 1:
            return variant_brands[0]

    # Strip parenthetical/trailing "支持 Claude / GPT" model lists before detecting primary brand
    # so unsupported aggregators/IDEs ("Windsurf Pro（支持 Claude / GPT）") are not hijacked.
    primary_title = _strip_supported_models_clause(clean_title)
    title_brand = _first_title_brand(primary_title)
    if not title_brand and _is_dollar_credit_code(clean_title) and not _contains(clean_title, NON_TARGET_PLUS_MARKERS):
        title_brand = _first_title_brand(clean_title)
    if title_brand:
        # Guard against unsupported aggregator/IDE titles that still mention a supported model.
        if _contains(primary_title, ["windsurf", "copilot", "poe", "midjourney", "suno", "capcut", "steam", "notion", "disney", "duolingo"]):
            non_target_pos = min(
                (primary_title.find(m) for m in ["windsurf", "copilot", "poe", "midjourney", "suno", "capcut", "steam", "notion", "disney", "duolingo"] if m in primary_title),
                default=-1,
            )
            brand_pos = min(
                (p for m in BRAND_MARKERS.get(title_brand, []) if (p := _brand_position(primary_title, title_brand, m)) >= 0),
                default=-1,
            )
            if 0 <= non_target_pos < brand_pos:
                return None
        return title_brand

    if _contains(clean_title, NON_TARGET_PLUS_MARKERS):
        return None

    if _implicit_free_account(clean_title, clean_category, description_text):
        return "chatgpt"

    if (
        re.search(r"(?<![a-z])(?:\d+x\s*)?team(?![a-z])", clean_title)
        and ("team" in clean_category or re.search(r"(?<![a-z])(?:\d+\s*x\s*team|team\s*\d+\s*x)", clean_title))
        and _contains(clean_title, ["2fa", "账密", "席位", "拼车", "头车", "首车", "首登", "轮", "踢", "长效", "下车", "二车"])
    ):
        return "chatgpt"

    if re.search(r"(?<![a-z])(?:business|team)(?![a-z])", clean_title) and _contains(clean_title, ["席位", "车位"]):
        return "chatgpt"

    if re.search(r"(?<![a-z])plus(?![a-z])", clean_title) and _contains(clean_title, IMPLICIT_CHATGPT_MARKERS):
        return "chatgpt"

    if re.search(r"(?<![a-z])(?:plus|puls|plsu|team|k12)(?![a-z])", clean_title) and _contains(clean_title, [
        "成品", "半成品", "账号", "已接码", "已接马", "已接🐎", "未接码", "未接马", "会员", "直充", "代充",
        "月卡", "卡密", "官方实付", "资格号", "反代", "json", "rt", "首登", "周限额", "团队邀请",
        "提链", "提炼", "支付链接", "开通plus", "底号", "可升级"
    ]):
        if not any(other in clean_title for other in ["google", "gemini", "claude", "grok", "cursor", "twitter", "baidu", "百度", "microsoft", "apple"]):
            return "chatgpt"

    category_brands = _explicit_brands(clean_category)
    if len(category_brands) == 1:
        if _contains(clean_title, GENERIC_EMAIL_MARKERS):
            return None
        if _contains(clean_title, CATEGORY_COMMERCE_MARKERS):
            return category_brands[0]
    if len(category_brands) > 1:
        return None

    if description_text:
        desc_norm = normalize_title(_listing_claims(description_text))
        # Features, model lists and comparisons are not the identity of a SKU.
        if len(_explicit_brands(desc_norm)) != 1:
            return None
        if any(m in desc_norm for m in ["chatgpt plus", "chatgpt pro", "gpt-plus", "gpt plus", "gpt-pro", "gpt pro", "openai plus"]):
            return "chatgpt"
        if any(m in desc_norm for m in ["claude pro", "claude-pro", "claude 会员", "claude 个人账号"]):
            return "claude"
        if any(m in desc_norm for m in ["gemini advanced", "google one ai", "gemini pro会员"]):
            return "gemini"
        if any(m in desc_norm for m in ["super grok", "supergrok", "grok super"]):
            return "grok"
        if any(m in desc_norm for m in ["x premium", "twitter blue", "推特会员"]):
            return "x"
        if any(m in desc_norm for m in ["cursor pro", "cursor", "cursor ai"]):
            return "cursor"
        if any(m in desc_norm for m in ["codex", "cc switch", "codex++"]):
            return "codex"

    return None


def _pro_price_tier(text: str) -> str | None:
    """Resolve an explicitly stated Pro price, never a credit balance or quota."""
    if _contains(text, ["额度", "余额", "点数", "积分", "api", "token", "中转", "号池"]) or DOLLAR_CREDIT_RE.search(text):
        return None
    if re.search(r"(?<![a-z])(?:plus|go)(?![a-z])", text) and "pro" not in text:
        return None
    matches = list(re.finditer(
        r"(?<!\d)(100|200|500)\s*(?:刀|美元|美金|usd|\$)(?!\d)"
        r"|(?:\$|usd\s*)(100|200|500)(?!\d)"
        r"|(?<![a-z])pro\s*(100|200|500)(?![\d.x倍])"
        r"|(?<!\d)(100|200|500)\s*pro(?![a-z])"
        r"|(?<![一二两三四五六七八九十百千万零〇\d])五百\s*(?:刀|美元|美金)", text, re.I,
    ))
    if matches:
        last = matches[-1]
        amount = next((value for value in last.groups() if value), "500")
        return f"chatgpt-pro-{amount}"
    return None


def _compact_latin(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", value.casefold())


def _16688_chatgpt_alias_tier(value: str) -> str | None:
    clean_value = _strip_html_for_classification(value)
    # Require a token-level product/plan alias (allowing GP.T / G.P.T punctuation);
    # prevent cross-word collisions like "tg pro" -> "gpro" or "<strong>Pro</strong>".
    has_word_alias = bool(re.search(
        r"(?<![a-z0-9])(?:g[\s.]*p[\s.]*t|g[\s.]*t[\s.]*p|g)\s*(?:pro|plus|go)(?![a-z])|(?<![a-z0-9])pro\s*(?:[x\d]|$)",
        clean_value,
        re.IGNORECASE,
    ))
    if not has_word_alias:
        return None
    if _contains(clean_value, ["额度", "余额", "点数", "积分", "token"]):
        return None
    priced_plan = _pro_price_tier(clean_value)
    if priced_plan:
        return priced_plan
    multiplier = _pro_multiplier(clean_value)
    if multiplier == 50:
        return "chatgpt-pro-500"
    if multiplier == 20:
        return "chatgpt-pro-20x"
    if multiplier == 5:
        return "chatgpt-pro-5x"
    if re.search(r"(?<![a-z0-9])(?:g[\s.]*p[\s.]*t|g[\s.]*t[\s.]*p|g)\s*pro(?![a-z])", clean_value, re.IGNORECASE):
        return "chatgpt-pro"
    if re.search(r"(?<![a-z0-9])(?:g[\s.]*p[\s.]*t|g[\s.]*t[\s.]*p|g)\s*plus(?![a-z])", clean_value, re.IGNORECASE):
        return "chatgpt-plus"
    if re.search(r"(?<![a-z0-9])(?:g[\s.]*p[\s.]*t|g[\s.]*t[\s.]*p|g)\s*go(?![a-z])", clean_value, re.IGNORECASE):
        return "chatgpt-go"
    return None


def _16688_grok_alias(value: str) -> str | None:
    compact = _compact_latin(value)
    if "groheavy" in compact:
        return "grok-heavy"
    if any(marker in compact for marker in ("grosuper", "supergro")):
        return "grok-super"
    if "grofree" in compact:
        return "grok-account"
    return None


def _classify_16688_alias(
    title_text: str,
    category_text: str,
    description_text: str,
) -> str | None:
    if (
        _contains(title_text, CHATGPT_NON_PRODUCT_MARKERS)
        and not _contains(title_text, CHATGPT_EXPLICIT_PRODUCT_MARKERS)
    ) or _contains(title_text, NON_TARGET_PLUS_MARKERS):
        return None

    alias_identity = normalize_title(" ".join([title_text, category_text]))
    if _explicit_brands(title_text):
        return None
    if _contains(alias_identity, NON_TARGET_PLUS_MARKERS) or _contains(alias_identity, GENERIC_EMAIL_MARKERS):
        return None

    has_chatgpt_alias = bool(re.search(r"(?:gpt|gtp|g)(?:pro|plus|go)", _compact_latin(alias_identity))) or any(
        _brand_position(alias_identity, "chatgpt", marker) >= 0 for marker in BRAND_MARKERS["chatgpt"]
    )
    if has_chatgpt_alias and _has_chatgpt_api_marker(alias_identity):
        if _contains(alias_identity, ["中转", "倍率"]):
            return None
        return "openai-api-credit"

    title_grok = _16688_grok_alias(title_text)
    if title_grok:
        return title_grok
    title_alias = _16688_chatgpt_alias_tier(title_text)
    if title_alias:
        return title_alias

    title_plain_tier = None
    if _contains(title_text, CHATGPT_PLUS_MARKERS):
        title_plain_tier = "chatgpt-plus"
    elif _contains(title_text, CHATGPT_GO_MARKERS):
        title_plain_tier = "chatgpt-go"
    elif _contains(title_text, CHATGPT_PRO_MARKERS):
        multiplier = _pro_multiplier(title_text)
        title_plain_tier = (
            "chatgpt-pro-500"
            if multiplier == 50
            else "chatgpt-pro-5x"
            if multiplier == 5
            else "chatgpt-pro-20x"
            if multiplier == 20
            else "chatgpt-pro"
        )

    context = " ".join([category_text, description_text])
    context_brands = _explicit_brands(context)
    if len(context_brands) > 1 or any(brand not in {"chatgpt", "grok"} for brand in context_brands):
        return None
    context_grok = _16688_grok_alias(context)
    context_chatgpt = _16688_chatgpt_alias_tier(context)
    if title_plain_tier and context_chatgpt:
        return title_plain_tier
    if context_grok and not context_chatgpt and _contains(title_text, CATEGORY_COMMERCE_MARKERS):
        return context_grok
    if context_chatgpt and _contains(title_text, CATEGORY_COMMERCE_MARKERS):
        # The SKU title can explicitly say Business even when the shop's
        # shared description advertises Pro. Keep title precedence here too.
        return _chatgpt_tier(title_text) or context_chatgpt
    return None


def _classify_identity(
    title_text: str,
    category_text: str,
    description_text: str = "",
    source_platform: str = "",
) -> tuple[str | None, bool]:
    if __package__:
        from .account_plans import canonical_product_slug
    else:
        from account_plans import canonical_product_slug

    slug, specific_match = _classify_identity_raw(title_text, category_text, description_text, source_platform)
    return (canonical_product_slug(slug) if slug else None), specific_match


def _classify_identity_raw(
    title_text: str,
    category_text: str,
    description_text: str = "",
    source_platform: str = "",
) -> tuple[str | None, bool]:
    title_text = _canonical_brand_aliases(title_text)
    category_text = _canonical_brand_aliases(category_text)
    description_text = _canonical_brand_aliases(description_text)
    clean_description_claims = _listing_claims(description_text) if description_text else ""
    if BARE_GRO_ALIAS_RE.search(category_text):
        category_text = BARE_GRO_ALIAS_RE.sub("grok", category_text)
    elif BARE_GRO_ALIAS_RE.search(title_text) and re.search(r"(?<![a-z0-9])gro(?![a-z])", category_text):
        category_text = re.sub(r"(?<![a-z0-9])gro(?![a-z])", "grok", category_text)
    if "grok" in category_text:
        title_text = BARE_GRO_ALIAS_RE.sub("grok", title_text)
    identity_text = normalize_title(" ".join([title_text, category_text]))
    tier_text = normalize_title(" ".join([identity_text, clean_description_claims]))

    if _is_non_product(title_text, category_text, description_text):
        return None, False

    if _contains(identity_text, ["(cx", "中转站"]):
        return None, False
    if _contains(title_text, ["分组"]) or _contains(category_text, ["plus分组", "api分组", "中转分组", "token分组"]):
        return None, False
    if _contains(identity_text, RELAY_MARKERS) and _contains(identity_text, ["api", "key", "token", "额度"]):
        return None, False

    brand = _detect_brand(title_text, category_text, description_text)
    if (
        brand is None
        and str(source_platform or "").strip().casefold() == PLATFORM_16688
        and re.fullmatch(r"g\s*直充(?:\s+g\s*直充)*", category_text)
        and _contains(title_text, CHATGPT_PLUS_MARKERS)
        and not _contains(title_text, NON_TARGET_PLUS_MARKERS + GENERIC_EMAIL_MARKERS)
        and not any(context_brand != "chatgpt" for context_brand in _explicit_brands(description_text))
    ):
        # Category metadata supplies identity, not a subscription verdict.
        # Continue through the usual service, free-account and tier rules.
        brand = "chatgpt"
    auxiliary = _classify_auxiliary_identity(title_text, category_text, description_text, brand)
    if auxiliary is not None:
        return auxiliary
    if brand == "perplexity":
        return None, False
    if brand is None:
        if str(source_platform or "").strip().casefold() == PLATFORM_16688:
            alias_slug = _classify_16688_alias(title_text, category_text, description_text)
            if alias_slug:
                return alias_slug, True
        return None, False

    if brand in {"chatgpt", "codex"} and _implicit_free_account(title_text, category_text, description_text):
        # "可用于 Team" describes a later use of this Free account, not a paid
        # Team subscription; "已接马" is account status, not a phone service.
        return "chatgpt-account", True

    is_sub2api_only = any(w in tier_text for w in [
        "只能反代", "仅支持反代", "无账号和密码", "无账号密码", "没有账号密码",
        "没有邮箱账密", "只可反代", "反代专用", "没有账密"
    ])

    if brand in {"muse", "jev"}:
        if re.search(r"(?<![a-z])api(?![a-z])|key\s*额度", title_text):
            return f"{brand}-api-credit", True
        if _is_chatgpt_service(title_text):
            return f"{brand}-access-service", True
        explicit_invite = _contains(title_text, ["邀请码", "邀请卡", "激活码", "自助邀请", "邀请助力"])
        sold_title = re.split(r"附赠|附带|赠送|拉满送|送一个", title_text, maxsplit=1)[0]
        sold_title = re.sub(
            r"(?:需(?:要)?|请)?(?:自备|自带|自有|自己(?:的)?|提供)\s*(?:[a-z\u4e00-\u9fff]{0,4})?(?:账号|帐号)"
            r"|(?:不含|不带|不提供|不交付|无|非|不是)\s*(?:成品)?(?:账号|帐号)",
            " ",
            sold_title,
        )
        account_evidence = _contains(sold_title, ["账号", "帐号", "成品", "底号", "白号", "普号", "account"])
        if explicit_invite or (_contains(title_text, ["兑换码", "cdk"]) and not account_evidence):
            return f"{brand}-invite", True
        plan = account_plan(brand, title_text, "", "")
        return plan or f"{brand}-account", account_evidence or bool(plan)

    if brand == "claude":
        if _brand_api_identity(identity_text, title_text):
            return "claude-api-access", True
        plan = account_plan(brand, title_text, category_text, clean_description_claims)
        return plan or "claude-account", bool(plan) and not plan.endswith(("-account", "-subscription"))

    if brand == "gemini":
        if _brand_api_identity(identity_text, title_text):
            return "gemini-api-access", True
        plan = account_plan(brand, title_text, category_text, clean_description_claims)
        return plan or "gemini-account", bool(plan) and not plan.endswith(("-account", "-subscription"))

    if brand == "grok":
        if _brand_api_identity(identity_text, title_text):
            return "grok-api-access", True
        if _contains(tier_text, ["中转站", "周限", "速刷"]):
            return None, False
        plan = account_plan(brand, title_text, category_text, clean_description_claims)
        return plan or "grok-account", bool(plan) and not plan.endswith(("-account", "-subscription"))

    if brand == "x":
        unified = _contains(identity_text, ["x subscription", "x 统一订阅", "x统一订阅"])
        for tier in ("enterprise", "teams", "ultra", "super", "premium", "plus"):
            if re.search(rf"(?<![a-z]){tier}(?![a-z+])", identity_text) and (
                unified or _contains(identity_text, [f"x {tier}"]) and tier != "premium"
            ):
                return f"x-subscription-{tier}", True
        if _contains(identity_text, ["premium business", "premium organization", "premium organisation", "企业认证", "金标", "灰标"]):
            return None, False
        if _contains(identity_text, ["premium+", "premium +", "premium plus", "premiumplus"]):
            return "x-premium-plus", True
        if _contains(identity_text, ["basic", "基础版"]):
            return "x-premium-basic", True
        if _contains(identity_text, ["premium", "twitter blue", "推特会员", "蓝v", "蓝标"]):
            return "x-premium", True
        if _contains(identity_text, ["账号", "帐号", "成品号", "普号", "白号", "老号"]) or re.search(r"\baccounts?\b", identity_text):
            return "x-account", True
        return None, False

    if brand == "cursor":
        plan = account_plan(brand, title_text, category_text, clean_description_claims)
        return plan or "cursor-account", bool(plan) and not plan.endswith(("-account", "-subscription"))

    if (
        re.search(r"(?<![a-z])(?:\d+\s*x\s*)?team(?![a-z])", title_text)
        and _contains(title_text, ["账密", "踢", "头车", "首车", "二车", "轮"])
        and not _contains(title_text, ["api", "key", "点数", "积分", "余额"])
        and _chatgpt_tier(title_text) == "chatgpt-business"
    ):
        return "chatgpt-business", True

    if _is_dollar_credit_code(title_text):
        # Relay credit codes list "支持模型 Codex Claude"; the first sold
        # brand owns the credit, and dollar amounts are not Pro tiers.
        return "openai-api-credit", True

    if (
        _contains(title_text, ["点数", "积分", "余额"])
        or re.search(r"\d\s*(?:刀|美元|美金)?\s*额度|额度\s*\d", title_text)
    ) and not _has_chatgpt_api_marker(title_text):
        return None, False

    if _has_chatgpt_api_marker(identity_text):
        if _contains(identity_text, ["中转", "倍率"]):
            return None, False
        return "openai-api-credit", True

    clean_title = _strip_exclusions(title_text)
    clean_category = _strip_exclusions(category_text)
    clean_identity = f"{clean_title} {clean_category}"

    if (
        _contains(title_text, CHATGPT_NON_PRODUCT_MARKERS)
        and not _contains(title_text, CHATGPT_EXPLICIT_PRODUCT_MARKERS)
    ):
        return None, False

    title_is_service = (
        _is_chatgpt_service(title_text)
        or _contains(title_text, ["提链", "提炼", "支付链接", "实卡号码", "无限接马", "卡头开通plus必备"])
    )
    title_is_explicit_account = _contains(title_text, [
        "成品号", "独享成品", "独享账号", "独享号", "成品plus", "plus成品",
        "free号", "free账号", "free成品", "普号", "白号", "资格号", "带rt",
    ])
    if re.search(r"plus\s*成品\s*未接[码马🐎]", title_text) and "登录" in title_text:
        title_is_explicit_account = True
    title_free_text = _strip_attached_eligibility(title_text)
    title_is_account_or_plan = (
        title_is_explicit_account
        or _chatgpt_tier(title_text) is not None
        or _contains(title_free_text, CHATGPT_FREE_MARKERS)
        or _contains(title_text, [
            "成品", "独享", "账号", "帐号", "底号", "代充", "直充", "直冲", "充值",
            "官充", "卡充", "车位", "席位", "反代", "cpa", "sub2", "账密", "2fa",
            "月卡", "年卡", "周限", "日抛", "会员", "订阅", "未接马", "未接码", "未接吗",
            "已接马", "已接码", "已接🐎",
        ])
    )
    category_is_service = (
        _is_chatgpt_service(category_text)
        or _contains(category_text, ["提链", "提炼"])
    )
    if (title_is_service and not title_is_explicit_account) or (category_is_service and not title_is_account_or_plan):
        return "chatgpt-access-service", True

    if (
        _contains(title_text, CHATGPT_GO_MARKERS)
        or re.search(
            r"(?<![a-z])(?:g\s+)?go\s*(?:月卡|年卡|会员|订阅|8\s*(?:刀|美元|美金|\$)|埃及|埃区|印区)",
            title_text,
        )
        or (
            re.search(r"(?<![a-z])go(?![a-z])", title_text)
            and _contains(title_text, ["直充", "直冲", "代充", "充值", "订阅", "会员", "成品", "月卡", "年卡", "卡密"])
            and not _contains(title_text, ["plus", "pro", "team", "business", "enterprise", "free"])
        )
    ):
        return "chatgpt-go", True

    title_tier = _chatgpt_tier(title_text)
    if title_tier:
        # Prevent API-credit categories ("gpt codex 额度") from turning "gpt 100刀" into Pro 100.
        if title_tier.startswith("chatgpt-pro") and _contains(category_text, ["额度", "余额", "api", "token", "中转"]):
            if not _contains(title_text, ["pro", "会员", "订阅", "月卡", "年卡"]):
                return None, False
        return title_tier, True

    is_free = (
        _is_multi_tier_blank_account_variant(title_text)
        or _contains(title_free_text, CHATGPT_FREE_MARKERS)
        or _contains(category_text, ["g free", "codex free", "free", "普号", "白号", "福利号"])
        or _contains(clean_title, ["可升级plus", "开plus专用", "好底号", "未绑卡"])
    )
    if is_free:
        return "chatgpt-account", True

    refined_tier = _chatgpt_tier(f"{clean_identity} {clean_description_claims}", allow_variant_split=False)
    if refined_tier:
        return refined_tier, True

    if is_sub2api_only or _contains(clean_title, [
        "codex plus", "codex plus账号", "codexplus", "codex账号", "codex 账号",
        "codex成品", "codex 成品", "codex独享", "codex 独享"
    ]):
        if _contains(clean_title, ["中转", "不限时", "额度", "刀"]) or _contains(clean_category, ["中转", "额度"]):
            return None, False
        if is_free:
            return "chatgpt-account", True
        return "chatgpt-plus", True

    if _contains(title_text, CHATGPT_AMBIGUOUS_CREDIT_MARKERS):
        return None, False

    if is_free or _contains(title_text, CHATGPT_PRODUCT_MARKERS):
        return "chatgpt-account", False

    return None, False


def _without_gifts(text: str) -> str:
    # Only the gift is incidental. A second clause in the same parentheses
    # can still exclude the subscription, e.g. "附带邮箱，未开通 Plus".
    delimiters = r"，,;；。！？!?|｜\n"
    return re.sub(rf"(?:[（(]|(?<=[{delimiters}]))\s*(?:附赠|赠送|额外赠送|附带)[^（(）){delimiters}]*[）)]?", " ", text)


def _listing_claims(description: str) -> str:
    """Read delivery claims separately from navigation and cancellation notes."""
    # An HTML line break can occur inside the plan name or a negation.
    description = re.sub(
        r"(未开通|未订阅|不含|不带|非|没有开通)\s*(?:<br\s*/?>|\r?\n)\s*(?=(?:chatgpt\s*)?plus)",
        r"\1 ", description, flags=re.I,
    )
    text = re.sub(r"<(?:br|/p|/div|/li)\b[^>]*>", "。", description, flags=re.I)
    text = _without_gifts(html.unescape(re.sub(r"<[^>]+>", "", text)))
    own_item = r"(?:本|此|当前|该|这个|本次)(?:品|商品|产品|单|链接|款|账号|选项|规格)"
    advert = (
        r"其[他它](?:的)?(?:商品|产品|服务|店铺)|另一(?:款|个)|另售|另购|另有|另外购买|"
        r"主页|首页|如需|如果需要|若需|请(?:去|到|移步|前往|看)(?=.{0,10}(?:主页|首页|其他|链接|页面|店铺|专区|分区))"
    )
    claims = []
    for sentence in re.split(r"[。！？!?\n；;|｜]+", text):
        promotion = False
        for part in re.split(r"[，,]+", sentence):
            part = part.strip()
            if not part:
                continue
            own = re.match(own_item, part)
            if own:
                promotion = False
            if promotion:
                continue
            consequence = re.search(r"取消订阅|退订|到期后|降级后", part)
            if consequence:
                # A warning can span commas even if it repeats "该账号".
                if own:
                    claims.append(part[:consequence.start()])
                break
            match = re.search(advert, part)
            if match:
                promotion = True
                # Keep an explicit claim followed by ancillary terms, e.g.
                # "本商品仅售资格号（会员需另购）". Otherwise this is a cross-sell.
                claim = part[:match.start()]
                if re.search(r"的(?:商品|账号|链接|产品|页面|地址)\s*$", claim):
                    continue
                if not own and not re.search(r"(?:仅|只)(?:出售|售|发|交付|提供)|(?:交付|发货)(?:的)?账号", claim):
                    continue
                part = claim
            conditional = re.search(r"(?:如果|若|假如|如发现|如遇到|如交付|如发货)", part)
            if conditional:
                if re.search(r"以下(?:情况|问题|情形)|遇到如下|出现如下", part):
                    claims.append(part[:conditional.start()])
                    break
                part = part[:conditional.start()]
            claims.append(part)
    return normalize_title("。".join(claims))


def _sells_base_account(title: str) -> bool:
    # The object of a buyer requirement is not the product for sale.
    for clause in re.split(r"[，,。；;｜()（）]+", title):
        for match in re.finditer(r"底号|升级专用|资格账[户号]", clause):
            context = clause[:match.start()].strip()
            if re.search(
                r"(?:并非|不是|非|不含|不提供|不出售|附赠|附带|赠送|自备|自带|无需|无须|不用|不必|不需要|需要|需)"
                r"\s*(?:(?:自己|自行)?(?:提供|提交|准备|有))?\s*(?:代充|充值|升级|半价|试用|优惠)?\s*(?:专用)?$"
                r"|(?:买家|客户|本人|用户|您|你|自己|需(?:要)?|请).{0,10}(?:提供|提交|准备|自备|自带)"
                r"\s*(?:代充|充值|升级|半价|试用|优惠)?\s*(?:专用)?$",
                context,
            ):
                continue
            return True
    return False


def _plus_identity(title: str, category: str, description: str) -> str:
    """Refine only a recognized Plus plan. Price alone cannot identify an account."""
    title = normalize_title(_without_gifts(title))
    # Merchants also put Free accounts under combined "Codex / Plus"
    # categories. A named Free SKU outranks the category's inferred plan.
    if re.search(r"(?<![a-z])open\s*ai\s*free(?![a-z])", title) and not _contains(title, CHATGPT_PLUS_MARKERS):
        return "chatgpt-account"
    if re.search(r"(?<![a-z])free\s*plus\s*订阅\s*(?:半价|试用|优惠)?资格", title) and "只是资格" in title:
        return "chatgpt-account"
    category = normalize_title(category)
    description = _listing_claims(description)
    # "仅提供" excludes an actual plan, whereas "不仅提供" does not.
    for claim in (title, description):
        for offer in re.finditer(
            r"(?:仅|只)(售|卖|发|提供|出售)?\s*(?:chatgpt\s*)?plus\s*(?:半价|优惠|试用)名额", claim,
        ):
            prefix = claim[:offer.start()].rstrip()
            if prefix.endswith(("不", "不是", "非")):
                continue
            if offer[1] in {"提供", "发"} and prefix.endswith(("买家", "客户", "用户", "您", "你", "买方", "请")):
                continue
            if not offer[1] and re.match(r"\s*(?:才能|才可|可用|适用|可充|可以|的账号)", claim[offer.end():]):
                continue
            return "chatgpt-account"
    evidence = _strip_attached_eligibility(f"{title} {description}")
    # A recharge can require a Free account as its input. "无订阅 free 号均可使用"
    # does not negate the plan that the seller will activate for that account.
    if "无订阅" in evidence and (
        _delivery_type(title) == "subscription_recharge"
        or _delivery_type(description, description=True) == "subscription_recharge"
    ):
        evidence = re.sub(r"无订阅(?=\s*free\s*(?:账号|号)\s*(?:均|都)?可(?:以)?(?:使用|用|充))", "", evidence)
    evidence = re.sub(r"(?:无需|无须|不用|不必|不需要)\s*(?:自行)?(?:升级|开通|订阅)\s*plus", "", evidence)
    if _sells_base_account(title):
        return "chatgpt-account"
    # Explicit exclusions describe what is delivered. A warning about losing a
    # subscription, the email used to log in, or a link to another item doesn't.
    if re.search(
        r"(?:不含|不包含|并非|不是|未(?:直接)?开通|未订阅|未升级|没有开通|没有订阅|不带)\s*"
        r"(?:(?:chatgpt|gpt|openai)\s*)?plus"
        r"|(?:不含|不包含|不带)\s*成品\s*(?:chatgpt\s*)?plus\s*(?:权益|会员|订阅)(?!\s*(?:账号|帐号|账户|号))"
        r"|(?:^|[\s，,。；;｜【（])(?:未订阅|未开通|无订阅|不含会员)(?:$|[\s，,。；;｜】）])"
        r"|plus\s*(?:尚未|未)(?:开通|订阅|激活)"
        r"|(?:仅|只)(?:出售|售|发|提供|交付)?\s*(?:半价|试用|升级|注册|优惠)?(?:资格号?|底号|白号|普号|免费账号)"
        r"|(?:仅|只)(?:出售|售|发|提供|交付)?\s*(?:chatgpt\s*)?free\s*(?:账号|号)"
        r"|(?:需|请|要)?自行(?:升级|开通|订阅)\s*plus",
        evidence,
    ):
        return "chatgpt-account"
    if re.search(r"(?:仅|只)(?:出售|售|发|提供|交付)\s*(?:注册|(?:注册|升级)专用)?邮箱(?:$|[\s，,。；;｜])", evidence) or re.search(
        r"(?:注册|升级)专用邮箱", title,
    ):
        return "email-account"
    if re.search(r"(?:仅|只)(?:出售|售|发|提供|交付)\s*(?:短信|手机)?接[码马🐎]", evidence):
        return "chatgpt-access-service"
    if _contains(title, ["提链", "提炼", "支付链接", "实卡号码", "无限接马", "无限接码", "纯接码", "代接码", "代接马"]):
        return "chatgpt-access-service"

    account = _contains(title, [
        "成品", "独享", "账号", "帐号", "账密", "已开通", "已订阅", "带会员",
        "订阅号", "月卡", "日抛", "周抛", "直充", "直冲", "代充", "充值", "卡充", "官充",
        "gmail", "outlook", "icloud", "邮箱", "2fa", "实卡渠道", "实卡直绑", "直绑",
    ])
    if _is_chatgpt_service(title) and not account:
        return "chatgpt-access-service"
    if _contains(title, CHATGPT_PLUS_MARKERS) and account:
        return "chatgpt-plus"
    if _contains(category, ["free", "普号", "白号"]):
        return "chatgpt-account"
    if not _contains(title, CHATGPT_PRODUCT_MARKERS) and _is_chatgpt_service(f"{category} {description}"):
        return "chatgpt-access-service"
    return "chatgpt-plus"


_PAID_SUBSCRIPTION_SUFFIXES = (
    "-plus", "-pro", "-100", "-200", "-500", "-go", "-business", "-k12",
    "-edu", "-enterprise", "-super", "-heavy", "-ultra", "-max", "-5x", "-20x",
    "-team", "-premium", "-basic", "-advanced",
)


def _evaluate_review_reasons(
    *,
    title: str,
    category: str,
    plain_description: str,
    source_platform: str,
    slug: str | None,
    delivery_type: str,
    price: float | str | None,
    currency: str = "CNY",
) -> tuple[list[str], bool]:
    """Identify gray-zone signals for LLM arbitration and hard conflicts that block auto-approval."""
    if not slug:
        return [], False
    reasons: list[str] = []
    hard_block = False

    norm_title = normalize_title(title)
    title_only_slug, _ = _classify_identity(norm_title, "", "", source_platform)
    if title_only_slug == "chatgpt-plus":
        title_only_slug = _plus_identity(title, "", "")

    title_brands = _explicit_brands(_strip_supported_models_clause(_strip_exclusions(norm_title)))
    if title_only_slug != slug and slug not in AUXILIARY_DELIVERY_TYPES and not title_brands:
        if category and _explicit_brands(normalize_title(category)):
            reasons.append("brand_from_category")
        elif plain_description and _explicit_brands(normalize_title(_listing_claims(plain_description))):
            reasons.append("brand_from_description")
            if not (slug == "chatgpt-account" and _implicit_free_account(norm_title, normalize_title(category), normalize_title(plain_description))):
                hard_block = True

    if title_only_slug != slug and (category or plain_description):
        reasons.append("context_decided_slug")

    if len(title_brands) >= 2 and " · " not in title:
        reasons.append("multi_brand_title")

    # Semantic conflicts between assigned standard product and delivery type.
    if slug.endswith(_PAID_SUBSCRIPTION_SUFFIXES) and delivery_type in {
        "api_credit", "verification_service", "virtual_card", "gift_card",
    }:
        reasons.append("slug_delivery_conflict")
        hard_block = True
    elif slug.endswith("-access-service") and delivery_type in {
        "finished_account", "semi_finished_account", "subscription_recharge",
    }:
        reasons.append("service_delivery_conflict")
        hard_block = True
    elif slug.startswith("email-") and delivery_type not in {"finished_account", "unknown"}:
        reasons.append("email_delivery_conflict")
        hard_block = True

    # Price sanity boundaries (CNY heuristics; USD approximated at 7x, other currencies skipped).
    if price is not None:
        try:
            numeric_price = float(price)
        except (ValueError, TypeError):
            numeric_price = None
        curr = (currency or "CNY").strip().upper()
        cny_price: float | None = None
        if numeric_price is not None and numeric_price > 0:
            if curr in {"", "CNY", "RMB", "CNH"}:
                cny_price = numeric_price
            elif curr == "USD":
                cny_price = numeric_price * 7.0
        if cny_price is not None:
            if slug in {"chatgpt-pro-100", "chatgpt-pro-200", "chatgpt-pro-500", "chatgpt-pro"} and cny_price < 100.0:
                reasons.append("pro_low_price")
                hard_block = True
            elif slug == "chatgpt-business" and cny_price < 5.0:
                reasons.append("business_low_price")
            elif slug == "chatgpt-plus" and cny_price < 8.0:
                reasons.append("plus_low_price")
            elif (slug == "chatgpt-access-service" or slug.startswith("verification-")) and cny_price > 30.0:
                reasons.append("service_high_price")
                hard_block = True
            elif slug == "virtual-card" and cny_price > 50.0:
                reasons.append("virtual_card_high_price")
                hard_block = True

    return reasons, hard_block


def _resolve_delivery_period_warranty(
    title: str,
    category: str,
    description: str,
    plain_description: str,
    slug: str | None,
) -> tuple[str, str, str]:
    detail_text = normalize_title(" ".join([title, category, plain_description]))
    title_delivery_type = _delivery_type(normalize_title(title))
    description_evidence = normalize_title(_delivery_description(plain_description))
    description_delivery_type = _delivery_type(description_evidence, description=True)
    category_delivery_type = _delivery_type(normalize_title(category))
    if slug == "chatgpt-account" and _implicit_free_account(normalize_title(title), normalize_title(category), normalize_title(plain_description)):
        if title_delivery_type == "team_seat":
            title_delivery_type = "finished_account"
        if description_delivery_type == "team_seat":
            description_delivery_type = "finished_account"
    mixed_delivery_title = bool(re.search(
        r"(?:代充|直充|充值)\s*[/／或]\s*成品|成品(?:账号|号)?\s*(?:[/／或]\s*(?:代充|直充|充值)|可代充)",
        title,
    ))
    # Restrictive semantics often live only in the description. They must win
    # over a generic title such as "成品号", otherwise shared/trial/relay offers
    # leak into comparable price statistics.
    if title_delivery_type in {"verification_service", "session_token"}:
        delivery_type = title_delivery_type
    elif title_delivery_type == "team_seat" and description_delivery_type == "shared_pool" and not re.search(r"[2-9二三四五六七八九十]\s*人共享|多人共享|共享账号", description_evidence):
        delivery_type = title_delivery_type
    elif description_delivery_type in {"shared_pool", "trial_account", "relay_api", "session_token"}:
        delivery_type = description_delivery_type
    elif mixed_delivery_title:
        delivery_type = "unknown"
    elif re.search(r"免费(?:版)?账号\s*[+＋]\s*充值卡密", description_evidence):
        delivery_type = "semi_finished_account"
    elif title_delivery_type != "unknown":
        delivery_type = title_delivery_type
    elif description_delivery_type != "unknown":
        delivery_type = description_delivery_type
    else:
        delivery_type = category_delivery_type
    period = _service_period(normalize_title(title))
    if period == "unknown":
        described_period = _service_period(detail_text)
        if described_period not in {"one_day", "one_week"}:
            period = described_period
    warranty = _warranty(normalize_title(title))
    if warranty == "unknown":
        warranty = _warranty(detail_text)
    if slug in AUXILIARY_DELIVERY_TYPES and delivery_type not in {"shared_pool", "trial_account", "semi_finished_account"}:
        delivery_type = AUXILIARY_DELIVERY_TYPES[slug]
    return delivery_type, period, warranty


def resolve_offer_metadata_for_slug(
    title: str,
    category: str = "",
    description: str = "",
    *,
    slug: str | None,
    delivery_type_override: str | None = None,
) -> tuple[str, bool, str, str, str]:
    """Recompute delivery/period/warranty/fingerprint for an overridden or arbitrated slug."""
    plain_description = _strip_html_for_classification(description)
    delivery_type, period, warranty = _resolve_delivery_period_warranty(
        title, category, description, plain_description, slug,
    )
    if delivery_type_override:
        delivery_type = delivery_type_override
    is_comparable = bool(slug) and (delivery_type in COMPARABLE_DELIVERY_TYPES)
    fingerprint = _item_fingerprint(title, plain_description, slug, delivery_type, period, warranty)
    return delivery_type, is_comparable, period, warranty, fingerprint


def classify_product(
    title: str,
    category: str = "",
    description: str = "",
    *,
    source_platform: str = "",
    price: float | str | None = None,
    currency: str = "CNY",
) -> Classification:
    plain_description = _strip_html_for_classification(description)
    detail_text = normalize_title(" ".join([title, category, plain_description]))
    tags = _extract(TAG_RULES, detail_text)
    risks = _extract(RISK_RULES, detail_text)
    slug, specific_match = _classify_identity(
        normalize_title(title),
        normalize_title(category),
        normalize_title(plain_description),
        source_platform,
    )
    if slug == "chatgpt-plus":
        slug = _plus_identity(title, category, description)
        if slug == "chatgpt-plus" and price is not None:
            try:
                if 0 < float(price) < 8.00:
                    risks.append("abnormal_low_price")
            except (ValueError, TypeError):
                pass
    if slug not in {"chatgpt-k12", "chatgpt-business", "chatgpt-edu", "claude-team", "cursor-business"}:
        tags = [tag for tag in tags if tag not in {"Team", "Business", "K12", "邀请", "母号", "子号"}]
    confidence = 88 if specific_match else 68 if slug else 0
    delivery_type, period, warranty = _resolve_delivery_period_warranty(
        title, category, description, plain_description, slug,
    )
    review_reasons, hard_block = _evaluate_review_reasons(
        title=title,
        category=category,
        plain_description=plain_description,
        source_platform=source_platform,
        slug=slug,
        delivery_type=delivery_type,
        price=price,
        currency=currency,
    )
    if hard_block and confidence >= 80:
        confidence = 65
    return Classification(
        slug=slug,
        tags=tags,
        risk_flags=risks,
        confidence=confidence,
        delivery_type=delivery_type,
        is_comparable=bool(slug) and (delivery_type in COMPARABLE_DELIVERY_TYPES),
        service_period=period,
        warranty=warranty,
        use_scenarios=_use_scenarios(detail_text),
        item_fingerprint=_item_fingerprint(title, plain_description, slug, delivery_type, period, warranty),
        review_reasons=review_reasons,
    )


def normalize_stock(value: str | None, stock_count: int | None) -> str:
    text = normalize_title(value or "")
    if any(word in text for word in ["缺货", "售罄", "无货", "没货", "没有货", "已售完", "已售罄"]) or re.search(
        r"\b(?:out of stock|not in stock|sold out|sold_out)\b", text
    ):
        return "out_of_stock"
    if any(word in text for word in ["下架", "不可用", "关闭", "暂停", "停售", "封禁"]) or re.search(
        r"\b(?:unavailable|not available|not purchasable|discontinued|disabled|deleted|hidden|offline|closed)\b", text
    ):
        return "unavailable"
    if stock_count is not None and stock_count == 0:
        return "out_of_stock"
    if "有货" in text or re.search(r"\b(?:in stock|low stock|available|unlimited)\b", text):
        return "in_stock"
    if stock_count is not None:
        return "in_stock" if stock_count > 0 else "unknown"
    return "unknown"
