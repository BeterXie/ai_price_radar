import pytest

from app.services.classifier import classify_product, normalize_stock


@pytest.mark.parametrize("title,category,description,slug", [
    ("【10Xteam 首车账密2fa 18号8点30踢】质保1小时", "team", "Team 成品 JSON，只能反代", "chatgpt-business"),
    ("Team 真头车｜不踢人｜500~1000刀10X额度", "team", "账户密码2fa登录", "chatgpt-business"),
    ("Team 1x｜长效包月(含周限)｜拼车｜全程质保", "team", "Team 1x 标准席位", "chatgpt-business"),
    ("【菲区正规卡充】GP t Plus菲区官充一个月", "G官方直充", "自助充值订阅", "chatgpt-plus"),
    ("【菲区自动卡充】 Plus 质保30天 (卡密不可囤)", "G【质保专区】", "充值到自己的账号", "chatgpt-plus"),
    ("【iCloud注册的接马free】可以邮箱收件，RT号，账号-密码-2fa", "free", "发货格式为账号----密码----2fa", "chatgpt-account"),
    ("【高质量-已接马】free家宽gmail谷歌注册-账密2fa-可用5xteam车子号", "Gmail邮箱", "质保首登 <b>codex free</b> 无订阅，发货格式邮箱----AI密码----2fa", "chatgpt-account"),
])
def test_merchant_shorthand_preserves_the_actual_account_plan(title, category, description, slug):
    result = classify_product(title, category, description, source_platform="ldxp")
    assert result.slug == slug
    assert result.confidence >= 80
    if slug == "chatgpt-account":
        assert result.delivery_type == "finished_account"
        assert "Team" not in result.tags


def test_team_classification():
    result = classify_product("GPT Business Team K12 自动拉 无质保")
    assert result.slug == "chatgpt-k12"
    assert "K12" in result.tags
    assert "无质保" in result.risk_flags


def test_plus_excludes_api():
    result = classify_product("ChatGPT Plus 直充一个月")
    assert result.slug == "chatgpt-plus"
    assert "直充" in result.tags


@pytest.mark.parametrize(
    ("title", "slug"),
    [
        ("GP.T Plus 菲区 CDK", "chatgpt-plus"),
        ("GTP Pro 5x 菲区充值", "chatgpt-pro-100"),
        ("PRO 20X 官方充值月卡", "chatgpt-pro-200"),
        ("G Pro X20 官方充值月卡", "chatgpt-pro-200"),
        ("G Pro 5倍官方充值月卡", "chatgpt-pro-100"),
        ("G Pro X200 官方充值月卡", "chatgpt-pro-200"),
        ("G Plus 官方充值", "chatgpt-plus"),
        ("Gro Heavy 速刷成品号", "grok-heavy"),
        ("Supergro 30刀月卡", "grok-super"),
        ("Gro-free 普号", "grok-account"),
    ],
)
def test_16688_aliases_are_platform_specific(title: str, slug: str):
    assert classify_product(title, source_platform="16688").slug == slug
    assert classify_product(title).slug is None


@pytest.mark.parametrize(
    ("title", "category", "expected"),
    [
        ("【自营】gro Premium 4x 30刀正价年卡", "🕳️Gro Plus/Premium 充值", "grok-premium"),
        ("【自营】gro Premium 4x 30刀正价月卡", "🕳️Gro Plus/Premium 充值", "grok-premium"),
        ("【自营】gro Plus 充值月卡", "🕳️Gro Plus/Premium 充值", "grok-plus"),
        ("gro Premium 4x 月卡", "Gro", "grok-premium"),
        ("gro Plus 月卡", "Gro 充值", "grok-plus"),
        ("gro Premium 套餐", "游戏点卡", None),
    ],
)
def test_gro_shorthand_requires_gro_or_grok_category_outside_16688(title: str, category: str, expected: str | None):
    assert classify_product(title, category=category).slug == expected


@pytest.mark.parametrize(
    ("title", "category", "expected"),
    [
        ("GP.T Plus 使用指南", "", None),
        ("G Plus 镜像站", "", None),
        ("G Plus API额度", "", "openai-api-credit"),
        ("Gmail API额度", "", None),
        ("百度网盘 API额度", "", None),
        ("API额度", "Gmail", None),
        ("API额度", "百度网盘", None),
        ("G Plus 成品号 附使用教程", "", "chatgpt-plus"),
    ],
)
def test_16688_aliases_reject_non_products_and_preserve_api_classification(title: str, category: str, expected: str | None):
    assert classify_product(title, category, source_platform="16688").slug == expected


@pytest.mark.parametrize("title", [
    "IOS 【质保30天】 PLUS 订阅 官方充值 免排队 秒充(1-10分钟到账)（可屯卡）",
    "ios正规plus年卡全程质保",
])
def test_16688_recharge_category_identifies_brandless_plus(title):
    result = classify_product(title, "G直充", source_platform="16688")
    assert (result.slug, result.confidence) == ("chatgpt-plus", 88)
    assert classify_product(title, source_platform="16688").slug is None
    assert classify_product(title, "G直充", source_platform="ldxp").slug is None
    assert classify_product(title, "G直充 G直充", source_platform="16688").slug == "chatgpt-plus"
    assert classify_product(title, "其他G直充商品", source_platform="16688").slug is None


@pytest.mark.parametrize("title", ["Go会员", "Go订阅", "go cdk"])
def test_16688_recharge_category_preserves_go_description_context(title):
    assert classify_product(title, "G直充", "G Go", source_platform="16688").slug == "chatgpt-go"


@pytest.mark.parametrize(("title", "expected"), [
    ("百度网盘 Plus 年卡", None),
    ("Gmail Plus 年卡", None),
    ("Plus 使用指南", None),
    ("Plus 镜像站", None),
    ("Plus 中转 API额度", None),
    ("Plus 手机接码 CDK", "chatgpt-access-service"),
    ("Plus 实卡号码", "chatgpt-access-service"),
    ("Plus 提链 CDK", "chatgpt-access-service"),
    ("Plus 普号", "chatgpt-account"),
    ("普通商品", None),
    ("Perplexity Plus 年卡", None),
    ("Claude Pro 官方充值", "claude-pro"),
    ("Gemini Advanced 官方充值", "gemini-advanced"),
    ("G pro5x 订阅 官方充值", "chatgpt-pro-100"),
    ("G pro 20x 订阅 官方充值", "chatgpt-pro-200"),
])
def test_16688_recharge_category_preserves_title_identity(title, expected):
    assert classify_product(title, "G直充", source_platform="16688").slug == expected


@pytest.mark.parametrize("description", ["支持 ChatGPT 和 Claude", "Perplexity Plus 年卡"])
def test_16688_recharge_category_does_not_override_conflicting_description(description):
    assert classify_product("ios正规plus年卡全程质保", "G直充", description, source_platform="16688").slug is None


def test_16688_alias_can_use_description_context():
    result = classify_product(
        "官方充值 Plus CDK",
        "AI与效率",
        "商品内容：GP.T Plus 1个月，官方订阅充值",
        source_platform="16688",
    )
    assert result.slug == "chatgpt-plus"


