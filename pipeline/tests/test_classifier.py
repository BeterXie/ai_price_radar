import pytest

from common import Product, RawProduct, Shop, classify, ensure_products, parse_decimal, session_for, stock_status, upsert_offer


@pytest.mark.parametrize(
    ("title", "category", "expected"),
    [
        ("Google Gmail 老号", "谷歌账号", "email-gmail"),
        ("Instagram账号 成品号", "Instagram", "social-media-account"),
        ("Threads Instagram账号", "社交账号", "social-media-account"),
        ("Discord成品号", "Discord", "social-media-account"),
        ("美区商店账号", "苹果账号", "apple-id-account"),
        ("X账号 成品号｜邮箱已验证｜附2FA｜首登保障", "Twiiter X 账号", "x-account"),
        ("Twitter 普通账号", "社交账号", "x-account"),
        ("X Account", "", "x-account"),
        ("X Premium 成品号", "X账号", "x-premium"),
        ("小红书自动化工具月卡", "自动化工具", None),
        ("StyleMe Chrome插件 API额度", "浏览器插件", None),
        ("百度网盘 Plus 成品号", "网盘账号", None),
        ("Netflix Plus账号", "", None),
        ("Netflix Plus账号", "GPT Plus", None),
        ("Spotify Plus会员", "", None),
        ("WPS Plus账号", "", None),
        ("多模型 API KEY", "GPT | Gemini | Claude | Grok", None),
        ("Codex/Claude 官方中转API 50美元", "ChatGPT", None),
        ("gm ic邮箱 Free 已开通2fa，百分百0元优惠，开plus专用", "GPT Free", "email-icloud"),
        ("谷歌邮箱成品老号，带2FA", "Gemini", "email-gmail"),
        ("ChatGPT Plus 直充一个月", "", "chatgpt-plus"),
        ("ChatGPT Free 成品号", "", "chatgpt-account"),
        ("GPT Business Team K12 自动拉", "", "chatgpt-k12"),
        ("GPT Team 团队邀请 月付", "", "chatgpt-business"),
        ("GPT PRO 成品号（5x）无质保版", "", "chatgpt-pro-100"),
        ("ChatGPT 5✖️Pro 一个月", "", "chatgpt-pro-100"),
        ("ChatGPT Pro x 20 会员", "", "chatgpt-pro-200"),
        ("GPT Pro20× 一个月", "", "chatgpt-pro-200"),
        ("ChatGPT Pro 200刀会员", "", "chatgpt-pro-200"),
        ("ChatGPT Pro 5天账号", "", "chatgpt-pro"),
        ("ChatGPT Pro 20刀账号", "", "chatgpt-pro"),
        ("ChatGPT Pro 500x账号", "", "chatgpt-pro"),
        ("ChatGPT Pro 5倍成品号", "", "chatgpt-pro-100"),
        ("【官方代充】Codex Pro 20x 200刀 月卡（源头代充）", "", "chatgpt-pro-200"),
        ("GPT Pro【官方充值｜月卡｜5x/20x | 质保30天订阅+封号】 · 200刀PRO", "", "chatgpt-pro-200"),
        ("GPT Pro【官方充值｜月卡｜5x/20x | 质保30天订阅+封号】 · 100刀PRO", "", "chatgpt-pro-100"),
        ("GPT-PRO代充-充自己号《正规充值》 · 100刀PRO", "", "chatgpt-pro-100"),
        ("ChatGPT Pro｜续费充值（月卡）【 5x / 100刀】 · 标准版", "", "chatgpt-pro-100"),
        ("ChatGPT Pro｜续费充值（月卡）【 20x / 200刀】 · 标准版", "", "chatgpt-pro-200"),
        ("PRO200刀有质保20X【正规充值】 可以续费 客服转账免手续费", "OpenAI Pro 20X 充值", "chatgpt-pro-200"),
        ("正规G Pro直充【20X-200刀款】 月卡套餐 全程质保订阅，同步官方退款政策", "OpenAI Pro 20X 充值", "chatgpt-pro-200"),
        ("【官方代充】G Pro 200刀 20x 1-5分钟到账", "OpenAI Pro 20X 充值", "chatgpt-pro-200"),
        ("纯plus+pro—200刀", "codex API", "chatgpt-pro-200"),
        ("gpt-200刀", "", "chatgpt-pro-200"),
        ("gpt pro一个月100刀的自助卡密质保", "", "chatgpt-pro-100"),
        ("gpt pro一个月200刀的自助卡密质保", "", "chatgpt-pro-200"),
        ("GPT Plus 官方充值", "GPT Pro 20X 充值", "chatgpt-plus"),
        ("ChatGPT Go 正规充值", "GPT Team/Go", "chatgpt-go"),
        ("一个月 GPT Go会员 美区订阅", "GPT Team/Go", "chatgpt-go"),
        ("全新微软邮箱，已注册好ChatGPT（不含plus）", "GPT Free", "chatgpt-account"),
        ("Chatgpt普通账号", "GPT Free", "chatgpt-account"),
        ("gpt free（免费账号）iCloud邮箱", "GPT Free", "chatgpt-account"),
        ("GPT PLUS镜像站(天卡)", "GPT", None),
        ("ChatGPT Plus土区稳定订阅保姆级教程", "教程", None),
        ("GPT-Plus授权神器 自动化授权+接码+CPA文件生成", "AI工具", None),
        ("UPI PLUS批量提链CDK", "GPT PLUS 提链", "chatgpt-access-service"),
        ("GPT-Plus印度UPI扫码对接（CDK）", "GPT", "chatgpt-access-service"),
        ("GPT Cyber认证【Persona认证】", "GPT 直充", "chatgpt-access-service"),
        ("1个月 gpt PULS会员 IOS订阅", "GPT官方充值", "chatgpt-plus"),
        ("plsu 成品", "GPT", "chatgpt-plus"),
        ("100刀额度", "ChatGPT", None),
        ("plus成品号", "chat plus 成品号", "chatgpt-plus"),
        ("谷歌邮件 成品 Plus", "全部", "chatgpt-plus"),
        ("Codex 账号独享", "AI账号", "chatgpt-plus"),
        ("OpenAI Codex 手机接码", "Open Ai", "chatgpt-access-service"),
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
        ("Claude-Kiro API KEY 100M Token", "GPT | Gemini | Claude | Grok", "claude-api-access"),
        ("Gemini 成品号", "AI账号", "gemini-account"),
        ("SuperGrok 代充值", "AI会员", "grok-super"),
        ("Grok Super 正规充值", "AI会员", "grok-plan-super"),
        ("X（Twitter） Premium会员直充卡密", "Grok", "x-premium"),
        ("X Premium Basic 一个月官方直充", "AI会员", "x-premium-basic"),
        ("X Premium+ 12个月官方直充", "Grok 充值", "x-premium-plus"),
        ("Twitter Blue 月卡", "社交会员", "x-premium"),
        ("X Premium 12个月，包含同时长 SuperGrok", "Grok 充值", "x-premium"),
        ("SuperGrok 年卡，附赠 X Premium+", "Grok", "grok-super"),
        ("Codex 美区卡自助接收验证码 美国TM实体卡 有效期内无限接码", "接码服务", "chatgpt-access-service"),
        ("Super Grok稳定特殊渠道周卡 成品号", "Grok", "grok-super"),
        ("Super Grok 稳定正规渠道季卡 成品号", "Grok", "grok-super"),
        ("Super Grok 稳定特殊渠道月卡 直充月卡 质保激活", "Grok", "grok-super"),
        ("Super gro 稳定正规渠道 季卡 直充季卡 质保订阅", "Grok", "grok-super"),
        ("Super Grok Heavy 特殊渠道 直充月卡 质保激活", "Grok", "grok-heavy"),
        ("Super Grok Heavy 特殊渠道 季卡 成品号", "Grok", "grok-heavy"),
        ("OpenAI Team 独立车位 / ChatGPT Team 团队版席位 自动拉", "Team", "chatgpt-business"),
        ("X Premium Business 企业认证", "企业服务", None),
        ("多平台 AI 账号自动注册与管理·协议化付款一键开通 Chat机皮替 Plus使用教程", "全部", None),
        ("买了成品号，最好用2FA修改教程，链接在这", "全部", None),
        ("free账号免手机验证使用codex 指南", "全部", None),
        ("GPT Plus成品号｜已接码 支持二验｜可邮箱登录 附登录教程 不以不会使用为由进行退款！", "全部", "chatgpt-plus"),
        ("高级会员直充一个月", "Claude", "claude-subscription"),
    ],
)
def test_classifier_requires_a_target_brand(title: str, category: str, expected: str | None):
    assert classify(title, category).slug == expected


