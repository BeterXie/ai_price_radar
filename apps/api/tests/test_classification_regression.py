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