@pytest.mark.parametrize(
    ("title", "slug"),
    [
        ("ChatGPT Free 成品号", "chatgpt-account"),
        ("GPT Team 团队邀请 月付", "chatgpt-business"),
        ("ChatGPT K12 自动拉", "chatgpt-k12"),
        ("GPT PRO 成品号（5x）无质保版", "chatgpt-pro-100"),
        ("ChatGPT 5✖️Pro 一个月", "chatgpt-pro-100"),
        ("ChatGPT Pro x 20 会员", "chatgpt-pro-200"),
        ("GPT Pro20× 一个月", "chatgpt-pro-200"),
        ("ChatGPT Pro 200刀会员", "chatgpt-pro-200"),
        ("ChatGPT Pro 5天账号", "chatgpt-pro"),
        ("ChatGPT Pro 20刀账号", "chatgpt-pro"),
        ("ChatGPT Pro 500x账号", "chatgpt-pro"),
        ("ChatGPT Pro 5倍成品号", "chatgpt-pro-100"),
        ("【官方代充】Codex Pro 20x 200刀 月卡（源头代充）", "chatgpt-pro-200"),
        ("GPT Pro【官方充值｜月卡｜5x/20x | 质保30天订阅+封号】 · 200刀PRO", "chatgpt-pro-200"),
        ("GPT Pro【官方充值｜月卡｜5x/20x | 质保30天订阅+封号】 · 100刀PRO", "chatgpt-pro-100"),
        ("GPT-PRO代充-充自己号《正规充值》 · 100刀PRO", "chatgpt-pro-100"),
        ("ChatGPT Pro｜续费充值（月卡）【 5x / 100刀】 · 标准版", "chatgpt-pro-100"),
        ("ChatGPT Pro｜续费充值（月卡）【 20x / 200刀】 · 标准版", "chatgpt-pro-200"),
        ("gpt-200刀", "chatgpt-pro-200"),
        ("gpt pro一个月100刀的自助卡密质保", "chatgpt-pro-100"),
        ("gpt pro一个月200刀的自助卡密质保", "chatgpt-pro-200"),
        ("GPT Plus 官方充值", "chatgpt-plus"),
        ("ChatGPT Go 正规充值", "chatgpt-go"),
        ("一个月 GPT Go会员 美区订阅", "chatgpt-go"),
    ],
)
def test_openai_mainstream_tiers_are_distinct(title: str, slug: str):
    assert classify_product(title).slug == slug


def test_production_reclassified_pro_offers():
    assert classify_product("PRO200刀有质保20X【正规充值】 可以续费 客服转账免手续费", category="OpenAI Pro 20X 充值").slug == "chatgpt-pro-200"
    assert classify_product("正规G Pro直充【20X-200刀款】 月卡套餐 全程质保订阅，同步官方退款政策", category="OpenAI Pro 20X 充值").slug == "chatgpt-pro-200"
    assert classify_product("【官方代充】G Pro 200刀 20x 1-5分钟到账", category="OpenAI Pro 20X 充值").slug == "chatgpt-pro-200"
    assert classify_product("纯plus+pro—200刀", category="codex API").slug == "chatgpt-pro-200"


def test_explicit_title_tier_wins_over_a_wrong_source_category():
    result = classify_product("GPT Plus 官方充值", "GPT Pro 20X 充值", "Pro 20x 专区")
    assert result.slug == "chatgpt-plus"


@pytest.mark.parametrize("price", [None, 15.00])
def test_explicit_title_plus_exclusion_wins_without_a_low_price(price):
    assert classify_product("ChatGPT Plus账号 不含Plus", "GPT Plus", price=price).slug == "chatgpt-account"


def test_go_title_is_not_swallowed_by_a_combined_team_category():
    result = classify_product("ChatGPT Go 正规充值", "GPT Team/Go")
    assert result.slug == "chatgpt-go"


@pytest.mark.parametrize(
    ("title", "category", "slug"),
    [
        ("全新微软邮箱，已注册好ChatGPT（不含plus）", "GPT Free", "chatgpt-account"),
        ("Chatgpt普通账号", "GPT Free", "chatgpt-account"),
        ("gpt free（免费账号）iCloud邮箱", "GPT Free", "chatgpt-account"),
        ("GPT PLUS镜像站(天卡)", "GPT", None),
        ("ChatGPT Plus土区稳定订阅保姆级教程", "教程", None),
        ("多平台 AI 账号自动注册与管理·协议化付款一键开通 Chat机皮替 Plus使用教程", "全部", None),
        ("买了成品号，最好用2FA修改教程，链接在这", "全部", None),
        ("free账号免手机验证使用codex 指南", "全部", None),
        ("GPT Plus成品号｜已接码 支持二验｜可邮箱登录 附登录教程 不以不会使用为由进行退款！", "全部", "chatgpt-plus"),
        ("GPT-Plus授权神器 自动化授权+接码+CPA文件生成", "AI工具", None),
        ("UPI PLUS批量提链CDK", "GPT PLUS 提链", "chatgpt-access-service"),
        ("GPT-Plus印度UPI扫码对接（CDK）", "GPT", "chatgpt-access-service"),
        ("GPT Cyber认证【Persona认证】", "GPT 直充", "chatgpt-access-service"),
        ("1个月 gpt PULS会员 IOS订阅", "GPT官方充值", "chatgpt-plus"),
        ("plsu 成品", "GPT", "chatgpt-plus"),
        ("100刀额度", "ChatGPT", None),
    ],
)
def test_plus_catalog_rejects_free_and_non_subscription_items(title: str, category: str, slug: str | None):
    assert classify_product(title, category).slug == slug


def test_plus_does_not_inherit_tier_tags_from_description():
    result = classify_product("ChatGPT Plus 成品号", "GPT", "支持 Team、Business 和 K12")
    assert result.slug == "chatgpt-plus"
    assert not ({"Team", "Business", "K12"} & set(result.tags))


@pytest.mark.parametrize(
    ("description", "delivery_type"),
    [
        ("3人共享账号，随机分配", "shared_pool"),
        ("体验版日抛，当天失效", "trial_account"),
        ("仅提供中转 API，不交付账号", "relay_api"),
        ("只可反代，没有账号密码", "session_token"),
    ],
)
def test_description_restrictions_override_finished_account_title(description: str, delivery_type: str):
    result = classify_product("ChatGPT Plus 成品号", "GPT Plus", description)
    assert result.delivery_type == delivery_type
    if delivery_type in {"shared_pool", "trial_account", "relay_api"}:
        assert result.is_comparable is False


def test_openai_description_can_refine_an_already_identified_product():
    result = classify_product("ChatGPT 独享账号", "OpenAI", "Business Team 自动拉入")
    assert result.slug == "chatgpt-business"


@pytest.mark.parametrize(
    ("title", "category"),
    [
        ("自用订阅链接30天60G", "网络加速"),
        ("小红书自动化工具月卡", "自动化工具"),
        ("StyleMe Chrome插件 API额度", "浏览器插件"),
        ("百度网盘 Plus 成品号", "网盘账号"),
        ("Netflix Plus账号", ""),
        ("Netflix Plus账号", "GPT Plus"),
        ("Spotify Plus会员", ""),
        ("WPS Plus账号", ""),
        ("多模型 API KEY", "GPT | Gemini | Claude | Grok"),
        ("Codex/Claude 官方中转API 50美元", "ChatGPT"),
        ("X Premium Business 企业认证", "企业服务"),
    ],
)
def test_unrelated_products_are_not_classified(title: str, category: str):
    assert classify_product(title, category).slug is None


def test_description_cannot_supply_missing_brand_context():
    result = classify_product("高级会员月卡", "效率工具", "支持 ChatGPT，售出不退")
    assert result.slug is None
    assert "限制退款" in result.risk_flags


def test_chatgpt_accounts_that_are_already_phone_verified_are_not_service_offers():
    assert classify_product("ChatGPT Plus 成品号 已接码").slug == "chatgpt-plus"
    assert classify_product("ChatGPT Free 账号 已接码").slug == "chatgpt-account"