def test_description_is_only_used_for_tags_and_risks():
    result = classify("高级会员月卡", "效率工具", {"description": "支持 ChatGPT，售出不退"})
    assert result.slug is None
    assert "限制退款" in result.risks


@pytest.mark.parametrize("source", ["ldxp", "16688"])
@pytest.mark.parametrize(("title", "description", "expected"), [
    ("Muse AI 10亿token成品号（类似于SuperGroK bot）", "支持GPT模型", "muse-account"),
    ("Muse AI邀请码 10亿token免费拿", "", "muse-invite"),
    ("JEV 成品账号", "支持 ChatGPT 和 Claude", "jev-account"),
    ("JEV 邀请码", "", "jev-invite"),
    ("JEV Plus 会员月卡", "", "jev-subscription"),
    ("jev官方key额度5刀", "", "jev-api-credit"),
    ("Muse AI API Key 额度", "", "muse-api-credit"),
    ("Perplexity Max 自助充值月卡", "200刀/月（有 JPT / Claude 模型）", None),
    ("Business / Team 标准席位续费码", "不是5Xteam，可与个人Plus共存", "chatgpt-business"),
    ("Codex Team 月权益【车位】（正规车位）【可与plus并存，缓解额度不够用问题】（质保订阅 30 天）", "", "chatgpt-business"),
    ("Team 标准席位一日卡，速刷（独享 Plus 同等额度）", "", "chatgpt-business"),
    ("Codex 250额度", "", None),
])
def test_new_brands_and_wrong_assignments_survive_import(source, title, description, expected):
    from common import Base, Offer
    from sqlalchemy import create_engine, select
    from sqlalchemy.orm import Session

    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        products = ensure_products(db)
        record = {
            "token": "test-brands",
            "shop_name": "test",
            "shop_url": "https://example.com/shop",
            "source_platform": source,
            "product_key": "sku-1",
            "product_name": title,
            "category_name": "",
            "listed_price": "20",
            "raw_json": {"description": description},
        }
        upsert_offer(db, record, products)
        db.flush()
        offer = db.scalar(select(Offer))
        assert offer.product_id == (products[expected].id if expected else None)
        assert offer.approved is bool(expected)
        if expected and expected.endswith("-api-credit"):
            assert offer.delivery_type == "api_credit"
        if expected:
            # This raw SKU may have existed before the brand was supported.
            offer.product_id = None
            offer.approved = False
        # Repeating a source sync must preserve the correct category.
        upsert_offer(db, record, products)
        db.flush()
        assert offer.product_id == (products[expected].id if expected else None)
        assert offer.approved is bool(expected)
        if expected:
            offer.product_id = None
            offer.approved = False
            offer.hidden_reason = "manual moderation"
            upsert_offer(db, record, products)
            db.flush()
            assert not offer.approved
    engine.dispose()


