from datetime import datetime, timezone
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.database import Base, get_db
from app.main import app
from app.models import CatalogSnapshot, Offer, Product, RawProduct, Shop


@pytest.fixture
def search_db():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine)
    with factory() as db:
        now = datetime.now(timezone.utc)
        snapshot = CatalogSnapshot(source="test", published_at=now)
        shop = Shop(token="search-shop", name="微风 Store", source_url="https://shop.example.com", platform="16688")
        db.add_all([snapshot, shop])
        db.flush()
        for index, (slug, name, title, stock, period) in enumerate([
            ("claude-max-5x", "Claude Max 5x", "独享成品 月卡", "in_stock", "one_month"),
            ("claude-max-5x", "Claude Max 5x", "独享成品 周卡", "in_stock", "one_week"),
            ("claude-pro", "Claude Pro", "Student_% 月卡", "out_of_stock", "one_month"),
            ("chatgpt-plus", "ChatGPT Plus", "独享成品 月卡", "in_stock", "one_month"),
            ("gemini-pro", "Gemini Pro", "年度订阅", "in_stock", "one_year"),
            ("x-premium", "X Premium", "高级会员", "in_stock", "one_year"),
        ]):
            product = next((row for row in db.new if isinstance(row, Product) and row.slug == slug), None)
            product = product or db.scalar(select(Product).where(Product.slug == slug))
            if product is None:
                brand = {"chatgpt": "OpenAI", "claude": "Claude", "gemini": "Gemini", "x": "X"}[slug.split("-")[0]]
                product = Product(slug=slug, platform=brand, display_name=name)
                db.add(product)
                db.flush()
            raw = RawProduct(shop_id=shop.id, source_product_key=str(index), original_name=title)
            db.add(raw)
            db.flush()
            db.add(Offer(raw_product_id=raw.id, shop_id=shop.id, product_id=product.id, snapshot_id=snapshot.id,
                         price=Decimal("100"), currency="CNY", stock_status=stock, active=True, approved=True,
                         observed_at=now, is_comparable=True, delivery_type="finished_account", service_period=period,
                         item_fingerprint=f"search-{index}"))
        db.commit()

    try:
        yield factory
    finally:
        engine.dispose()


@pytest.fixture
def search_client(search_db):
    def override_db():
        with search_db() as db:
            yield db

    app.dependency_overrides[get_db] = override_db
    try:
        yield TestClient(app)
    finally:
        app.dependency_overrides.clear()


@pytest.fixture
def mailbox_client(search_client, search_db):
    with search_db() as db:
        snapshot = db.scalar(select(CatalogSnapshot))
        shop = Shop(token="mail-search", name="邮箱成品号小店", source_url="https://mail-shop.example", platform="16688")
        db.add(shop)
        db.flush()
        for slug, brand, name, title, delivery in [
            ("email-gmail", "邮箱", "Gmail / Google 邮箱", "独享长效 Google 邮箱，支持 ChatGPT 注册", "finished_account"),
            ("email-outlook", "邮箱", "Outlook / Hotmail 邮箱", "微软邮箱成品号", "finished_account"),
            ("chatgpt-account", "OpenAI", "ChatGPT Free", "现货独享，自带 Gmail 邮箱", "finished_account"),
            ("claude-account", "Claude", "Claude 账号", "半成品号 · Gmail 邮箱交付", "semi_finished_account"),
            ("verification-google", "接码 / 验证", "Google 验证", "Gmail 接码服务", "verification_service"),
        ]:
            product = Product(slug=slug, platform=brand, display_name=name)
            db.add(product)
            db.flush()
            raw = RawProduct(shop_id=shop.id, source_product_key=slug, original_name=title)
            db.add(raw)
            db.flush()
            db.add(Offer(raw_product_id=raw.id, shop_id=shop.id, product_id=product.id, snapshot_id=snapshot.id,
                         price=Decimal("12"), currency="CNY", stock_status="in_stock", active=True, approved=True,
                         observed_at=snapshot.published_at, is_comparable=True, delivery_type=delivery,
                         item_fingerprint=slug))
        db.commit()
    return search_client