@pytest.mark.parametrize(
    ("title", "category", "slug"),
    [
        ("plus成品号", "chat plus 成品号", "chatgpt-plus"),
        ("谷歌邮件 成品 Plus", "Open Ai", "chatgpt-plus"),
        ("谷歌邮件 成品 Plus", "全部", "chatgpt-plus"),
        ("Codex 账号独享", "AI账号", "chatgpt-plus"),
        ("OpenAI Codex 手机接码", "Open Ai", "chatgpt-access-service"),
        ("【源头】8.31🚀新 codex plus账号 已接马【带rt】，sub2 CPA格式", "", "chatgpt-plus"),
        ("Go菲区CDK｜官方充值｜1个月｜质保订阅30天", "Codex", "chatgpt-go"),
        ("Codex Go 1个月【质保30天】【自动卡充】", "", "chatgpt-go"),
        ("GPT free账号【已接码】codex(50起)", "", "chatgpt-account"),
        ("codex接码|美国实卡一次性接码|可无限自助换号", "", "chatgpt-access-service"),
        ("GPT-Plus-成品，需要使用CODEX自行绑定手机", "GPT", "chatgpt-plus"),
        ("Gmail GPT Free 已开2fa，开plus专用", "GPT Free", "chatgpt-account"),
        ("plus ( Codex已接马 | 质保首登 )", "", "chatgpt-plus"),
        ("【质保首登】codex PLUS 重置号，已接马，仅反代无账密【请看商品简介】", "", "chatgpt-plus"),
        ("【自营】Plus 已接马 仅反代，发CDK 不可网页 不可囤", "", "chatgpt-plus"),
        ("GP Plus质保25天gmail越南渠道 苹果原生支付Codex（超稳）", "", "chatgpt-plus"),
        ("GP Plus质保30天gmail越南渠道-苹果原生支付Codex（超稳）", "", "chatgpt-plus"),
        ("直卡PLUS,未接马，半小时内保首登", "", "chatgpt-plus"),
        ("《越南》G plus/未接马/质保首登/可登录网页版/登录codex需自行接马", "", "chatgpt-plus"),
        ("长效周限额team 已接马 质保首登! 可刷新凭证", "", "chatgpt-business"),
        ("印度uip-PLUS-icloud邮箱-保首登", "", "chatgpt-plus"),
        ("菲律宾直卡PLUS-质保首登-icloud邮箱-Codex未接马-不保证可以使用24小时", "", "chatgpt-plus"),
        ("G Plus 未接马 质保首登 7.22新号", "", "chatgpt-plus"),
        ("多国家PLUS-质保首登-icloud邮箱-Codex未接马-不保证可以使用24小时", "", "chatgpt-plus"),
        ("韩国-PLUS-icloud邮箱-保首登", "", "chatgpt-plus"),
        ("GPT PLUS 接码 全球多地区", "接码", "chatgpt-access-service"),
        ("G Free-账密 RT/AT-长效outlook-适合各类业务(可网页反代，除Codex)", "G free", "chatgpt-account"),
        ("免接码 G Free -Json 批发 【反代专用】", "全部", "chatgpt-account"),
        ("Codex Free 100个(雅虎邮箱带rt) 可升级plus 会操作的拍", "Codex Free", "chatgpt-account"),
        ("菲区提炼CDK 次卡 直卡支付链接 4361 5502 卡头开通plus必备", "代充", "chatgpt-access-service"),
        ("美区实卡号码 成 功 率99 大概3-5天卡", "OpenAI 接码", "chatgpt-access-service"),
        ("Claude 基础账号", "AI账号", "claude-account"),
        ("Claude注册 实体手机号接码（codex接码另拍）", "Claude", "verification-claude"),
        ("Claude Pro 一个月", "AI会员", "claude-pro"),
        ("Claude MAX 5X成品号、代开（需要联系客服，质保一个月）", "Claude", "claude-max-5x"),
        ("Claude max 20x 黑冲成品号 质保30天订阅", "Claude", "claude-pro-20x"),
        ("Claude-20X-CDK（质保不掉订阅）", "Claude", "claude-pro-20x"),
        ("Claude Team 团队版席位 独享组织", "Claude", "claude-team"),
        ("Claude 团队邀请车位 质保全月", "Claude", "claude-team"),
        ("Claude-Kiro API KEY 100M Token", "GPT | Gemini | Claude | Grok", "claude-api-access"),
        ("Gemini 成品号", "AI账号", "gemini-account"),
        ("Google One AI 一个月", "AI会员", "gemini-subscription"),
        ("Gemini API KEY", "AI接口", "gemini-api-access"),
        ("SuperGrok 代充值", "AI会员", "grok-super"),
        ("Grok Super 正规充值", "AI会员", "grok-plan-super"),
        ("Grok 成品号", "AI账号", "grok-account"),
        ("Grok API Token", "AI接口", "grok-api-access"),
        ("X（Twitter） Premium会员直充卡密", "Grok", "x-premium"),
        ("X Premium Basic 一个月官方直充", "AI会员", "x-premium-basic"),
        ("X Premium+ 12个月官方直充", "Grok 充值", "x-premium-plus"),
        ("Twitter Blue 月卡", "社交会员", "x-premium"),
        ("X账号 成品号｜邮箱已验证｜附2FA｜首登保障", "Twiiter X 账号", "x-account"),
        ("Twitter 普通账号", "社交账号", "x-account"),
        ("X Account", "", "x-account"),
        ("X Premium 成品号", "X账号", "x-premium"),
        ("X Premium 12个月，包含同时长 SuperGrok", "Grok 充值", "x-premium"),
        ("SuperGrok 年卡，附赠 X Premium+", "Grok", "grok-super"),
        ("高级会员直充一个月", "Claude", "claude-subscription"),
        ("Codex 美区卡自助接收验证码 美国TM实体卡 有效期内无限接码", "接码服务", "chatgpt-access-service"),
        ("Super Grok稳定特殊渠道周卡 成品号", "Grok", "grok-super"),
        ("Super Grok 稳定正规渠道季卡 成品号", "Grok", "grok-super"),
        ("Super Grok 稳定特殊渠道月卡 直充月卡 质保激活", "Grok", "grok-super"),
        ("Super gro 稳定正规渠道 季卡 直充季卡 质保订阅", "Grok", "grok-super"),
        ("Super Grok Heavy 特殊渠道 直充月卡 质保激活", "Grok", "grok-heavy"),
        ("Super Grok Heavy 特殊渠道 季卡 成品号", "Grok", "grok-heavy"),
        ("OpenAI Team 独立车位 / ChatGPT Team 团队版席位 自动拉", "Team", "chatgpt-business"),
    ],
)
def test_target_brand_products_are_classified(title: str, category: str, slug: str):
    assert classify_product(title, category).slug == slug


def test_stock_normalization():
    assert normalize_stock("有货", None) == "in_stock"
    assert normalize_stock("", 0) == "out_of_stock"


@pytest.mark.parametrize(
    ("title", "slug"),
    [
        # Keep these in sync with pipeline/tests/test_classifier.py: the API and
        # the pipeline must route the same title to the same product slug.
        ("Cursor Pro 官方代充 1个月", "cursor-pro"),
        ("Cursor Business 商业版 团队席位", "cursor-business"),
        ("Cursor Team 团队版席位 独享组织", "cursor-business"),
        ("Cursor 账号 独享首登成品号", "cursor-account"),
        ("Cursor 日卡 体验版", "cursor-subscription"),
        ("Cursor 直充月卡 官方代充", "cursor-subscription"),
    ],
)
def test_cursor_matches_the_pipeline_classifier(title: str, slug: str):
    assert classify_product(title).slug == slug