def test_16688_aliases_use_all_detail_fields_and_are_scoped_to_the_platform():
    result = classify(
        "官方充值 Plus CDK",
        "AI与效率",
        {
            "description": "商品内容：GP.T Plus 1个月",
            "instruction": "官方订阅充值",
        "remark": "质保30天",
    },
    source_platform="16688",
)
    assert result.slug == "chatgpt-plus"
    assert classify("G Pro X20 官方充值月卡", source_platform="16688").slug == "chatgpt-pro-200"
    assert classify("G Pro 5倍官方充值月卡", source_platform="16688").slug == "chatgpt-pro-100"
    assert classify("G Pro X200 官方充值月卡", source_platform="16688").slug == "chatgpt-pro-200"
    assert classify("GP.T Plus 菲区 CDK").slug is None
    assert classify("Gro Heavy 速刷成品号", source_platform="16688").slug == "grok-heavy"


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
    assert classify(title, category, source_platform="16688").slug == expected


def test_16688_source_category_can_supply_product_identity():
    result = classify(
        "Plus 官方充值",
        raw={"sourceCategory": {"name": "ChatGPT"}},
        source_platform="16688",
    )
    assert result.slug == "chatgpt-plus"


def test_description_can_refine_an_already_identified_openai_product():
    result = classify("ChatGPT 独享账号", "OpenAI", {"description": "Business Team 自动拉入"})
    assert result.slug == "chatgpt-business"