@pytest.mark.parametrize(("q", "expected"), [
    ("邮箱", {"email-gmail", "email-outlook"}),
    ("Ｇｍａｉｌ", {"email-gmail"}),
    ("谷歌 邮箱", {"email-gmail"}),
    ("独享 Gmail", {"email-gmail"}),
    ("长效邮箱", {"email-gmail"}),
    ("邮箱账号", {"email-gmail", "email-outlook"}),
    ("邮箱 成品号", {"email-gmail", "email-outlook"}),
    ("Outlook邮箱成品号", {"email-outlook"}),
    ("Gmail 接码", {"verification-google"}),
    ("ChatGPT成品号 Gmail", {"chatgpt-account"}),
])
def test_mailbox_search_uses_product_identity_before_title_or_shop(mailbox_client, q, expected):
    for path, key in [("products", "slug"), ("catalog/groups", "product_slug")]:
        res = mailbox_client.get("/api/v1/" + path, params={"q": q, "comparable": True})
        assert res.status_code == 200, res.text
        assert {row[key] for row in res.json()["items"]} == expected


def test_finished_accounts_use_delivery_and_respect_explicit_mailbox_scope(mailbox_client):
    q = {"q": "成品号", "source_platform": "16688"}
    groups = mailbox_client.get("/api/v1/catalog/groups", params=q).json()["items"]
    assert all(row["representative"]["delivery_type"] == "finished_account" for row in groups)
    assert "chatgpt-account" in {row["product_slug"] for row in groups}
    assert not {row["product_slug"] for row in groups} & {"email-gmail", "email-outlook", "claude-account", "verification-google"}
    scoped = mailbox_client.get("/api/v1/catalog/groups", params={**q, "brand": "邮箱"}).json()
    assert {r["product_slug"] for r in scoped["items"]} == {"email-gmail", "email-outlook"}
    for slug, query in [("email-gmail", "成品号"), ("chatgpt-account", "Gmail")]:
        for path in ["", "/groups", "/offers", "/groups/" + slug]:
            res = mailbox_client.get(f"/api/v1/products/{slug}{path}", params={"q": query})
            assert res.status_code == 200, res.text
            data = res.json()
            if not path:
                assert data["offer_count"] == 1
            else:
                assert len(data["items"]) == 1


def test_words_match_across_fields_in_any_order_and_intersect_filters(search_client):
    response = search_client.get("/api/v1/products", params={"q": "月卡 Claude 微风", "in_stock": "true", "period": "one_month", "source_platform": "16688"})
    assert response.status_code == 200, response.text
    assert [row["slug"] for row in response.json()["items"]] == ["claude-max-5x"]
    assert response.json()["items"][0]["offer_count"] == 1
    assert search_client.get("/api/v1/products", params={"q": "微风 5x Claude"}).json()["total"] == 1


@pytest.mark.parametrize("query", ["%", "_", "Student_%"])
def test_search_treats_sql_wildcards_literally(search_client, query):
    response = search_client.get("/api/v1/products", params={"q": query})
    assert [row["slug"] for row in response.json()["items"]] == ["claude-pro"]


def test_product_detail_and_group_pagination_keep_the_same_search_scope(search_client):
    params = {"q": "月卡 5x", "in_stock": "true"}
    detail = search_client.get("/api/v1/products/claude-max-5x", params=params)
    assert detail.status_code == 200, detail.text
    assert detail.json()["offer_count"] == 1
    groups = search_client.get("/api/v1/products/claude-max-5x/groups", params={**params, "limit": 1})
    assert groups.json()["total"] == 1 and groups.json()["offer_total"] == 1
    assert len(groups.json()["items"]) == 1
    assert search_client.get("/api/v1/products/claude-max-5x/offers", params=params).json()["items"][0]["original_name"] == "独享成品 月卡"


def test_brand_alias_is_searchable_even_when_original_title_omits_it(search_client):
    response = search_client.get("/api/v1/products", params={"q": "openai 月卡"})
    assert [row["slug"] for row in response.json()["items"]] == ["chatgpt-plus"]