@pytest.mark.parametrize(
    "title",
    [
        "智谱清言 会员连续包月",
        "智谱 GLM-4 API 额度 Key Token",
        "智谱账号 开发者账号",
        "智普清言 会员直充",
        "智谱 BigModel API 资源包",
    ],
)
def test_retired_zhipu_titles_never_enter_the_public_catalog(title: str):
    result = classify_product(title)
    assert not (result.slug or "").startswith("zhipu-")


@pytest.mark.parametrize(
    ("value", "count", "expected"),
    [
        ("unavailable", 0, "unavailable"),
        ("not available", 5, "unavailable"),
        ("not in stock", 5, "out_of_stock"),
        ("not purchasable", None, "unavailable"),
        ("没有货", 0, "out_of_stock"),
        ("available", 0, "out_of_stock"),
        ("available", None, "in_stock"),
        ("low stock", 1, "in_stock"),
        ("unlimited", None, "in_stock"),
    ],
)
def test_stock_status_negations_take_priority(value, count, expected):
    assert normalize_stock(value, count) == expected


@pytest.mark.parametrize(
    ("title", "category", "slug", "delivery_type", "comparable"),
    [
        ("美区成品号，带接码链接，不是Plus", "GPT-plus半成品号", "chatgpt-account", "finished_account", True),
        ("ChatGPT Plus号池标准套餐", "GPT Plus", "chatgpt-plus", "shared_pool", False),
        ("ChatGPT Plus体验版日抛", "GPT Plus", "chatgpt-plus", "trial_account", False),
        ("ChatGPT Plus官方直充一个月", "GPT Plus", "chatgpt-plus", "subscription_recharge", True),
        ("ChatGPT Plus半成品未接码", "GPT Plus", "chatgpt-plus", "semi_finished_account", True),
        ("Codex中转站 API额度", "GPT-plus", None, "relay_api", False),
        ("GPT Team团队邀请车位", "GPT Team", "chatgpt-business", "team_seat", True),
        ("Codex 美区卡自助接收验证码 美国TM实体卡 有效期内无限接码", "接码服务", "chatgpt-access-service", "verification_service", True),
        ("Super Grok 稳定特殊渠道月卡 直充月卡 质保激活", "Grok", "grok-super", "subscription_recharge", True),
        ("Super Grok Heavy 特殊渠道 季卡 成品号", "Grok", "grok-heavy", "finished_account", True),
    ],
)
def test_delivery_form_controls_comparability(title: str, category: str, slug: str | None, delivery_type: str, comparable: bool):
    result = classify_product(title, category)
    assert result.slug == slug
    assert result.delivery_type == delivery_type
    assert result.is_comparable is comparable


def test_decision_facts_and_fingerprint_are_stable_across_date_prefixes():
    first = classify_product("7.26 ChatGPT Plus 成品号", "GPT", "月卡，质保首登，支持网页和 Codex")
    second = classify_product("7/27 ChatGPT Plus 成品号", "GPT", "月卡 质保首登 支持网页和 Codex")
    assert first.service_period == "one_month"
    assert first.warranty == "first_login"
    assert first.use_scenarios == ["web", "codex"]
    assert first.item_fingerprint == second.item_fingerprint


@pytest.mark.parametrize(
    ("title", "period"),
    [
        ("X Premium 3个月官方直充", "three_months"),
        ("X Premium 六个月全程质保", "six_months"),
        ("X Premium+ 12个月官方直充", "one_year"),
        ("X Premium 11个月官方直充", "unknown"),
        ("X Premium 17天官方直充", "unknown"),
        ("X Premium 124小时官方直充", "unknown"),
        ("X Premium 1个月官方直充", "one_month"),
        ("X Premium 7天官方直充", "one_week"),
        ("X Premium 15天官方直充", "fifteen_days"),
        ("X Premium 115天官方直充", "unknown"),
        ("X Premium 24小时官方直充", "one_day"),
    ],
)
def test_x_premium_service_periods(title: str, period: str):
    assert classify_product(title).service_period == period


@pytest.mark.parametrize(
    ("duration", "expected"),
    [
        ("11小时", "unknown"),
        ("13天", "unknown"),
        ("17天", "unknown"),
        ("124小时", "unknown"),
        ("11个月", "unknown"),
        ("1小时", "one_hour"),
        ("24小时", "one_day"),
        ("3天", "three_days"),
        ("7天", "seven_days"),
        ("15天", "fifteen_days"),
        ("115天", "unknown"),
        ("30天", "subscription_term"),
        ("1个月", "subscription_term"),
    ],
)
def test_warranty_quantity_boundaries(duration, expected):
    assert classify_product(f"ChatGPT Plus 账号 质保{duration}").warranty == expected
    assert classify_product(f"ChatGPT Plus 账号 {duration}质保").warranty == expected


def test_title_period_wins_over_fulfillment_time_in_description():
    result = classify_product("X Premium 3个月官方直充", "Grok 充值", "下单后24小时内发货")
    assert result.service_period == "three_months"
    unspecified = classify_product("X（Twitter） Premium会员直充卡密", "Grok", "24小时内发货")
    assert unspecified.service_period == "unknown"


def test_title_warranty_wins_over_narrower_description_exclusions():
    result = classify_product("X Premium 3个月全程质保订阅", "Grok", "封号无质保，其他情况质保到期")
    assert result.warranty == "subscription_term"


@pytest.mark.parametrize(
    ("title", "category"),
    [
        ("Nume API 10$ plus分组 0.07", "GPT-plus半成品号"),
        ("纯plus-G(cx,5,4)—100刀", "GPT-plus半成品号"),
        ("纯plus-G(cx,5,4)—10刀", "GPT-plus半成品号"),
        ("纯plus-G(cx,5,4)—200刀", "GPT-plus半成品号"),
        ("纯plus-G(cx,5,4)—10刀", "codex中转站"),
        ("纯plus-G(cx,5,4)—100刀", "codex中转站"),
        ("纯plus-G(cx,5,4)—200刀", "codex中转站"),
        ("GPTplus中转300刀", "GPT-plus半成品号"),
        ("GPTplus50刀", "GPT-plus半成品号"),
        ("plus10刀不限时，看好说明再买", "GPT-plus半成品号"),
        ("plus20刀不限时，看好说明再购买", "GPT-plus半成品号"),
        ("10刀不限时 PLUS/PRO号池", "GPT-plus半成品号"),
    ],
)
def test_relay_groups_and_non_20_dollar_quotas_rejected_from_plus(title: str, category: str):
    result = classify_product(title, category)
    assert result.slug is None, f"{title} in {category} should not classify into {result.slug}"