def test_product_catalog_groups_openai_and_retires_legacy_team_product():
    db = session_for("sqlite+pysqlite:///:memory:")
    try:
        legacy = Product(
            slug="chatgpt-team-business",
            platform="ChatGPT",
            display_name="ChatGPT Team / Business",
        )
        db.add(legacy)
        db.flush()
        products = ensure_products(db)
        assert products["chatgpt-k12"].platform == "OpenAI"
        assert products["chatgpt-pro-100"].display_name == "ChatGPT Pro 100"
        assert products["chatgpt-pro-200"].display_name == "ChatGPT Pro 200"
        assert products["codex-access"].platform == "OpenAI"
        assert products["x-premium-basic"].platform == "X"
        assert products["x-premium-plus"].display_name == "X Premium+"
        assert legacy.is_visible is False
        assert products["chatgpt-pro"].is_visible is True
    finally:
        db.close()


def test_mobile_verification_product_sync_preserves_existing_product_and_offer_link():
    from decimal import Decimal
    from sqlalchemy import func, select
    from common import Offer

    db = session_for("sqlite+pysqlite:///:memory:")
    try:
        shop = Shop(token="mobile-test-shop", name="Test shop", source_url="https://example.com/shop")
        product = Product(
            slug="chatgpt-access-service",
            platform="OpenAI",
            display_name="ChatGPT 手机接码",
            subtitle="旧分类",
            description="旧商品说明",
            product_type="service",
        )
        db.add_all([shop, product])
        db.flush()
        product_id = product.id
        raw = RawProduct(
            shop_id=shop.id,
            source_product_key="mobile-test-item",
            original_name="ChatGPT 手机接码",
            source_url="https://example.com/item",
        )
        db.add(raw)
        db.flush()
        offer = Offer(raw_product_id=raw.id, product_id=product_id, shop_id=shop.id, price=Decimal("5.00"))
        db.add(offer)
        db.flush()
        offer_id = offer.id

        products = ensure_products(db)
        db.flush()
        # Repeated sync updates the same primary key and never creates a replacement.
        ensure_products(db)
        db.flush()

        migrated = db.get(Product, product_id)
        linked_offer = db.get(Offer, offer_id)
        assert products["chatgpt-access-service"].id == product_id
        assert migrated.platform == "接码 / 验证"
        assert migrated.display_name == "OpenAI / ChatGPT 接码"
        assert "ChatGPT" in migrated.subtitle and "OpenAI" in migrated.subtitle
        assert migrated.product_type == "service"
        assert linked_offer.product_id == product_id
        assert db.scalar(
            select(func.count(Product.id)).where(Product.slug == "chatgpt-access-service")
        ) == 1
        assert classify("Codex 手机接码", "OpenAI").slug == "chatgpt-access-service"
        # Receiving verification earlier is account metadata, not a phone-service SKU.
        assert classify("ChatGPT Plus 成品号 已接码").slug == "chatgpt-plus"
    finally:
        db.close()


