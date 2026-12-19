import pytest
from fastapi import HTTPException
from pydantic import ValidationError
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from app.database import Base
from app.models import CommunitySkill, Product
from app.routers.admin import (
    admin_delete_skill,
    admin_get_skill_detail,
    admin_get_skills,
    admin_post_skill,
    admin_put_skill,
    admin_toggle_skill_visibility,
)
from app.routers.public import (
    public_community_skill_copy,
    public_community_skill_detail,
    public_community_skill_view,
    public_community_skills,
)
from app.schemas import AdminCommunitySkillCreate, AdminCommunitySkillUpdate
from app.services.community_skills import article_cover, seed_default_community_skills


@pytest.fixture
def db_session():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        # Add a sample product for relationship testing
        prod = Product(
            slug="chatgpt-plus",
            platform="OpenAI",
            display_name="ChatGPT Plus",
            subtitle="Plus 订阅",
            description="ChatGPT Plus 描述",
            product_type="subscription",
        )
        db.add(prod)
        db.commit()
        yield db


def test_listing_includes_only_cover_and_keeps_body_private(db_session: Session):
    for kind in ("article", "benchmark", "pk"):
        admin_post_skill(payload=AdminCommunitySkillCreate(
            slug=f"cover-{kind}", title="示例", kind=kind, tags=[f"tag-{kind}"],
            content_markdown="[![视频封面](/article-media/intro-v1.webp)](/article-media/intro.mp4)\n正文",
        ), db=db_session)
        item = public_community_skills(kind=kind, db=db_session).items[0]
        assert item.cover_url == "/article-media/intro-v1.webp"
        assert "content_markdown" not in item.model_dump()
        assert "lead" not in item.model_dump()
    assert article_cover('![图](https://9to5google.com/a.jpg?size=640 "封面")') == "https://9to5google.com/a.jpg?size=640"
    assert article_cover("![图](https://www.9to5google.com/a.jpg)") == "https://www.9to5google.com/a.jpg"
    assert article_cover("![图](https://blogger.googleusercontent.com/a.jpg)") == "https://blogger.googleusercontent.com/a.jpg"
    assert article_cover("![图](https://image.theregister.com/a.jpg)") == "https://image.theregister.com/a.jpg"
    assert article_cover("![图](https://console.upstage.ai/a.jpg)") == "https://console.upstage.ai/a.jpg"
    assert article_cover("![图](https://www.findgoodai.com/a.jpg)") == "https://www.findgoodai.com/a.jpg"
    assert article_cover("![图](https://chatgptaihub.com/a.jpg)") == "https://chatgptaihub.com/a.jpg"
    assert article_cover("![图](https://founder.ua/a.jpg)") == "https://founder.ua/a.jpg"
    assert article_cover("![图](https://ieeker.com/a.jpg)") == "https://ieeker.com/a.jpg"
    assert article_cover("![x](https://unknown.example/pixel.png)") == ""
    assert article_cover("![x](https://not9to5google.com/pixel.png)") == ""
    assert article_cover("![x](https://www.not9to5google.com/pixel.png)") == ""
    assert article_cover("![x](https://sub.9to5google.com/image.png)") == ""
    assert article_cover("![首图](/article-media/first.webp)\n![第二张](https://example.org/second.jpg)") == "/article-media/first.webp"
    assert article_cover("![x](//example.org/a.jpg)\n![a](https://user:pass@example.org/x.png)") == ""
    assert article_cover("![x](/article-media/../input.png)\n![y](data:image/png;base64,test)") == ""
    assert article_cover("![x](https://[broken)\n![a](/article-media/main.png)") == "/article-media/main.png"
    assert article_cover("a" * 16000 + "![a](/article-media/late.png)") == "/article-media/late.png"
    assert article_cover("a" * 32768 + "![a](/article-media/late.png)") == ""

    late = admin_post_skill(payload=AdminCommunitySkillCreate(
        slug="late-cover-image", title="较长博文", kind="article",
        content_markdown="正文 " * 12000 + "![首张图](/article-media/late-v1.webp)",
    ), db=db_session)
    long_item = next(item for item in public_community_skills(kind="article", page_size=100, db=db_session).items
                     if item.id == late.id)
    assert long_item.cover_url == "/article-media/late-v1.webp"
    mixed = public_community_skills(page_size=100, db=db_session)
    assert any(item.slug == "cover-article" and item.cover_url == "/article-media/intro-v1.webp" for item in mixed.items)
    assert all(not item.cover_url for item in mixed.items if item.kind == "skill")
    article_facets = public_community_skills(kind="article", page=2, page_size=1, q="needle", db=db_session)
    assert "tag-article" in article_facets.all_tags
    assert "tag-benchmark" not in article_facets.all_tags
    article_tags = public_community_skills(kind="article", db=db_session).all_tags
    assert "tag-article" in article_tags
    assert "tag-skill" not in article_tags