def test_flat_offer_page_intersects_keyword_and_period_filters(search_client):
    response = search_client.get("/api/v1/products/claude-max-5x/offers", params={"q": "微风 Claude", "period": "one_week", "in_stock": True})
    assert response.status_code == 200
    assert [row["original_name"] for row in response.json()["items"]] == ["独享成品 周卡"]
    assert search_client.get("/api/v1/products/claude-pro/offers", params={"q": "月卡", "in_stock": True}).json()["items"] == []


@pytest.mark.parametrize(("query", "slug"), [
    ("chatgptplus", "chatgpt-plus"),
    ("Claude Max5x", "claude-max-5x"),
    ("Ｃｌａｕｄｅ\u3000Ｍａｘ５ｘ", "claude-max-5x"),
    ("Claude\u200b Max5x", "claude-max-5x"),
    ("谷歌AI", "gemini-pro"),
    ("谷歌 AI", "gemini-pro"),
    ("Google AI", "gemini-pro"),
    ("Google One AI", "gemini-pro"),
    ("google", "gemini-pro"),
    ("推特", "x-premium"),
    ("twitter", "x-premium"),
])
def test_common_aliases_and_compact_plan_names_match_catalog_and_product_search(search_client, query, slug):
    cards = search_client.get("/api/v1/products", params={"q": query})
    assert cards.status_code == 200, cards.text
    assert [row["slug"] for row in cards.json()["items"]] == [slug]
    groups = search_client.get("/api/v1/catalog/groups", params={"q": query})
    assert groups.status_code == 200, groups.text
    assert groups.json()["total"] > 0
    detail = search_client.get(f"/api/v1/products/{slug}", params={"q": query})
    assert detail.status_code == 200, detail.text
    assert detail.json()["offer_count"] == cards.json()["items"][0]["offer_count"]


def test_compact_search_keeps_plan_and_scope_boundaries(search_client):
    assert search_client.get("/api/v1/products", params={"q": "Claude Max20x"}).json()["total"] == 0
    response = search_client.get("/api/v1/catalog/groups", params={"q": "Max5x 微风", "brand": "Claude", "period": "one_week", "in_stock": True})
    assert response.status_code == 200, response.text
    assert response.json()["total"] == 1
    assert search_client.get("/api/v1/catalog/groups", params={"q": "Max5x", "brand": "OpenAI"}).json()["total"] == 0