@pytest.mark.parametrize(
    ("title", "category", "description", "expected_slug", "expected_delivery", "expected_comparable"),
    [
        ("支付宝原价订阅ChatGPT Plus，保姆教程持续更新....", "Gpt", "", None, "unknown", False),
        ("内部教程_Gemini3.1Pro如何开启家庭组？（仅图文教程，不含其他使用指导）", "教程", "", None, "unknown", False),
        ("低价GPT接码渠道Plus接码渠道Codex接码渠道Plus成品号接码渠道", "GPT-plus半成品号", "", None, "unknown", False),
        ("plus pro邀请额度增加 自行使用卖出无售后", "OpenAI 额度充值", "", None, "unknown", False),
        ("【测试商品】不是 GPT PLUS RT号，不要购买", "Gemini", "", None, "unknown", False),
        ("VISA 0刀虚拟卡 485954(Gemini KIRO GPT PAYPAL用不了拍错不退） 有效期两小时", "0刀卡和一刀卡", "", "virtual-card", "virtual_card", True),
        ("plus已接码有rt，无账号和密码，仅支持反代！不会用反代软件的切勿下单！", "gpt", "", "chatgpt-plus", "session_token", True),
        ("自营2- Plus 成品号 已接码 只能反代 json发货 没有账号密码那些", "全部", "只可反代，没有账号密码", "chatgpt-plus", "session_token", True),
        ("ChatGPT / Codex｜美国实体卡接码【30天可续租】", "接码", "", "chatgpt-access-service", "verification_service", True),
        ("OpenAI Pro 20X 额度｜50美金｜OpenAI 5.6-sol｜ OpenAI image2", "20X(无质保)", "", None, "api_credit", False),
        ("G Team bug 子号 最低200刀（无质保，拿着卡密去兑换地址下载JSON文件）", "OpenAI Team/Go", "", "chatgpt-business", "team_seat", True),
        ("长效 周额team", "ChatGPT福利号", "", "chatgpt-business", "team_seat", True),
        ("plus成品号30天10人拼车】plus订阅拼车30天 全程质保🔥", "GPT Plus", "", "chatgpt-plus", "shared_pool", False),
        ("G plus会员拼车号【随机1-4人用】", "GPT Plus", "", "chatgpt-plus", "shared_pool", False),
        ("【质保稳定30天，3人共享账号】", "GPT Plus", "", "chatgpt-plus", "shared_pool", False),
        ("Super Grok官方正规充值1个月（质保30天订阅）", "Grok分组", "", "grok-super", "subscription_recharge", True),
    ("GrokSuper代充值（1个月）", "Grok分组", "", "grok-plan-super", "subscription_recharge", True),
        ("【特惠秒发】独享个人月度会员 官方正规实卡开通", "通用AI", "本商品为 ChatGPT Plus 官方正规独享号，带完整邮箱密码和2FA", "chatgpt-plus", "finished_account", True),
        ("【直充秒发】独立个人订阅 月付质保", "海外会员", "本商品为 Claude Pro 个人会员代充，正规信用卡开通", "claude-pro", "subscription_recharge", True),
        ("【年付特惠】高级版会员 质保一年", "热门AI", "Google Gemini Advanced 1年会员直充，享受2TB空间及最新AI模型", "gemini-advanced", "subscription_recharge", True),
    ],
)
def test_detail_description_and_robust_exclusions(
    title: str,
    category: str,
    description: str,
    expected_slug: str | None,
    expected_delivery: str,
    expected_comparable: bool,
):
    result = classify_product(title, category, description)
    assert result.slug == expected_slug, f"Slug mismatch for '{title}': got {result.slug}"
    assert result.is_comparable is expected_comparable, f"Comparable mismatch for '{title}'"
    if expected_slug is not None:
        assert result.delivery_type == expected_delivery, f"Delivery mismatch for '{title}': got {result.delivery_type}"


@pytest.mark.parametrize(("title", "category", "description", "delivery"), [
    ("PIX Plus成品号 未接马｜账号----密码----2FA未接马", "日抛plus", "发货形式：邮箱----密码----2FA", "semi_finished_account"),
    ("【Upi渠道】Plus独享成品账号 | iCloud邮箱 | 质保首登", "Plus账号", "", "finished_account"),
])
def test_low_price_plus_keeps_plan_when_email_is_part_of_delivery(title, category, description, delivery):
    result = classify_product(title, category, description, source_platform="ldxp", price="4.95")
    assert result.slug == "chatgpt-plus"
    assert result.delivery_type == delivery
    assert result.is_comparable
    assert "abnormal_low_price" in result.risk_flags


def test_low_price_email_or_eligibility_alone_is_not_a_plus_subscription():
    assert classify_product("ChatGPT Plus 注册专用邮箱", "邮箱", price=1.20).slug != "chatgpt-plus"
    result = classify_product("ChatGPT Plus 成品号", "Plus账号", "仅发半价资格号，邮箱交付", price=4.95)
    assert result.slug == "chatgpt-account"


@pytest.mark.parametrize(("title", "delivery"), [
    ("【gopay-Plus】独享成品号｜纯手工注册｜ic｜账密2FA｜未接🐎 | 主页接马低至0.04元/次| 质保首登|", "semi_finished_account"),
    ("Plus独享账号|新注册的upi或pix|未接马|购物30分钟内质保|自己改2fa不售后|codex需要手机接🐎", "semi_finished_account"),
    ("Plus成品号 pix渠道 带账密2fa 未接马 质保一小时内首登 5h", "semi_finished_account"),
    ("【gopay-Plus】独享成品号｜纯手工注册｜ic｜账密2FA｜已接🐎 | 质保首登", "finished_account"),
    ("Open Plus 账号，登录后可更换邮箱", "finished_account"),
    ("GPT 已开通Plus 成品账号", "finished_account"),
    ("ChatGPT Ｐｌｕｓ 日抛 未接马", "trial_account"),
])
@pytest.mark.parametrize("price", [4.60, 7.99, 8, 50, None])
def test_plus_subscription_is_independent_of_price_and_login_method(title, delivery, price):
    result = classify_product(title, "Plus成品号", "发货邮箱和密码，主页另有接码服务。取消订阅会降为 Free。", price=price)
    assert result.slug == "chatgpt-plus"
    assert result.delivery_type == delivery
    assert result.is_comparable == (delivery != "trial_account")
    assert ("abnormal_low_price" in result.risk_flags) == (price is not None and price < 8)