def test_seed_and_public_community_skills(db_session: Session):
    # 1. Seed
    created = seed_default_community_skills(db_session)
    assert created >= 11

    # Idempotent seed
    assert seed_default_community_skills(db_session) == 0

    edited = db_session.scalar(
        select(CommunitySkill).where(CommunitySkill.slug == "pelican-bicycle-benchmark")
    )
    assert edited is not None
    admin_put_skill(
        skill_id=edited.id,
        payload=AdminCommunitySkillUpdate(title="管理员自定义标题", is_visible=False),
        db=db_session,
    )
    assert seed_default_community_skills(db_session) == 0
    persisted = admin_get_skills(q="管理员自定义标题", db=db_session)
    assert persisted.total == 1
    assert persisted.items[0].is_visible is False
    admin_put_skill(
        skill_id=edited.id,
        payload=AdminCommunitySkillUpdate(title="鹈鹕骑自行车 Benchmark", is_visible=True),
        db=db_session,
    )

    # 2. Public listing (All)
    res = public_community_skills(db=db_session)
    assert res.total >= 11
    assert "benchmark" in res.kinds
    assert "skill" in res.kinds
    assert len(res.all_tags) > 0

    # 3. Filter by kind
    benchmark_res = public_community_skills(kind="benchmark", db=db_session)
    assert benchmark_res.total >= 2
    for item in benchmark_res.items:
        assert item.kind == "benchmark"

    # 4. Filter by tag
    tag_res = public_community_skills(tag="UI 审美", db=db_session)
    assert tag_res.total >= 1
    assert any("UI 审美" in item.tags for item in tag_res.items)

    # Content reads and static prewarming do not count browser visits.
    detail = public_community_skill_detail(slug="pelican-bicycle-benchmark", db=db_session)
    assert detail.slug == "pelican-bicycle-benchmark"
    assert detail.view_count == 0
    assert detail.related_product is not None
    assert detail.related_product.slug == "chatgpt-plus"

    product = db_session.scalar(select(Product).where(Product.slug == "chatgpt-plus"))
    product.is_visible = False
    db_session.commit()
    hidden_product_detail = public_community_skill_detail(slug="pelican-bicycle-benchmark", db=db_session)
    assert hidden_product_detail.related_product is None
    assert hidden_product_detail.related_product_slug is None
    product.is_visible = True
    db_session.commit()

    public_community_skill_view(slug="pelican-bicycle-benchmark", db=db_session)
    detail2 = public_community_skill_detail(slug="pelican-bicycle-benchmark", db=db_session)
    assert detail2.view_count == 1

    # 6. Copy count increment
    copy_res = public_community_skill_copy(slug="pelican-bicycle-benchmark", db=db_session)
    assert copy_res == {"status": "ok"}
    detail3 = public_community_skill_detail(slug="pelican-bicycle-benchmark", db=db_session)
    assert detail3.copy_count == 1