def test_plus_does_not_inherit_k12_tags_from_description():
    result = classify("ChatGPT Plus 成品号", "GPT", {"description": "支持 Team、Business 和 K12"})
    assert result.slug == "chatgpt-plus"
    assert not ({"Team", "Business", "K12"} & set(result.tags))


@pytest.mark.parametrize("price", [None, 15.00])
def test_explicit_title_plus_exclusion_wins_without_a_low_price(price):
    assert classify("ChatGPT Plus账号 不含Plus", "GPT Plus", price=price).slug == "chatgpt-account"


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
    assert stock_status(value, count) == expected


@pytest.mark.parametrize(
    ("title", "category", "slug", "delivery_type", "comparable"),
    [
        ("美区成品号，带接码链接，不是Plus", "GPT-plus半成品号", "chatgpt-account", "finished_account", True),
        ("ChatGPT Plus号池标准套餐", "GPT Plus", "chatgpt-plus", "shared_pool", False),
        ("ChatGPT Plus体验版日抛", "GPT Plus", "chatgpt-plus", "trial_account", False),
        ("ChatGPT Plus官方直充一个月", "GPT Plus", "chatgpt-plus", "subscription_recharge", True),
        ("ChatGPT Plus半成品未接码", "GPT Plus", "chatgpt-plus", "semi_finished_account", True),
        ("Codex中转站 API额度", "GPT-plus", None, "relay_api", False),
    ],
)
def test_delivery_form_controls_comparability(title: str, category: str, slug: str | None, delivery_type: str, comparable: bool):
    result = classify(title, category)
    assert result.slug == slug
    assert result.delivery_type == delivery_type
    assert result.is_comparable is comparable


def test_decision_facts_and_fingerprint_are_stable_across_date_prefixes():
    first = classify("7.26 ChatGPT Plus 成品号", "GPT", {"description": "月卡，质保首登，支持网页和 Codex"})
    second = classify("7/27 ChatGPT Plus 成品号", "GPT", {"description": "月卡 质保首登 支持网页和 Codex"})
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
    assert classify(title).service_period == period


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
    assert classify(f"ChatGPT Plus 账号 质保{duration}").warranty == expected
    assert classify(f"ChatGPT Plus 账号 {duration}质保").warranty == expected


def test_title_period_wins_over_fulfillment_time_in_description():
    result = classify("X Premium 3个月官方直充", "Grok 充值", {"description": "下单后24小时内发货"})
    assert result.service_period == "three_months"
    unspecified = classify("X（Twitter） Premium会员直充卡密", "Grok", {"description": "24小时内发货"})
    assert unspecified.service_period == "unknown"


def test_title_warranty_wins_over_narrower_description_exclusions():
    result = classify("X Premium 3个月全程质保订阅", "Grok", {"description": "封号无质保，其他情况质保到期"})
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
    result = classify(title, category)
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
    raw = {"description": description} if description else {}
    result = classify(title, category, raw)
    assert result.slug == expected_slug, f"Slug mismatch for '{title}': got {result.slug}"
    assert result.is_comparable is expected_comparable, f"Comparable mismatch for '{title}'"
    if expected_slug is not None:
        assert result.delivery_type == expected_delivery, f"Delivery mismatch for '{title}': got {result.delivery_type}"