@pytest.fixture
def description_client(search_client, search_db):
    from datetime import timedelta

    with search_db() as db:
        snapshot = db.scalar(select(CatalogSnapshot))
        now = snapshot.published_at
        shop = Shop(
            token="desc-shop",
            name="原始卡网名",
            custom_name="星尘精品AI",
            description="专注实体真机与官方直充服务",
            source_url="https://desc-shop.example",
            platform="ldxp",
        )
        db.add(shop)
        db.flush()
        gemini = db.scalar(select(Product).where(Product.slug == "gemini-pro"))
        claude = db.scalar(select(Product).where(Product.slug == "claude-pro"))

        specs = [
            # Description-only match for 真机 + cdk (cheapest price to prove relevance beats pure price!)
            (
                gemini,
                "Gemini Pro 3个月直充",
                {
                    "description": '<style>.x{color:rgb(255,0,0)}</style><p><strong>本渠道提供真机注册与官方兑换码发货</strong>，绝非共享号，全程自动交付。</p><img src="https://img.kmdian.com/demo.webp"/>',
                },
                Decimal("19.90"),
                now - timedelta(hours=3),
                5,
                "desc-only-zhenji-cdk",
            ),
            # Partial title (真机) + description (兑换码) match — higher price, should rank ahead of desc-only!
            (
                claude,
                "美国真机 Mac mini 云托管空席位",
                {
                    "description": "<p>拍前必看：本商品为30天云托管空席位兑换码，支持Claude Pro。</p>",
                },
                Decimal("35.00"),
                now - timedelta(hours=1),
                42,
                "partial-title-zhenji-cdk",
            ),
            # Full direct match (both 真机 and CDK in title) — highest price, should rank #1 on relevance!
            (
                claude,
                "真机CDK 独享月卡现货",
                {
                    "description": "<p>官方通道，拍下秒发。</p>",
                },
                Decimal("120.00"),
                now - timedelta(hours=6),
                12,
                "direct-title-zhenji-cdk",
            ),
            # Content-only (dujiao_next style) description
            (
                gemini,
                "反重力会员代充",
                {
                    "description": "",
                    "content": "<div>支持 Antigravity 最新模型，提供 2FA 双重验证指导</div>",
                },
                Decimal("49.00"),
                now - timedelta(minutes=10),
                99,
                "content-only-antigravity",
            ),
            # Title with 拼车 for exclude test
            (
                claude,
                "Claude Pro 拼车共享席位",
                {
                    "description": "<p>真机环境，发CDK激活码。</p>",
                },
                Decimal("15.00"),
                now - timedelta(hours=2),
                200,
                "shared-exclude-case",
            ),
        ]
        for idx, (prod, title, raw_json, price, obs, clicks, fp) in enumerate(specs):
            raw = RawProduct(
                shop_id=shop.id,
                source_product_key=f"desc-{idx}",
                original_name=title,
                raw_json=raw_json,
            )
            db.add(raw)
            db.flush()
            db.add(Offer(
                raw_product_id=raw.id,
                shop_id=shop.id,
                product_id=prod.id,
                snapshot_id=snapshot.id,
                price=price,
                currency="CNY",
                stock_status="in_stock",
                active=True,
                approved=True,
                observed_at=obs,
                is_comparable=True,
                delivery_type="card_code" if "cdk" in fp else "subscription_recharge",
                service_period="one_month",
                click_count=clicks,
                item_fingerprint=fp,
            ))
        db.commit()
    return search_client


def test_description_search_splits_mixed_cjk_ascii_and_ranks_by_relevance(description_client):
    # Mixed CJK+ASCII query without spaces ("真机cdk") matches across title + description + CDK synonyms
    res = description_client.get("/api/v1/catalog/groups", params={"q": "真机cdk", "comparable": True})
    assert res.status_code == 200, res.text
    items = res.json()["items"]
    fps = [row["fingerprint"] for row in items]
    # Relevance order: full title match -> partial title+desc -> desc-only (ordered by price within tier)
    assert fps == [
        "direct-title-zhenji-cdk",
        "partial-title-zhenji-cdk",
        "shared-exclude-case",
        "desc-only-zhenji-cdk",
    ]

    # Direct title match has NO redundant snippet; description-matched rows include clean plain-text snippets
    by_fp = {row["fingerprint"]: row["representative"] for row in items}
    assert by_fp["direct-title-zhenji-cdk"]["match_snippet"] == ""
    assert "兑换码" in by_fp["partial-title-zhenji-cdk"]["match_snippet"]
    assert "<p>" not in by_fp["partial-title-zhenji-cdk"]["match_snippet"]
    assert "真机" in by_fp["desc-only-zhenji-cdk"]["match_snippet"]
    assert "style" not in by_fp["desc-only-zhenji-cdk"]["match_snippet"]
    assert any(term in by_fp["desc-only-zhenji-cdk"]["match_terms"] for term in ("真机", "兑换码"))

    # Separator punctuation works cleanly too
    sep_res = description_client.get("/api/v1/catalog/groups", params={"q": "真机/卡密", "comparable": True})
    assert {row["fingerprint"] for row in sep_res.json()["items"]} == set(fps)


def test_description_search_ignores_html_css_and_image_urls(description_client):
    for noise in ("rgb", "strong", "kmdian", "webp", "style"):
        res = description_client.get("/api/v1/catalog/groups", params={"q": noise})
        assert res.status_code == 200
        assert res.json()["total"] == 0, f"HTML/CSS noise token {noise!r} must not match"