def test_admin_community_skill_crud(db_session: Session):
    # 1. Create
    payload = AdminCommunitySkillCreate(
        slug="my-custom-test-skill",
        kind="article",
        title="测试自定义博文分享",
        subtitle="副标题测试",
        summary="这是一篇测试分享文章",
        content_markdown="# 详细正文",
        author_name="测试者",
        author_url="https://example.com",
        tags=["心得", "测试"],
        target_models=["GPT-6"],
        related_product_slug="chatgpt-plus",
        is_pinned=True,
    )
    created = admin_post_skill(payload=payload, db=db_session)
    assert created.slug == "my-custom-test-skill"
    assert created.is_pinned is True

    # Duplicate slug rejected
    with pytest.raises(HTTPException) as exc:
        admin_post_skill(payload=payload, db=db_session)
    assert exc.value.status_code == 409

    # 2. Update
    update_payload = AdminCommunitySkillUpdate(title="修改后的标题", sort_order=42)
    updated = admin_put_skill(skill_id=created.id, payload=update_payload, db=db_session)
    assert updated.title == "修改后的标题"
    assert updated.sort_order == 42

    # 3. Toggle visibility
    toggled = admin_toggle_skill_visibility(skill_id=created.id, db=db_session)
    assert toggled.is_visible is False

    # When hidden, public detail returns 404
    with pytest.raises(HTTPException) as exc:
        public_community_skill_detail(slug="my-custom-test-skill", db=db_session)
    assert exc.value.status_code == 404

    before_copy_count = db_session.scalar(
        select(CommunitySkill.copy_count).where(CommunitySkill.id == created.id)
    )
    with pytest.raises(HTTPException) as exc:
        public_community_skill_copy(slug="my-custom-test-skill", db=db_session)
    assert exc.value.status_code == 404
    assert db_session.scalar(
        select(CommunitySkill.copy_count).where(CommunitySkill.id == created.id)
    ) == before_copy_count

    admin_detail = admin_get_skill_detail(skill_id=created.id, db=db_session)
    assert admin_detail.content_markdown == "# 详细正文"
    assert admin_detail.is_visible is False

    # But admin listing includes it
    admin_list = admin_get_skills(q="修改后的标题", db=db_session)
    assert admin_list.total == 1
    assert admin_list.items[0].is_visible is False

    # Toggle back to visible
    admin_toggle_skill_visibility(skill_id=created.id, db=db_session)
    assert public_community_skill_detail(slug="my-custom-test-skill", db=db_session) is not None

    # 4. Delete
    del_res = admin_delete_skill(skill_id=created.id, db=db_session)
    assert del_res["ok"] is True
    assert admin_get_skills(q="修改后的标题", db=db_session).total == 0


@pytest.mark.parametrize("slug", ["contains/slash", "has space", "query?value", "double--dash"])
def test_community_skill_slug_must_be_url_safe(slug: str):
    with pytest.raises(ValidationError):
        AdminCommunitySkillCreate(slug=slug, title="invalid")
    with pytest.raises(ValidationError):
        AdminCommunitySkillUpdate(slug=slug)


def test_community_skill_slug_is_normalized_to_lowercase():
    assert AdminCommunitySkillCreate(slug="Upper-Case", title="normalized").slug == "upper-case"
    assert AdminCommunitySkillUpdate(slug="Upper-Case").slug == "upper-case"


def test_community_skill_update_rejects_null_for_non_nullable_fields():
    with pytest.raises(ValidationError):
        AdminCommunitySkillUpdate(title=None)
    assert AdminCommunitySkillUpdate(related_product_slug=None).related_product_slug is None


@pytest.mark.parametrize("field", ["author_url", "repo_url"])
@pytest.mark.parametrize("url", ["javascript:alert(1)", "http://example.com", "https://user:pass@example.com"])
def test_community_skill_external_urls_require_safe_https(field: str, url: str):
    with pytest.raises(ValidationError):
        AdminCommunitySkillCreate(slug="safe-url", title="safe", **{field: url})
    with pytest.raises(ValidationError):
        AdminCommunitySkillUpdate(**{field: url})


@pytest.mark.parametrize(
    "url",
    ["https://example.com/demo.html", "//example.com/demo.html", "/demos/../secret.html", "/demos/demo.html?token=secret"],
)
def test_community_skill_demo_url_is_local_html(url: str):
    with pytest.raises(ValidationError):
        AdminCommunitySkillCreate(slug="safe-demo", title="safe", demo_url=url)
    assert AdminCommunitySkillCreate(
        slug="safe-demo", title="safe", demo_url="/demos/benchmarks/example.html"
    ).demo_url == "/demos/benchmarks/example.html"