@pytest.mark.parametrize(("title", "description", "expected"), [
    ("ChatGPT Plus 成品号", "并非 Plus，只提供升级资格", "chatgpt-account"),
    ("ChatGPT Plus 成品号", "仅发半价资格号，邮箱交付", "chatgpt-account"),
    ("ChatGPT Plus 代充专用底号", "", "chatgpt-account"),
    ("Plus半价资格账号，试用1-3个月随机(不是 成品Plus!!!) 住宅IP注册", "该账号并未直接开通 Plus 订阅", "chatgpt-account"),
    ("ChatGPT Plus 半价资格账号｜非成品号 · DEFAULT", "本商品不是成品 Plus 会员！", "chatgpt-account"),
    ("ChatGPT Plus 半价直充｜需账号有半价资格没有别拍退款扣百分之20·非成品号", "", "chatgpt-plus"),
    ("半价资格plus会员成品号订阅质保一个月当日开，不能屯无邮箱接码只有2fa", "", "chatgpt-plus"),
    ("ChatGPT Plus 已订阅独享成品号（非代充底号）", "", "chatgpt-plus"),
    ("ChatGPT Plus 独享成品号，无需提供底号", "", "chatgpt-plus"),
    ("ChatGPT Plus 商家提供升级底号", "", "chatgpt-account"),
    ("ChatGPT Plus 代充 需底号", "", "chatgpt-plus"),
    ("ChatGPT Plus 成品号", "本商品仅售注册专用邮箱", "email-account"),
    ("ChatGPT Plus 已订阅独享成品号", "如交付的账号未开通 Plus 请前往售后专区申请补发", "chatgpt-plus"),
    ("ChatGPT Plus 成品号", "自动发货｜附带邮箱（注册专用邮箱）", "chatgpt-plus"),
    ("ChatGPT Plus 成品号", "自动发货｜附带邮箱（本商品未开通 Plus）", "chatgpt-account"),
    ("ChatGPT Plus 成品号", "实际交付的账号未开通 Plus 请前往会员专区升级", "chatgpt-account"),
    ("ChatGPT Plus 成品号", "本商品未开通<br>Plus 会员", "chatgpt-account"),
    ("ChatGPT Plus 独享成品号", "（附带接码｜赠送注册专用邮箱）", "chatgpt-plus"),
    ("ChatGPT Plus 已订阅独享成品号", "如发现交付的账号未开通 Plus 请前往售后专区申请补发", "chatgpt-plus"),
    ("ChatGPT Plus 成品号", "自动发货，附带邮箱！本商品未开通 Plus", "chatgpt-account"),
    ("ChatGPT Plus 成品号", "交付账号未开通 Plus 请前往会员专区升级", "chatgpt-account"),
    ("ChatGPT Plus 账号", "本商品不含成品 Plus 会员，账号需自行付费升级", "chatgpt-account"),
    ("ChatGPT Plus 账号", "本商品未开通 Plus（若遇到以下问题，请联系客服）", "chatgpt-account"),
    ("ChatGPT Plus 独享成品号", "未开通 Plus 的账号请移步普号专区购买", "chatgpt-plus"),
    ("ChatGPT Plus 独享成品号", "（附带接码，赠送注册专用邮箱）", "chatgpt-plus"),
    ("ChatGPT Plus 半价直充", "本商品不含成品 Plus 会员账号，直接给您的账号充值", "chatgpt-plus"),
    ("ChatGPT Plus 账号", "（附赠邮箱）未订阅", "chatgpt-account"),
    ("ChatGPT Plus 账号", "（附带邮箱，未开通 Plus）", "chatgpt-account"),
    ("ChatGPT Plus 账号", "本商品不含成品 Plus 会员，需自行付费升级", "chatgpt-account"),
    ("ChatGPT Plus 独享成品号", "若遇到以下情况，Plus 未激活或无法使用，请联系客服", "chatgpt-plus"),
    ("ChatGPT Plus 账号", "本商品仅出售未开通 Plus 的账号请看清楚再下单", "chatgpt-account"),
    ("ChatGPT Plus 账号", "若有疑问请联系客服，仅出售半价资格账号，不含 Plus", "chatgpt-account"),
    ("ChatGPT Plus 半价直充｜需半价资格账号", "", "chatgpt-plus"),
    ("ChatGPT Plus 半价直充", "本商品不是成品 Plus 账号，是给您的账号充值", "chatgpt-plus"),
    ("ChatGPT Plus 已订阅独享成品号", "仅出售半价资格账号的链接请到首页查看", "chatgpt-plus"),
    ("ChatGPT Plus 已订阅独享成品号（附带半价资格账号）", "", "chatgpt-plus"),
    ("ChatGPT Plus 商家提供代充服务无需提供底号", "", "chatgpt-plus"),
    ("ChatGPT Plus 独享成品号", "售后说明：若账号未开通 Plus，请联系客服。", "chatgpt-plus"),
    ("ChatGPT Plus 独享成品号", "交付已开通 Plus 的独享账号（附赠注册专用邮箱）。", "chatgpt-plus"),
    ("ChatGPT Plus 账号", "仅出售资格号（会员需另购）。", "chatgpt-account"),
    ("ChatGPT Plus 商家提供代充底号", "", "chatgpt-account"),
    ("ChatGPT Plus 成品号（不提供代充底号）", "", "chatgpt-plus"),
    ("ChatGPT Plus 代充 买家下单后提交底号", "", "chatgpt-plus"),
    ("ChatGPT Plus 账号", "如果需要成品号请看首页，此链接仅售资格号，不含 Plus", "chatgpt-account"),
    ("ChatGPT Plus 成品号", "本商品仅售资格号（会员需另购）", "chatgpt-account"),
    ("ChatGPT Plus 独享成品号", "主页另有未开通 Plus 的账号", "chatgpt-plus"),
    ("ChatGPT Plus 独享成品号", "更多套餐请到首页查看，未开通 Plus 的账号也有货", "chatgpt-plus"),
    ("ChatGPT Plus 代充 底号", "", "chatgpt-account"),
    ("ChatGPT Plus 代充 买家提供升级底号", "", "chatgpt-plus"),
    ("ChatGPT Plus 账号", "账号不含 Plus，升级请到首页购买", "chatgpt-account"),
    ("ChatGPT Plus 独享成品号", "如果取消订阅，该账号将不含 Plus 权益", "chatgpt-plus"),
    ("ChatGPT Plus 独享成品号，不用自备底号", "", "chatgpt-plus"),
    ("ChatGPT Plus 账号", "如需成品号请看首页，此链接仅售资格号，不含 Plus", "chatgpt-account"),
    ("ChatGPT Plus 独享成品号", "未开通 Plus 的账号请到首页购买", "chatgpt-plus"),
    ("ChatGPT Plus 独享成品号", "如需成品号请看首页，当前商品只售资格号", "chatgpt-account"),
    ("ChatGPT Plus 独享成品号", "如果取消订阅，就不含 Plus 权益。", "chatgpt-plus"),
    ("ChatGPT Plus 独享成品号", "本商品仅发升级资格号（详情请看主页）。", "chatgpt-account"),
    ("ChatGPT Plus 独享成品号", "无需自行升级 Plus", "chatgpt-plus"),
    ("ChatGPT Plus 独享成品号", "需自行升级 Plus", "chatgpt-account"),
    ("ChatGPT Plus 独享成品号", "另一个产品仅提供接码，本商品仅售资格号", "chatgpt-account"),
    ("ChatGPT Plus 独享成品号", "其他商品仅提供接码服务", "chatgpt-plus"),
    ("ChatGPT Plus 独享成品号", "另一个产品只提供邮箱，取消订阅后无订阅", "chatgpt-plus"),
    ("ChatGPT Plus 独享成品号", "其他商品仅提供接码服务。本商品仅发半价资格号", "chatgpt-account"),
    ("ChatGPT Plus 成品号", "未订阅，请自行开通 Plus", "chatgpt-account"),
    ("ChatGPT Plus 成品号 未订阅", "", "chatgpt-account"),
    ("ChatGPT Plus 成品号", "只提供手机接码", "chatgpt-access-service"),
    ("ChatGPT Plus 成品号", "仅出售注册邮箱", "email-account"),
    ("ChatGPT Plus 代接码服务", "", "chatgpt-access-service"),
    ("ChatGPT Plus 成品号", "仅限首登，附赠半价资格号", "chatgpt-plus"),
    ("ChatGPT Plus 成品号", "仅支持反代，没有账号密码", "chatgpt-plus"),
])
@pytest.mark.parametrize("price", [4.80, 39])
def test_plus_explicit_delivery_qualifications(title, description, expected, price):
    result = classify_product(title, "Plus成品号", description, price=price)
    assert result.slug == expected
    if "仅支持反代" in description:
        assert result.delivery_type == "session_token"


@pytest.mark.parametrize("title", ["网易云音乐 Plus 成品号", "京东PLUS 独享账号", "百度网盘 Plus 成品号", "iCloud邮箱 自动发货"])
def test_another_brand_or_mailbox_cannot_become_a_paid_chatgpt_plan(title):
    assert classify_product(title, "独享账号", "邮箱，支持升级", price=4.80).slug != "chatgpt-plus"


def test_wholesale_group_ad_is_not_a_plus_account():
    result = classify_product("高质量谷歌号、gmail、codex、Plus 等各类货源批发拿货交流群", "ChatGPT", price=1)
    assert result.slug is None
    assert not result.is_comparable


