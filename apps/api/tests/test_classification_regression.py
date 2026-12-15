"""Production-sampled classification regression suite.

Exercises the exact ``classify_product`` entry point invoked by
``pipeline/common.py`` during catalog publication across real merchant titles
covering obfuscated brand spellings, multi-brand bundles, negations, former
plan names, credit codes, verification services and every active catalog slug.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from app.services.classifier import classify_product

CASES_PATH = Path(__file__).parent / "data" / "classification_regression_cases.json"
CASES = json.loads(CASES_PATH.read_text(encoding="utf-8"))


def test_regression_dataset_has_broad_coverage() -> None:
    assert len(CASES) >= 150
    slugs = {case["expected_slug"] for case in CASES if case["expected_slug"]}
    for required in (
        "chatgpt-plus",
        "chatgpt-pro-100",
        "chatgpt-pro-200",
        "chatgpt-pro-500",
        "chatgpt-business",
        "chatgpt-go",
        "chatgpt-account",
        "openai-api-credit",
        "claude-pro",
        "claude-pro-20x",
        "claude-team",
        "gemini-pro",
        "gemini-ultra-5x",
        "gemini-ultra-20x",
        "gemini-account",
        "grok-plus",
        "grok-premium",
        "grok-super",
        "grok-plan-super",
        "grok-ultra",
        "grok-heavy",
        "grok-account",
        "muse-account",
        "verification-kyc",
    ):
        assert required in slugs, f"missing regression coverage for {required}"


@pytest.mark.parametrize(
    "case",
    CASES,
    ids=[f"{index:03d}:{case['group']}:{case['expected_slug']}" for index, case in enumerate(CASES)],
)
def test_classification_regression_case(case: dict) -> None:
    result = classify_product(
        case["title"],
        case.get("category", ""),
        case.get("description", ""),
        source_platform=case.get("source_platform", ""),
    )
    assert result.slug == case["expected_slug"], (
        f"[{case['group']}] title={case['title']!r} cat={case.get('category', '')!r} "
        f"src={case.get('source_platform', '')!r} -> got {result.slug!r}, expected {case['expected_slug']!r}"
    )


@pytest.mark.parametrize(
    ("title", "category", "expected"),
    [
        ("Claude Max 20x 月卡 200美元，20倍高额度", "Claude", "claude-pro-20x"),
        ("Claude Max额度｜150美金", "Claude", "claude-api-access"),
        ("Gemini Ultra 20x 250美元 官方订阅高额度", "Gemini", "gemini-ultra-20x"),
        ("Gemini 100美元额度 兑换", "Gemini", "gemini-api-access"),
    ],
)
def test_plan_list_price_with_quota_word_not_mistaken_for_api_credit(title: str, category: str, expected: str) -> None:
    assert classify_product(title, category).slug == expected


@pytest.mark.parametrize(
    ("title", "category", "price", "expected_slug", "expected_delivery"),
    [
        # Accounts & recharges inside broad SMS categories must not become SMS services.
        ("【自营】3000+至今0封号 Plus 官方直冲", "G / Codex接码", 127.60, "chatgpt-plus", "subscription_recharge"),
        ("【自营】充值至今0封号 Pro 100刀 质保30天（可开票）", "G / Codex接码", 737.0, "chatgpt-pro-100", "subscription_recharge"),
        ("【自营】手工充值至今0封号 Pro 200刀（可开票）", "G / Codex接码", 1210.0, "chatgpt-pro-200", "subscription_recharge"),
        ("【长期续费同一空间车位】【30天保订阅+保封号】|team普通1x席位|独享车位", "G / Codex接码", 98.46, "chatgpt-business", "team_seat"),
        ("【Ch-at Free号】已绑手机带RT 邮箱可接马 美国家宽|带2FA｜Codex/网页双用", "Free 已绑手机", 0.64, "chatgpt-account", "finished_account"),
        ("【已接马 日抛 plus】反代专用 发RT 适合中专站 不会用不要买！！！不售后 ！！", "G", 5.79, "chatgpt-plus", "session_token"),
        # Attached/prerequisite eligibility accounts and upgrade-credit wording must not demote paid plans.
        ("plus 菲区半价卡密|官方实付|保订阅不包封号|赠半价资格号 可定制地区接受大量预定", "AI与效率", 75.79, "chatgpt-plus", "card_code"),
        ("【一个月5席位team代充】|请自带资格号|100%代充成功|质保订阅+封号|一卡一绑", "team", 70.0, "chatgpt-business", "team_seat"),
        ("【0刀5席位team代绑】目前无封号|请自带资格号|人工100%绑卡成功|一卡一绑", "plus成品号", 78.0, "chatgpt-business", "team_seat"),
        ("最新500 Pro 50X 月卡|官方直充 自动卡密|保订阅不包封号|可升级抵扣", "CodeX", 3060.0, "chatgpt-pro-500", "subscription_recharge"),
        ("Go 稳定正规渠道直充 1（质保订阅，封号不质保，支持提前续费）", "OpenAI Go", 47.17, "chatgpt-go", "subscription_recharge"),
        # Real eligibility accounts still stay chatgpt-account.
        ("半价资格号｜非成品Plus｜半价1个月｜账号+密码+2FA｜未接马｜icloud邮箱", "Codex", 2.68, "chatgpt-account", "semi_finished_account"),
        # Claude dollar-denominated Max plans & Chinese brand alias.
        ("Claude Pro 100刀【已通过的成品号】(质保订阅，不质保封号)", "Claude", 1280.0, "claude-max-5x", "finished_account"),
        ("Claude Pro 200刀【已通过的成品号】(质保订阅，不质保封号)", "Claude", 2280.0, "claude-pro-20x", "finished_account"),
        ("克劳德Team席位一个席位800到1000刀周限额 包车 2 席位独享", "Claude Team", 1370.0, "claude-team", "team_seat"),
        # SMS verification disambiguation: region SMS, multi-app SMS, non-SMS redirects & appeal accounts.
        ("codex接美国马丨单次", "Plus成品号", 1.87, "chatgpt-access-service", "verification_service"),
        ("所有app使用国外一次性手机号接马", "接马（cursor|TG|paypal|谷歌邮箱|WhatsApp|facebook）", 1.0, "verification-general", "verification_service"),
        ("（一周）1800积分【打烊，请转对接马369继续】", "AI 编程工具", 23.84, None, "unknown"),
        ("20到24人机号需要接马申诉", "谷歌邮箱", 0.77, None, "unknown"),
        # Non-products, registration bots, auth tools and dead/banned accounts excluded; negated 无死号 preserved.
        ("GPLUS注册机", "GPT", 1.0, None, "unknown"),
        ("免费送GPLUS注册机-lufeiai.sop 各种低价商品", "GPT", 0.01, None, "unknown"),
        ("🤖 G-Plus授权神器-未授权及未接马的G-Plus账号-自动化授权+接马+CPA-Json文件生成", "AI工具", 185.0, None, "semi_finished_account"),
        ("邮局收件系统+Codex自动注册+GoPay协议控制台+153直绑服务", "G / Codex接码", 11.0, None, "verification_service"),
        ("没办法登陆，死号gemini pro 号，需要申诉，需要扫码，是封号的，无法直接登陆 RT是失效的，无售后", "gemini", 1.0, None, "unknown"),
        ("（源头）GFree-iCloud格式：邮箱---账密---2FA丨4号凌晨检测上架无死号丨网页生图丨一号一住宅IP", "Free", 0.02, "chatgpt-account", "finished_account"),
        # Muse finished accounts delivered via CDK stay muse-account; invite/boost items stay muse-invite.
        ("Muse310亿成品号-CDK兑换", "", 10.0, "muse-account", "finished_account"),
        ("质保2天|Muse10亿成品号-稳定邮箱交付-【CDK兑换】", "", 10.0, "muse-account", "finished_account"),
        ("Muse邀请助力 10亿/次 拉满送一个10亿成品号", "", 0.39, "muse-invite", "finished_account"),
        # Gemini Pro/Ultra/5x/20x commerce, compact spellings, typos, and student-auth exclusions.
        ("Gemini Pro 成品号 · DEFAULT", "热销产品", 59.0, "gemini-pro", "finished_account"),
        ("Gemini 3个月Pro｜自备谷歌账号｜CDK充值", "Gemini", 35.0, "gemini-pro", "subscription_recharge"),
        ("GeminiPro成品号", "Gemini", 35.0, "gemini-pro", "finished_account"),
        ("Gemini 5x 100刀 【IOS渠道】【质保订阅30天】【独享正价】充你的号 不是成品号", "AI与效率", 550.0, "gemini-ultra-5x", "subscription_recharge"),
        ("Gemini AI 5X 会员充值", "Gemini", 400.0, "gemini-ultra-5x", "subscription_recharge"),
        ("Gemini Ultra Antigravity X20", "Gemini", 1000.0, "gemini-ultra-20x", "unknown"),
        ("geminiultra20x", "Gemini", 1000.0, "gemini-ultra-20x", "unknown"),
        ("Gemini ulrta20x家庭组席位（可用最新Gemini 4）质保一个月", "Gemini", 273.9, "gemini-ultra-20x", "unknown"),
        ("Gemini 20x家庭组 1个月（1人独享20X额度）", "AI与效率", 1034.0, "gemini-ultra-20x", "finished_account"),
        ("日区 pro Gemini pro 学生认证 仅认证 后续需自行解决", "谷歌", 6.25, "gemini-account", "unknown"),
        # ChatGPT Pro 50x / Pro 500, OAI brand/API/Free, X平台, and SMS prerequisite status.
        ("【美区IOS】JPT Codex Pro 50X官方充值 质保30天【Pro50x】", "Codex", 3000.0, "chatgpt-pro-500", "subscription_recharge"),
        ("【质保30天】G pro50x 订阅 官方充值 免排队", "Open / AI", 7140.0, "chatgpt-pro-500", "subscription_recharge"),
        ("Codex Pro50x codex丨直充到个人账号一个月IOS正规官方 【五百刀 质保三十天不掉订阅 】可开发票OpenAI", "gtp", 4000.0, "chatgpt-pro-500", "subscription_recharge"),
        ("【可开票】OAI官方api / platform账号额度 / 正价卡付 / 直冲自己账号", "Ch4t9pt", 82.5, "openai-api-credit", "subscription_recharge"),
        ("OAI Free 普号｜iCloud邮箱｜账密+2FA+AT+RT【自营现货】", "OAI订阅", 0.06, "chatgpt-account", "finished_account"),
        ("X平台 2007-2019年份老号（带2FA+Hotmail邮箱）", "AI资格白号 & X老号", 10.9, "x-account", "finished_account"),
        ("G Plus丨可网页丨codex需要手机接🐎丨6.3Astra", "", 10.0, "chatgpt-plus", "unknown"),
        ("ChatGPT Plus 需要手机接码", "", 100.0, "chatgpt-plus", "unknown"),
        ("OpenAI Codex 手机接码", "Open Ai", 2.0, "chatgpt-access-service", "verification_service"),
        # Counterexamples & boundary cases caught during code review:
        ("XiaoAI 音箱会员", "", 19.0, None, "unknown"),
        ("Codex 50天账号", "", 15.0, "chatgpt-account", "finished_account"),
        ("ChatGPT Pro 一千五百美元", "", 10000.0, "chatgpt-pro", "unknown"),
        ("ChatGPT 中转不限时 · Pro 20X", "", 50.0, None, "relay_api"),
        ("ChatGPT Pro 5倍、Pro 20倍 · 新账号", "", 10.0, "chatgpt-account", "finished_account"),
        ("Muse CDK（需自备账号，不含账号）", "", 5.0, "muse-invite", "card_code"),
        ("Gemini 12个月 Pro 充值", "Gemini", 120.0, "gemini-pro", "subscription_recharge"),
        ("Gemini 18个月 Pro 成品号", "Gemini", 150.0, "gemini-pro", "finished_account"),
        ("Google AI Pro 学生认证 仅认证", "Google AI Pro", 10.0, "gemini-account", "unknown"),
        ("Gemini Pro 3个月 学生认证 仅认证 需自行绑卡", "Gemini", 10.0, "gemini-account", "unknown"),
        ("Gemini Pro 会员充值 1.5倍", "Gemini", 80.0, "gemini-pro", "subscription_recharge"),
        ("Gemini Pro 月卡（非20x）", "Gemini", 80.0, "gemini-pro", "unknown"),
        ("Gemini Ultra 5x/20x 会员充值 · 5x", "Gemini", 600.0, "gemini-ultra-5x", "subscription_recharge"),
        ("Gemini Pro/5x/20x 会员充值 · Pro", "Gemini", 120.0, "gemini-pro", "subscription_recharge"),
    ],
)
def test_live_catalog_audit_classification_fixes(
    title: str,
    category: str,
    price: float,
    expected_slug: str | None,
    expected_delivery: str,
) -> None:
    result = classify_product(title, category, price=price)
    assert result.slug == expected_slug
    assert result.delivery_type == expected_delivery


def test_review_counterexamples_across_platforms_and_descriptions() -> None:
    # 16688 alias fallback must respect word boundaries for "oai".
    assert classify_product("XiaoAI API", "", "", source_platform="16688").slug is None
    # Blank-account SKU variant must not be promoted by a shared description mentioning Pro 20X.
    res = classify_product("ChatGPT Plus、Pro 20X · 新账号", "ChatGPT", "支持 Pro 20X", source_platform="dujiao_next")
    assert res.slug == "chatgpt-account"