def test_content_only_description_is_searchable_and_readable(description_client):
    res = description_client.get("/api/v1/catalog/groups", params={"q": "antigravity 2fa"})
    assert res.status_code == 200
    items = res.json()["items"]
    assert [row["fingerprint"] for row in items] == ["content-only-antigravity"]
    offer_id = items[0]["representative"]["id"]
    assert items[0]["representative"]["description_available"] is True
    assert "2FA" in items[0]["representative"]["match_snippet"] or "2fa" in items[0]["representative"]["match_snippet"].lower()

    desc_res = description_client.get(f"/api/v1/offers/{offer_id}/description")
    assert desc_res.status_code == 200
    assert "Antigravity" in desc_res.json()["original_description"]


def test_shop_custom_name_searchable_and_shop_cards_escape_wildcards(description_client):
    res = description_client.get("/api/v1/catalog/groups", params={"q": "星尘精品AI"})
    assert res.status_code == 200
    assert res.json()["total"] == 5

    shops_custom = description_client.get("/api/v1/shops/cards", params={"q": "星尘精品"})
    assert shops_custom.status_code == 200
    assert [s["token"] for s in shops_custom.json()["items"]] == ["desc-shop"]
    assert shops_custom.json()["items"][0]["name"] == "星尘精品AI"

    shops_desc = description_client.get("/api/v1/shops/cards", params={"q": "实体真机"})
    assert [s["token"] for s in shops_desc.json()["items"]] == ["desc-shop"]

    # Literal SQL wildcard must not match unrelated shops
    shops_wild = description_client.get("/api/v1/shops/cards", params={"q": "%"})
    assert shops_wild.status_code == 200
    assert shops_wild.json()["total"] == 0


def test_catalog_and_product_sort_modes_and_exclude_commas(description_client, monkeypatch):
    from app.core.config import get_settings

    # Fixture rows are 10 minutes to 6 hours old; this test is about explicit
    # sort modes among confirmed stock, so keep all of them confirmed here.
    # (Stale-stock ordering is covered in test_stock_confirmation.py.)
    monkeypatch.setattr(get_settings(), "stock_confirm_hours", 24.0)
    # Price ascending vs descending on catalog groups
    asc = description_client.get("/api/v1/catalog/groups", params={"q": "真机cdk", "sort": "price_asc"}).json()["items"]
    desc = description_client.get("/api/v1/catalog/groups", params={"q": "真机cdk", "sort": "price_desc"}).json()["items"]
    assert [row["fingerprint"] for row in asc] == [
        "shared-exclude-case",
        "desc-only-zhenji-cdk",
        "partial-title-zhenji-cdk",
        "direct-title-zhenji-cdk",
    ]
    assert [row["fingerprint"] for row in desc] == [
        "direct-title-zhenji-cdk",
        "partial-title-zhenji-cdk",
        "desc-only-zhenji-cdk",
        "shared-exclude-case",
    ]

    # Heat & updated sort on catalog groups
    heat = description_client.get("/api/v1/catalog/groups", params={"q": "真机cdk", "sort": "heat"}).json()["items"]
    assert heat[0]["fingerprint"] == "shared-exclude-case"
    assert heat[1]["fingerprint"] == "partial-title-zhenji-cdk"

    updated = description_client.get("/api/v1/catalog/groups", params={"q": "真机cdk", "sort": "updated"}).json()["items"]
    assert updated[0]["fingerprint"] == "partial-title-zhenji-cdk"

    # Single product groups support sorting too
    prod_desc = description_client.get("/api/v1/products/claude-pro/groups", params={"q": "真机cdk", "sort": "price_desc"}).json()["items"]
    assert [row["fingerprint"] for row in prod_desc] == [
        "direct-title-zhenji-cdk",
        "partial-title-zhenji-cdk",
        "shared-exclude-case",
    ]

    # Exclude supports Chinese comma and excludes title without falsely dropping "绝非共享号" in description
    excluded = description_client.get("/api/v1/catalog/groups", params={"q": "真机cdk", "exclude": "拼车，共享"}).json()["items"]
    fps = {row["fingerprint"] for row in excluded}
    assert "shared-exclude-case" not in fps
    assert "desc-only-zhenji-cdk" in fps  # description says "绝非共享号", must NOT be falsely excluded