@pytest.mark.parametrize("term", ["官方直充", "官方直冲", "官充", "卡充", "充值", "代充"])
def test_explicit_plus_recharge_wins_over_a_store_service_category(term):
    result = classify_product(f"Plus {term}", "G / Codex接码", price=4.60)
    assert (result.slug, result.delivery_type) == ("chatgpt-plus", "subscription_recharge")


@pytest.mark.parametrize(("title", "category", "price", "expected"), [
    ("【3个月老号·稳定可用】OpenAI Free 独享成品号（iCloud邮箱｜未接🐎｜账密+2FA+AT｜质保首登）",
     "Codex / Plus", "0.35", "chatgpt-account"),
    ("OpenAI Free 独享成品号", "Codex / Plus", "12.00", "chatgpt-account"),
    ("free  plus订阅半价资格老号--更稳定-- 试用1-3月不等 注意只是资格不是成品",
     "OpenAI Plus", "10.63", "chatgpt-account"),
    ("OpenAI Plus 独享成品号（iCloud邮箱｜未接🐎｜质保首登）", "Codex / Plus", "4.60", "chatgpt-plus"),
    ("ChatGPT Plus 半价直充 需自备半价资格账号", "Codex / Plus", "9.89", "chatgpt-plus"),
])
def test_free_accounts_in_combined_plus_categories(title, category, price, expected):
    result = classify_product(title, category, source_platform="ldxp", price=price)
    assert result.slug == expected
    if expected == "chatgpt-account":
        assert "abnormal_low_price" not in result.risk_flags


@pytest.mark.parametrize(("title", "description", "expected"), [
    ("G（Plus特别优惠 首月 $10/月）——仅Plus半价名额｜不是成品Plus｜不是代充", "需自行完成订阅", "chatgpt-account"),
    ("Plus 官方直充", "过期号 无订阅 free 号均可使用", "chatgpt-plus"),
    ("ChatGPT Plus 月订阅代充，不仅提供 Plus 优惠名额，还负责开通一个月", "", "chatgpt-plus"),
    ("ChatGPT Plus 仅提供 Plus 优惠名额", "", "chatgpt-account"),
    ("ChatGPT Plus", "本店面向新用户仅售 Plus 优惠名额", "chatgpt-account"),
    ("ChatGPT Plus 月订阅代充", "请只提供 Plus 优惠名额的账号，商家负责开通一个月", "chatgpt-plus"),
    ("ChatGPT Plus 仅售 Plus 优惠名额的账号", "", "chatgpt-account"),
    ("ChatGPT Plus 月订阅代充", "本商品不是仅提供 Plus 优惠名额，还负责开通一个月", "chatgpt-plus"),
    ("ChatGPT Plus 月订阅代充", "买家只提供 Plus 优惠名额截图即可，商家负责开通一个月", "chatgpt-plus"),
    ("ChatGPT Plus", "本商品仅售 Plus 优惠名额", "chatgpt-account"),
    ("Plus 月卡", "官方卡充渠道，过期 无订阅 free账号 可用", "chatgpt-plus"),
    ("Plus 成品号", "无订阅，需自行开通 Plus", "chatgpt-account"),
    ("实卡-PLUS-成品-未接马-支持登录网页端-接马登录codex", "", "chatgpt-plus"),
    ("稳定好货|满额度|PLUS成品|还剩17天左右", "", "chatgpt-plus"),
    ("ChatGPT Plus 代充｜仅有半价资格才能充", "", "chatgpt-plus"),
])
def test_paid_plan_vs_discount_and_recharge_prerequisites(title, description, expected):
    assert classify_product(title, "GPT Plus", description, price=5).slug == expected


def test_chatgpt_plus_low_price_safeguard():
    # Free helper / base account with plus in title demoted to account if price < 8
    res1 = classify_product("Plus底号 可升级", "账号", price=0.30)
    assert res1.slug == "chatgpt-account"

    # Link CDK / payment helper demoted to access service if price < 8
    res2 = classify_product("Plus 提链 支付链接", "服务", price=1.50)
    assert res2.slug == "chatgpt-access-service"

    # Low price plus with no other signals gets abnormal_low_price risk flag
    res3 = classify_product("ChatGPT Plus 官方独享月卡", "GPT", price=4.50)
    assert res3.slug == "chatgpt-plus"
    assert "abnormal_low_price" in res3.risk_flags

    # Normal price plus doesn't get abnormal_low_price
    res4 = classify_product("ChatGPT Plus 官方独享月卡", "GPT", price=15.00)
    assert res4.slug == "chatgpt-plus"
    assert "abnormal_low_price" not in res4.risk_flags

    # Codex 60天-120天无限接马 (even with '质保最少绑定一个账号' and '针对0元试用的plus' in description)
    res5 = classify_product(
        "Codex 60天-120天无限接马（质保最少绑定一个账号)",
        "接码",
        "这个长效的号码就是针对0元试用的plus",
        price=3.50,
    )
    assert res5.slug == "chatgpt-access-service"

    # Relay / quota token with codexplus in title should not be chatgpt-plus
    res6 = classify_product("10刀试用装-CodexPlus-使用时间不限时", "ChatGPT")
    assert res6.slug != "chatgpt-plus"

    # iCloud email with plus mentioned in description under 8 CNY
    res7 = classify_product(
        "iCloud邮箱 自动发货 质保首登",
        "邮箱",
        "自行开通plus后可永久使用",
        price=1.20,
    )
    assert res7.slug != "chatgpt-plus"


@pytest.mark.parametrize(
    ("title", "category", "expected_slug", "expected_delivery"),
    [
        ("Gmail / Google 邮箱", "邮箱", "email-gmail", "finished_account"),
        ("Google Gmail 老号", "谷歌账号", "email-gmail", "finished_account"),
        ("gm ic邮箱 Free 已开通2fa，百分百0元优惠，开plus专用", "GPT Free", "email-icloud", "finished_account"),
        ("谷歌邮箱成品老号，带2FA", "Gemini", "email-gmail", "finished_account"),
        ("Twitter 普通账号", "社交账号", "x-account", "finished_account"),
        ("Outlook Hotmail 邮箱二手", "邮箱", "email-outlook", "finished_account"),
        ("Gmail EDU 教育邮箱短租", "邮箱", "email-education", "finished_account"),
        ("iCloud 隐私邮箱", "邮箱", "email-icloud", "finished_account"),
        ("域名邮箱 拍一发十", "邮箱", "email-account", "finished_account"),
        ("Google / Gemini 接码", "接码", "verification-google", "verification_service"),
        ("Claude 自助接马", "接码", "verification-claude", "verification_service"),
        ("Cursor 接码", "接码", "verification-cursor", "verification_service"),
        ("Instagram / Threads 接码", "接码", "verification-social", "verification_service"),
        ("PayPal 接码", "接码", "verification-paypal", "verification_service"),
        ("通用接码", "接码", "verification-general", "verification_service"),
        ("Bybit 真人 KYC 验证", "验证", "verification-kyc", "verification_service"),
        ("VISA 0刀虚拟卡 485954", "0刀卡和一刀卡", "virtual-card", "virtual_card"),
        ("Apple 礼品卡充值", "礼品卡", "gift-card", "gift_card"),
        ("Discord 高配成品号", "社媒账号", "social-media-account", "finished_account"),
        ("Apple ID 苹果账号 独享", "其他", "apple-id-account", "finished_account"),
        ("VPS 2核4G 年付", "VPS", "vps", "hosting_service"),
    ],
)
def test_auxiliary_catalog_products_are_classified_separately(title, category, expected_slug, expected_delivery):
    result = classify_product(title, category)
    assert result.slug == expected_slug
    assert result.delivery_type == expected_delivery
    assert result.is_comparable is True