def test_chatgpt_plus_low_price_safeguard():
    # Free helper / base account with plus in title demoted to account if price < 8
    res1 = classify("Plus底号 可升级", "账号", price=0.30)
    assert res1.slug == "chatgpt-account"

    # Link CDK / payment helper demoted to access service if price < 8
    res2 = classify("Plus 提链 支付链接", "服务", price=1.50)
    assert res2.slug == "chatgpt-access-service"

    # Low price plus with no other signals gets abnormal_low_price risk flag
    res3 = classify("ChatGPT Plus 官方独享月卡", "GPT", price=4.50)
    assert res3.slug == "chatgpt-plus"
    assert "abnormal_low_price" in res3.risks

    # Normal price plus doesn't get abnormal_low_price
    res4 = classify("ChatGPT Plus 官方独享月卡", "GPT", price=15.00)
    assert res4.slug == "chatgpt-plus"
    assert "abnormal_low_price" not in res4.risks

    # Codex 60天-120天无限接马 (even with '质保最少绑定一个账号' and '针对0元试用的plus' in description)
    res5 = classify(
        "Codex 60天-120天无限接马（质保最少绑定一个账号)",
        "接码",
        {"description": "这个长效的号码就是针对0元试用的plus"},
        price=3.50,
    )
    assert res5.slug == "chatgpt-access-service"

    # Relay / quota token with codexplus in title should not be chatgpt-plus
    res6 = classify("10刀试用装-CodexPlus-使用时间不限时", "ChatGPT")
    assert res6.slug != "chatgpt-plus"

    # iCloud email with plus mentioned in description under 8 CNY
    res7 = classify(
        "iCloud邮箱 自动发货 质保首登",
        "邮箱",
        {"description": "自行开通plus后可永久使用"},
        price=1.20,
    )
    assert res7.slug != "chatgpt-plus"


@pytest.mark.parametrize("raw_json", ["[]", "null", "{broken"])
def test_upsert_rejects_non_object_raw_json_before_writing(raw_json):
    with session_for("sqlite://") as db:
        with pytest.raises(ValueError, match="raw_json must be a JSON object"):
            upsert_offer(db, {"token": "invalid-input", "product_key": "product", "raw_json": raw_json}, {})
        assert db.query(Shop).count() == 0


@pytest.mark.parametrize("value", ["NaN", "Infinity", "-Infinity"])
def test_parse_decimal_rejects_non_finite_values(value):
    assert parse_decimal(value) is None


@pytest.mark.parametrize("product_key", ["", "   ", "x" * 301])
def test_upsert_rejects_empty_or_oversized_product_key_before_writing(product_key):
    with session_for("sqlite://") as db:
        with pytest.raises(ValueError, match="product key"):
            upsert_offer(db, {"token": "invalid-input", "product_key": product_key}, {})
        assert db.query(Shop).count() == 0


def test_upsert_preserves_full_product_key_and_object_raw_json():
    with session_for("sqlite://") as db:
        key = "x" * 300
        upsert_offer(db, {
            "token": "valid-input",
            "product_key": key,
            "product_name": "ChatGPT Plus 账号",
            "raw_json": '{"description":"monthly account"}',
        }, {})
        raw = db.query(RawProduct).one()
        assert raw.source_product_key == key
        assert raw.raw_json == {"description": "monthly account"}


def test_cursor_classification_and_retired_zhipu_titles():
    assert classify("Cursor Pro 官方代充 1个月").slug == "cursor-pro"
    assert classify("Cursor Business 商业版 团队席位").slug == "cursor-business"
    assert classify("Cursor 账号 独享首登成品号").slug == "cursor-account"
    for title in ("智谱清言 会员连续包月", "智谱 GLM-4 API 额度 Key Token", "智普清言 会员直充"):
        assert not (classify(title).slug or "").startswith("zhipu-")


@pytest.mark.parametrize(
    ("title", "expected"),
    [
        # Keep these in sync with apps/api/tests/test_classifier.py: the pipeline
        # and the API must route the same title to the same product slug.
        ("Cursor Team 团队版席位 独享组织", "cursor-business"),
        ("Cursor 日卡 体验版", "cursor-subscription"),
        ("Cursor 直充月卡 官方代充", "cursor-subscription"),
        ("Cursor 年卡 个人会员", "cursor-subscription"),
    ],
)
def test_cursor_rules_match_the_api_classifier(title: str, expected: str):
    assert classify(title).slug == expected


