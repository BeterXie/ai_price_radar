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