def test_ai_account_with_already_bound_email_is_not_promoted_to_email_catalog():
    result = classify_product("ChatGPT Plus 成品号 已接码", "GPT Plus")
    assert result.slug == "chatgpt-plus"


def test_provider_api_quota_is_not_promoted_to_email_catalog():
    assert classify_product("Gmail API额度", "").slug is None
    assert classify_product("API额度", "Gmail").slug is None


@pytest.mark.parametrize(("title", "description", "slug"), [
    ("ChatGPT Plus 成品号", "联系邮箱 Gmail，支持虚拟卡付款，赠礼品卡，VPS部署指南", "chatgpt-plus"),
    ("Gmail 邮箱 可用于 ChatGPT 注册", "支持 Gemini 和 Claude", "email-gmail"),
    ("iCloud 隐私邮箱 无限接收验证码", "", "email-icloud"),
    ("Discord 成品号 已接码 附Outlook邮箱+Token+2FA", "", "social-media-account"),
    ("Apple ID 美区独享账号 附带Gmail邮箱", "", "apple-id-account"),
    ("ChatGPT Plus 官方代充 支持 Apple 礼品卡", "", "chatgpt-plus"),
    ("OpenAI 虚拟卡 5美元", "", "virtual-card"),
    ("Claude Code VPS 云主机 月付", "", "vps"),
    ("Claude 注册 实体手机号接码（Codex接码另拍）", "", "verification-claude"),
    ("Muse 成品账号 已通过KYC", "", "muse-account"),
    ("【教程】VPS 搭建教程", "", None),
    ("礼品卡充值教程", "", None),
    ("普通商品", "本店提供 Gmail、VPS 和虚拟卡", None),
])
def test_auxiliary_rules_ignore_attachments_and_contact_details(title, description, slug):
    assert classify_product(title, description=description).slug == slug


@pytest.mark.parametrize(
    ("title", "category", "description", "source_platform", "price", "expected_slug"),
    [
        # HTML/CSS pollution must not trigger Pro/Max/alias matches.
        ("Claude 基础普号", "Claude", '<div style="max-width:600px"><strong>Pro</strong> tip</div>', "16688", 12.0, "claude-account"),
        ("TG Pro 会员月卡", "其他", "<p>Telegram</p>", "16688", 25.0, None),
        # Substring/non-target brand guards.
        ("Steam 账号直充 100元", "ChatGPT", "", "ldxp", 100.0, None),
        ("MaxAI.me Pro 会员", "AI工具", "", "ldxp", 30.0, None),
        ("Notion Business 3个月权益链接", "06｜Cursor · 编程效率AI", "", "16688", 30.0, None),
        ("Windsurf Pro（支持 Claude / GPT）", "AI 编程工具", "", "ldxp", 80.0, None),
        # Numeric dollar card must not hit "0刀卡" virtual-card rule.
        ("OpenAI API 10刀卡 余额兑换", "API", "", "ldxp", 35.0, "openai-api-credit"),
        ("ChatGPT Pro 200刀卡 官方充值", "ChatGPT", "", "ldxp", 1200.0, "chatgpt-pro-200"),
        # Negations & support team phrases must not hijack tier.
        ("Claude Pro 成品号（非Max，联系售后团队）", "Claude", "", "ldxp", 120.0, "claude-pro"),
        ("ChatGPT Plus 成品号（非Team，售后团队24h在线）", "GPT", "", "ldxp", 88.0, "chatgpt-plus"),
        # Physical card channel & negated SMS must not misclassify as SMS service.
        ("越南实卡渠道GPT PLUS 成品号 带邮箱2FA", "GPT Plus", "", "ldxp", 48.0, "chatgpt-plus"),
        ("ChatGPT Plus 成品号 无接码", "GPT Plus", "", "ldxp", 45.0, "chatgpt-plus"),
        ("ChatGPT Plus 成品号 不用接码", "GPT Plus", "", "ldxp", 45.0, "chatgpt-plus"),
        # Multi-SKU " · " variant precedence.
        ("ChatGPT Plus / Claude Pro · Claude Pro 1个月", "AI", "", "dujiao_next", 120.0, "claude-pro"),
        # Recharge prerequisite wording & explicit Plus with "周额".
        ("ChatGPT Plus 官方直充（支持普号/白号/未绑卡）", "GPT", "", "ldxp", 95.0, "chatgpt-plus"),
        ("帮升级Plus 一个月 官方正规直充", "GPT", "", "ldxp", 100.0, "chatgpt-plus"),
        # API credit category must not let bare dollar amount become Pro subscription.
        ("gpt 100刀", "API额度", "", "ldxp", 200.0, "openai-api-credit"),
    ],
)
def test_p0_classification_bug_regressions(
    title: str,
    category: str,
    description: str,
    source_platform: str,
    price: float,
    expected_slug: str | None,
):
    result = classify_product(
        title,
        category,
        description,
        source_platform=source_platform,
        price=price,
    )
    assert result.slug == expected_slug


def test_p0_hard_block_lowers_confidence_and_records_review_reasons():
    # Pro 200 priced at 15 CNY -> extreme price mismatch hard-blocks auto-approval.
    res_low_pro = classify_product("ChatGPT Pro 200刀 成品号", "GPT", price=15.0)
    assert res_low_pro.slug == "chatgpt-pro-200"
    assert res_low_pro.confidence < 80
    assert "pro_low_price" in res_low_pro.review_reasons

    # SMS service priced at 99 CNY -> hard-blocked.
    res_high_sms = classify_product("OpenAI Codex 手机接码", "接码", price=99.0)
    assert res_high_sms.slug == "chatgpt-access-service"
    assert res_high_sms.confidence < 80
    assert "service_high_price" in res_high_sms.review_reasons

    # Brand detected only from description -> hard-blocked for review.
    res_desc_only = classify_product(
        "【特惠秒发】独享个人月度会员",
        "通用AI",
        "本商品为 ChatGPT Plus 官方正规独享号，带完整邮箱密码和2FA",
        price=88.0,
    )
    assert res_desc_only.slug == "chatgpt-plus"
    assert res_desc_only.confidence < 80
    assert "brand_from_description" in res_desc_only.review_reasons


def test_ocr_regressions_negated_ultra_multiplier_script_delivery_and_usd_pricing():
    # Negated Ultra with trailing 20x multiplier must not leak 20x into Gemini Ultra 20x.
    res_neg = classify_product("Gemini Pro 月卡（非Ultra20x）", "Gemini", price=45.0)
    assert res_neg.slug == "gemini-pro"

    # Marketing phrase "无需换号" must NOT swallow Claude Max 5x multiplier.
    res_claude_5x = classify_product("claude 无需换号 max 5x 月卡", "Claude", price=580.0)
    assert res_claude_5x.slug == "claude-max-5x"

    # Script content in description must not pollute delivery_type to shared_pool.
    res_script = classify_product(
        "ChatGPT Plus 独享成品号",
        "GPT",
        "<script>const hint = '拼车';</script><p>官方独享成品账号</p>",
        price=120.0,
    )
    assert res_script.slug == "chatgpt-plus"
    assert res_script.delivery_type == "finished_account"
    assert res_script.is_comparable is True

    # USD 99 ChatGPT Pro (~693 CNY) must NOT be hard-blocked as CNY < 100.
    res_usd = classify_product("ChatGPT Pro 200刀 成品号", "GPT", price=99.0, currency="USD")
    assert res_usd.slug == "chatgpt-pro-200"
    assert "pro_low_price" not in res_usd.review_reasons
    assert res_usd.confidence >= 80