def test_community_skills_sorted_by_created_at_desc(db_session: Session):
    import datetime
    now = datetime.datetime.now(datetime.timezone.utc)
    s1 = CommunitySkill(slug="old-skill", title="旧技能", created_at=now - datetime.timedelta(days=2))
    s2 = CommunitySkill(slug="new-skill", title="新技能", created_at=now)
    s3 = CommunitySkill(slug="mid-skill", title="中技能", created_at=now - datetime.timedelta(days=1))
    db_session.add_all([s1, s2, s3])
    db_session.commit()

    res = public_community_skills(db=db_session)
    slugs = [item.slug for item in res.items if item.slug in {"old-skill", "new-skill", "mid-skill"}]
    assert slugs == ["new-skill", "mid-skill", "old-skill"]


@pytest.mark.parametrize(
    ("sort", "expected"),
    [
        ("newest", ["recent-pin", "old-pin", "new-article", "mid-article"]),
        ("stars", ["recent-pin", "old-pin", "mid-article", "new-article"]),
        ("views", ["old-pin", "recent-pin", "mid-article", "new-article"]),
        ("pinned", ["recent-pin", "old-pin", "new-article", "mid-article"]),
    ],
)
def test_public_pins_precede_other_articles_before_pagination(db_session: Session, sort: str, expected: list[str]):
    from datetime import datetime, timedelta, timezone

    now = datetime.now(timezone.utc)
    db_session.add_all([
        CommunitySkill(
            slug="old-pin", kind="article", title="较早的置顶文章", is_pinned=True,
            created_at=now - timedelta(days=3), stars_count=10, view_count=200,
        ),
        CommunitySkill(
            slug="recent-pin", kind="article", title="较新的置顶文章", is_pinned=True,
            created_at=now - timedelta(days=2), stars_count=20, view_count=100,
        ),
        CommunitySkill(
            slug="mid-article", kind="article", title="较早的普通文章",
            created_at=now - timedelta(days=1), stars_count=2000, view_count=2000,
        ),
        CommunitySkill(
            slug="new-article", kind="article", title="最新的普通文章",
            created_at=now, stars_count=1000, view_count=1000,
        ),
        CommunitySkill(
            slug="hidden-pin", kind="article", title="隐藏的置顶文章", is_pinned=True,
            is_visible=False, created_at=now + timedelta(days=1), stars_count=3000, view_count=3000,
        ),
    ])
    db_session.commit()

    first_page = public_community_skills(kind="article", sort=sort, page=1, page_size=2, db=db_session)
    second_page = public_community_skills(kind="article", sort=sort, page=2, page_size=2, db=db_session)

    assert first_page.total == second_page.total == 4
    assert all(item.is_pinned for item in first_page.items)
    assert not any(item.is_pinned for item in second_page.items)
    assert [item.slug for item in [*first_page.items, *second_page.items]] == expected


def test_admin_pin_toggle_changes_default_public_order(db_session: Session):
    from datetime import datetime, timedelta, timezone

    now = datetime.now(timezone.utc)
    older = CommunitySkill(slug="older-article", title="旧文章", created_at=now - timedelta(days=1))
    newer = CommunitySkill(slug="newer-article", title="新文章", created_at=now)
    db_session.add_all([older, newer])
    db_session.commit()

    admin_put_skill(skill_id=older.id, payload=AdminCommunitySkillUpdate(is_pinned=True), db=db_session)
    assert [item.slug for item in public_community_skills(db=db_session).items] == [older.slug, newer.slug]
    assert [item.slug for item in admin_get_skills(db=db_session).items] == [newer.slug, older.slug]

    admin_put_skill(skill_id=older.id, payload=AdminCommunitySkillUpdate(is_pinned=False), db=db_session)
    assert [item.slug for item in public_community_skills(db=db_session).items] == [newer.slug, older.slug]