@pytest.mark.parametrize(
    ("title", "category", "expected_slug", "expected_delivery"),
    [
        ("Gmail / Google 邮箱", "邮箱", "email-gmail", "finished_account"),
        ("Google / Gemini 接码", "接码", "verification-google", "verification_service"),
        ("Instagram / Threads 接码", "接码", "verification-social", "verification_service"),
        ("VISA 0刀虚拟卡", "0刀卡和一刀卡", "virtual-card", "virtual_card"),
        ("Apple 礼品卡", "礼品卡", "gift-card", "gift_card"),
        ("Discord 高配成品号", "社媒账号", "social-media-account", "finished_account"),
        ("Apple ID 苹果账号", "其他", "apple-id-account", "finished_account"),
        ("VPS 2核4G 年付", "VPS", "vps", "hosting_service"),
    ],
)
def test_auxiliary_catalog_products_match_api_classification(title, category, expected_slug, expected_delivery):
    result = classify(title, category)
    assert result.slug == expected_slug
    assert result.delivery_type == expected_delivery
    assert result.is_comparable is True


def test_upsert_offer_auto_approves_low_confidence_upgrade_across_platforms():
    from common import Offer

    db = session_for("sqlite://")
    try:
        products = ensure_products(db)
        base_record = {
            "token": "dujiao-upgrade-shop",
            "shop_name": "Dujiao Upgrade Shop",
            "shop_url": "https://shop.example.invalid",
            "source_platform": "dujiao_next",
            "product_key": "sku-gemini-pro",
            "product_name": "Gemini Pro 成品号 · DEFAULT",
            "category_name": "热销产品",
            "listed_price": "59.00",
        }
        upsert_offer(db, base_record, products)
        db.commit()

        offer = db.query(Offer).one()
        assert offer.product_id == products["gemini-pro"].id
        assert offer.approved is True

        # Simulate a historical low-confidence row (conf=68, approved=False) upgrading to 88.
        offer.product_id = products["gemini-account"].id
        offer.classification_confidence = 68
        offer.approved = False
        db.commit()

        upsert_offer(db, base_record, products)
        db.commit()
        db.refresh(offer)
        assert offer.product_id == products["gemini-pro"].id
        assert offer.classification_confidence == 88
        assert offer.approved is True

        # A high-confidence row left manually unapproved (conf=88) must NOT be auto-approved.
        offer.approved = False
        db.commit()
        upsert_offer(db, base_record, products)
        db.commit()
        db.refresh(offer)
        assert offer.approved is False

        # A manually withdrawn offer (manual_unapproved tag) that drops to conf=68 and
        # later recovers to conf=88 must stay unapproved across syncs.
        offer.tags = [*(offer.tags or []), "manual_unapproved"]
        offer.product_id = products["gemini-account"].id
        offer.classification_confidence = 68
        db.commit()
        upsert_offer(db, base_record, products)
        db.commit()
        db.refresh(offer)
        assert offer.product_id == products["gemini-pro"].id
        assert offer.classification_confidence == 88
        assert offer.approved is False
        assert "manual_unapproved" in (offer.tags or [])
    finally:
        db.close()


def test_upsert_offer_demotes_approved_offer_when_reclassified_to_none_or_low_confidence():
    from common import Offer

    db = session_for("sqlite://")
    try:
        products = ensure_products(db)
        record = {
            "token": "demote-sync-shop",
            "shop_name": "Demote Sync Shop",
            "shop_url": "https://shop.example.invalid",
            "source_platform": "ldxp",
            "product_key": "sku-demote",
            "product_name": "ChatGPT Plus 成品号 月卡",
            "category_name": "GPT",
            "listed_price": "88.00",
        }
        upsert_offer(db, record, products)
        db.commit()

        offer = db.query(Offer).one()
        assert offer.product_id == products["chatgpt-plus"].id
        assert offer.approved is True

        # Merchant edits listing to a non-target product -> must demote approved=False.
        updated = {**record, "product_name": "Steam 账号直充 100元", "category_name": "其他"}
        upsert_offer(db, updated, products)
        db.commit()
        db.refresh(offer)
        assert offer.product_id is None
        assert offer.approved is False

        # Merchant edits listing back to valid ChatGPT Plus -> cleanly recovers approved=True.
        upsert_offer(db, record, products)
        db.commit()
        db.refresh(offer)
        assert offer.product_id == products["chatgpt-plus"].id
        assert offer.approved is True
    finally:
        db.close()