def test_title_only_search_does_not_index_the_whole_description(monkeypatch):
    from app.services import offer_text
    def unexpected_map(_):
        raise AssertionError("all search groups already match the title")
    monkeypatch.setattr(offer_text, "_fold_with_source_map", unexpected_map)
    assert offer_text.extract_match_snippet(
        "long description " * 300, iter([("chatgpt", "gpt"), ("plus",)]), title="ＧＰＴ Plus",
    ) == ("", [])


def test_extract_match_snippet_keeps_exact_source_offsets_with_unicode_expansion():
    from app.services.offer_text import extract_match_snippet

    # Heavy casefold length expansion ("ß" -> "ss") concentrated AFTER the match
    after_text = ("a" * 500) + " 真机CDK兑换 " + ("ß" * 1000)
    snippet_after, terms_after = extract_match_snippet(after_text, [("cdk",)], title="普通标题")
    assert "CDK" in snippet_after
    assert terms_after == ["cdk"]

    # Heavy casefold length expansion concentrated BEFORE the match
    before_text = ("ß" * 400) + " 真机CDK兑换 " + ("b" * 400)
    snippet_before, terms_before = extract_match_snippet(before_text, [("cdk",)], title="普通标题")
    assert "CDK" in snippet_before
    assert terms_before == ["cdk"]

    # Combining mark, Hangul Jamo (standard + compatibility ㄱㅏ), Greek ς & ᾳ, and German eszett casefold
    combining_snippet, combining_terms = extract_match_snippet(
        "欢迎来到 Cafe\u0301 \u1100\u1161 \u3131\u314f ς ᾳ Straße 专营店",
        [("café",), ("가",), ("σ",), ("αι",), ("strasse",)],
        title="门店",
    )
    assert "Cafe\u0301" in combining_snippet
    assert "\u1100\u1161" in combining_snippet
    assert "\u3131\u314f" in combining_snippet
    assert "ᾳ" in combining_snippet
    assert set(combining_terms) == {"café", "가", "σ", "αι", "strasse"}
    # Compatibility Jamo standalone and reverse match
    compat_snippet, compat_terms = extract_match_snippet("专供 \u3131\u314f 服务", [("가",)], title="门店")
    assert "\u3131\u314f" in compat_snippet
    assert compat_terms == ["가"]
    reverse_snippet, reverse_terms = extract_match_snippet("专供 가 服务", [("\u3131\u314f",)], title="门店")
    assert "가" in reverse_snippet
    assert reverse_terms == ["가"]


def test_shop_search_preserves_literal_google_ai_shop_name(search_client, search_db):
    with search_db() as db:
        snapshot = db.scalar(select(CatalogSnapshot))
        prod = db.scalar(select(Product).where(Product.slug == "chatgpt-plus"))
        shop = Shop(
            token="google-ai-store",
            name="Google AI Store",
            description="专注官方工具订阅",
            source_url="https://google-ai-store.example",
            platform="ldxp",
        )
        db.add(shop)
        db.flush()
        raw = RawProduct(shop_id=shop.id, source_product_key="g1", original_name="官方订阅月卡")
        db.add(raw)
        db.flush()
        db.add(Offer(
            raw_product_id=raw.id,
            shop_id=shop.id,
            product_id=prod.id,
            snapshot_id=snapshot.id,
            price=Decimal("99.00"),
            currency="CNY",
            stock_status="in_stock",
            active=True,
            approved=True,
            observed_at=snapshot.published_at,
            is_comparable=True,
            delivery_type="subscription_recharge",
            item_fingerprint="google-ai-store-1",
        ))
        db.commit()

    res = search_client.get("/api/v1/shops/cards", params={"q": "Google AI"})
    assert res.status_code == 200
    assert [row["token"] for row in res.json()["items"]] == ["google-ai-store"]

