from __future__ import annotations

import re
from urllib.parse import urlsplit

from sqlalchemy import case, cast, func, or_, select, update
from sqlalchemy.orm import Session

from .account_plans import canonical_product_slug
from ..models import CommunitySkill, Product
from .skill_publication import queue_publication
from ..schemas import (
    AdminCommunitySkillCreate,
    AdminCommunitySkillUpdate,
    CommunitySkillDetailOut,
    CommunitySkillPageOut,
    CommunitySkillSummaryOut,
    RelatedProductSummary,
)



def _json_array_contains(db: Session, column, value: str):
    if db.get_bind().dialect.name == "postgresql":
        from sqlalchemy.dialects.postgresql import JSONB

        return cast(column, JSONB).contains([value])
    members = func.json_each(column).table_valued("value")
    return select(1).select_from(members).where(members.c.value == value).exists()


_COVER_IMAGE = re.compile(r'!\[[^\]\n]*\]\(\s*<?([^\s<>()]{1,2048})>?(?:\s+"[^"\n]*")?\s*\)')


_COVER_SCAN_CHARS = 32768
_COVER_KINDS = ("article", "benchmark", "pk")
_TRUSTED_COVER_HOSTS = frozenset({
    "9to5google.com", "aboutamazon.com", "aitoolsthisweek.com", "ai-oriens.com",
    "agibot.com.cn", "all-ai.de", "anotherapple.com", "artificialanalysis.ai",
    "assets.aboutamazon.com", "assets.claude.com", "axel-labs.com", "blog.cloudflare.com",
    "blog.desdelinux.net", "blogger.googleusercontent.com", "blogs.nvidia.com",
    "cdn.sanity.io", "cdn-uploads.huggingface.co", "cdn.theoutpost.ai",
    "cdn-dynmedia-1.microsoft.com", "cf-assets.www.cloudflare.com",
    "chatgptaihub.com", "chromegeek.com", "cloudfront.net", "coheser.com", "community.pepperdine.edu",
    "console.upstage.ai", "coursiv.io", "d1lss44hh2trtw.cloudfront.net",
    "darioamodei.com", "danielwells.me", "data.alibabagroup.com", "deyronlabs.com",
    "filecdn.minimax.chat", "f004.backblazeb2.com", "findgoodai.com", "founder.ua",
    "github.blog", "googleusercontent.com",
    "gossipherald.com",
    "greenlightconsulting.com", "huggingface.co", "i0.wp.com", "i10x.ai",
    "i-dealdevelopment.com", "images.ctfassets.net", "images.flaviocopes.com",
    "images.fonearena.com", "images.highwise.com", "images.macrumors.com",
    "images.martincid.com", "images.seeklogo.com", "images.siliconangle.com",
    "image.theregister.com",
    "images.unsplash.com", "ieeker.com", "img.alicdn.com", "img.kurs.com.ua", "imgslim.geekpark.net",
    "investors.com", "iprsoftwaremedia.com", "latestainews.ai", "learn.g2.com",
    "malwarebytes.com", "makronomo.de", "media.aiarabai.com", "media.asiaone.com",
    "media.beehiiv.com", "media.nfnews.com", "modelbrief.app", "mytech-blog.com",
    "neuralbrew.ai", "news.sulat.com", "ourchinastory.com", "parentesis.media",
    "pinfuatlas.ai", "primeintellect.ai", "privnews.com", "promptgenius.net",
    "raw.githubusercontent.com", "remarkable.global", "res.cloudinary.com", "securityonline.info",
    "segmind-resources.s3.amazonaws.com", "shared.deepinfra.com", "siliconangle.com",
    "solafide.ca", "static.wixstatic.com", "storage.googleapis.com",
    "storage.ghost.io", "stuff.tv", "suberbuilder.sh", "supabase.co",
    "superbuilder.sh", "tadadakcode.com", "talentica.com", "techcrunch.com", "techotales.com",
    "techweez.com", "the-decoder.com", "thetechly.com", "theregister.com",
    "tribe-s3-production.imgix.net", "upload.wikimedia.org", "valuedurls.com",
    "verdict.co.uk", "vihaapps.com", "voxfor.com", "wmeojibgfvjvinftolho.supabase.co",
    "winbuzzer.com", "www-cdn.anthropic.com", "you.bot",
    "z-ai-bj.oss-cn-beijing.aliyuncs.com", "zappit.gr",
})


def article_cover(markdown: str, *, scan_all: bool = False) -> str:
    """Use a lead illustration or linked video poster, never the video itself."""
    source = markdown if scan_all else markdown[:_COVER_SCAN_CHARS]
    for match in _COVER_IMAGE.finditer(source):
        url = match[1]
        if re.fullmatch(r"/article-media/[\w-]+\.(?:webp|png|jpe?g|avif)", url, re.I):
            return url
        if not url.startswith("https://") or "\\" in url:
            continue
        try:
            parts = urlsplit(url)
            hostname = parts.hostname.lower().rstrip(".") if parts.hostname else ""
            # Publishers commonly serve images from their matching www host.
            # Accept that exact variant, while rejecting arbitrary subdomains.
            trusted = hostname in _TRUSTED_COVER_HOSTS or (
                hostname.startswith("www.") and hostname[4:] in _TRUSTED_COVER_HOSTS
            )
            if trusted and parts.username is None and not parts.path.lower().endswith((".mp4", ".webm")):
                return url
        except ValueError:
            continue
    return ""


_SUMMARY_COLUMNS = (
    CommunitySkill.id,
    CommunitySkill.slug,
    CommunitySkill.kind,
    CommunitySkill.title,
    CommunitySkill.subtitle,
    CommunitySkill.summary,
    CommunitySkill.author_name,
    CommunitySkill.author_url,
    CommunitySkill.repo_url,
    CommunitySkill.stars_count,
    CommunitySkill.install_command,
    CommunitySkill.demo_url,
    CommunitySkill.demo_type,
    CommunitySkill.tags,
    CommunitySkill.target_models,
    CommunitySkill.related_product_slug,
    CommunitySkill.is_pinned,
    CommunitySkill.is_visible,
    CommunitySkill.sort_order,
    CommunitySkill.view_count,
    CommunitySkill.copy_count,
    CommunitySkill.created_at,
    CommunitySkill.updated_at,
)


def list_community_skills(
    db: Session,
    *,
    kind: str | None = None,
    tag: str | None = None,
    model: str | None = None,
    search: str | None = None,
    sort: str = "newest",
    page: int = 1,
    page_size: int = 20,
    visible_only: bool = True,
) -> CommunitySkillPageOut:
    conditions = []
    if visible_only:
        conditions.append(CommunitySkill.is_visible.is_(True))
    if kind:
        conditions.append(CommunitySkill.kind == kind)
    if search:
        term = f"%{search.strip()}%"
        conditions.append(
            or_(
                CommunitySkill.title.ilike(term),
                CommunitySkill.subtitle.ilike(term),
                CommunitySkill.summary.ilike(term),
                CommunitySkill.author_name.ilike(term),
            )
        )
    if tag:
        conditions.append(_json_array_contains(db, CommunitySkill.tags, tag))
    if model:
        conditions.append(_json_array_contains(db, CommunitySkill.target_models, model))

    total = int(db.scalar(
        select(func.count(CommunitySkill.id)).where(*conditions)
    ) or 0)
    offset = max(0, (page - 1) * page_size)

    if sort == "stars":
        order_clauses = (
            CommunitySkill.stars_count.desc(),
            CommunitySkill.created_at.desc(),
            CommunitySkill.id.desc(),
        )
    elif sort == "views":
        order_clauses = (
            CommunitySkill.view_count.desc(),
            CommunitySkill.created_at.desc(),
            CommunitySkill.id.desc(),
        )
    elif sort == "pinned":
        order_clauses = (
            CommunitySkill.is_pinned.desc(),
            CommunitySkill.created_at.desc(),
            CommunitySkill.id.desc(),
        )
    else:  # "newest" / default: 按照发布时间倒序排
        order_clauses = (
            CommunitySkill.created_at.desc(),
            CommunitySkill.sort_order.desc(),
            CommunitySkill.id.desc(),
        )

    # Public pins must stay ahead of the selected sort, before pagination.
    if visible_only and sort != "pinned":
        order_clauses = (CommunitySkill.is_pinned.desc(), *order_clauses)

    columns = list(_SUMMARY_COLUMNS)
    if kind in _COVER_KINDS:
        columns.extend((
            func.substr(CommunitySkill.content_markdown, 1, _COVER_SCAN_CHARS).label("lead"),
            func.length(CommunitySkill.content_markdown).label("content_size"),
        ))
    elif kind is None:
        is_cover_kind = CommunitySkill.kind.in_(_COVER_KINDS)
        columns.extend((
            case(
                (is_cover_kind, func.substr(CommunitySkill.content_markdown, 1, _COVER_SCAN_CHARS)),
                else_="",
            ).label("lead"),
            case(
                (is_cover_kind, func.length(CommunitySkill.content_markdown)),
                else_=0,
            ).label("content_size"),
        ))
    page_stmt = select(*columns).where(*conditions).order_by(*order_clauses).offset(offset).limit(page_size)
    paged = list(db.execute(page_stmt).mappings())
    covers: dict[int, str] = {}
    if kind is None or kind in _COVER_KINDS:
        late_image_ids = []
        for item in paged:
            if item["kind"] not in _COVER_KINDS:
                continue
            cover = article_cover(item.get("lead") or "")
            if cover:
                covers[int(item["id"])] = cover
            elif int(item.get("content_size") or 0) > _COVER_SCAN_CHARS:
                late_image_ids.append(int(item["id"]))
        if late_image_ids:
            # Read full Markdown only for long entries with no lead image in
            # the bounded prefix. Most rows never add more data to this query.
            body_stmt = select(CommunitySkill.id, CommunitySkill.content_markdown).where(
                CommunitySkill.id.in_(late_image_ids)
            )
            for item in db.execute(body_stmt).mappings():
                covers[int(item["id"])] = article_cover(item["content_markdown"] or "", scan_all=True)

    # Collect kinds and all tags for facet navigation
    facet_conditions = []
    if visible_only:
        facet_conditions.append(CommunitySkill.is_visible.is_(True))
    if kind:
        # Facets are scoped to the selected content type, independent of the
        # current search, tag/model filter, or pagination page.
        facet_conditions.append(CommunitySkill.kind == kind)
    kinds = sorted(
        value
        for value in db.scalars(
            select(CommunitySkill.kind).where(*facet_conditions).distinct()
        )
        if value
    )
    all_tags = sorted({
        tag_value
        for tags in db.scalars(select(CommunitySkill.tags).where(*facet_conditions))
        for tag_value in (tags or [])
        if tag_value
    })

    return CommunitySkillPageOut(
        items=[
            CommunitySkillSummaryOut(**item, cover_url=covers.get(int(item["id"]), ""))
            for item in paged
        ],
        total=total,
        page=page,
        page_size=page_size,
        kinds=kinds,
        all_tags=all_tags,
    )


def get_community_skill_by_slug(
    db: Session,
    slug: str,
    *,
    visible_only: bool = True,
    increment_view: bool = False,
) -> CommunitySkillDetailOut | None:
    stmt = select(CommunitySkill).where(CommunitySkill.slug == slug)
    if visible_only:
        stmt = stmt.where(CommunitySkill.is_visible.is_(True))
    skill = db.scalar(stmt)
    if not skill:
        return None

    if increment_view:
        db.execute(
            update(CommunitySkill)
            .where(CommunitySkill.id == skill.id)
            .values(view_count=CommunitySkill.view_count + 1, updated_at=CommunitySkill.updated_at)
        )
        db.commit()
        db.refresh(skill)

    related_product = None
    if skill.related_product_slug:
        product_stmt = select(Product).where(Product.slug == canonical_product_slug(skill.related_product_slug))
        if visible_only:
            product_stmt = product_stmt.where(Product.is_visible.is_(True))
        prod = db.scalar(product_stmt)
        if prod:
            related_product = RelatedProductSummary(
                slug=prod.slug,
                platform=prod.platform,
                display_name=prod.display_name,
                subtitle=prod.subtitle or "",
                product_type=prod.product_type or "other",
            )

    data = CommunitySkillDetailOut.model_validate(skill, from_attributes=True)
    data.related_product = related_product
    if related_product is not None:
        data.related_product_slug = related_product.slug
    if visible_only and related_product is None:
        data.related_product_slug = None
    return data


def record_community_skill_copy(db: Session, slug: str) -> bool:
    result = db.execute(
        update(CommunitySkill)
        .where(
            CommunitySkill.slug == slug,
            CommunitySkill.is_visible.is_(True),
        )
        .values(copy_count=CommunitySkill.copy_count + 1, updated_at=CommunitySkill.updated_at)
    )
    if result.rowcount != 1:
        db.rollback()
        return False
    db.commit()
    return True


def admin_create_community_skill(db: Session, data: AdminCommunitySkillCreate) -> CommunitySkill:
    skill = CommunitySkill(
        slug=data.slug.strip(),
        kind=data.kind.strip(),
        title=data.title.strip(),
        subtitle=data.subtitle.strip(),
        summary=data.summary.strip(),
        content_markdown=data.content_markdown,
        prompt_template=data.prompt_template,
        author_name=data.author_name.strip(),
        author_url=data.author_url.strip(),
        repo_url=data.repo_url.strip(),
        stars_count=data.stars_count,
        install_command=data.install_command.strip(),
        demo_url=data.demo_url.strip(),
        demo_type=data.demo_type.strip(),
        tags=data.tags or [],
        target_models=data.target_models or [],
        related_product_slug=canonical_product_slug(data.related_product_slug) if data.related_product_slug else None,
        is_pinned=data.is_pinned,
        is_visible=data.is_visible,
        sort_order=data.sort_order,
    )
    db.add(skill)
    db.flush()
    queue_publication(db, skill.id, skill.slug)
    db.commit()
    db.refresh(skill)
    return skill


def admin_update_community_skill(
    db: Session, skill_id: int, data: AdminCommunitySkillUpdate
) -> CommunitySkill | None:
    skill = db.scalar(select(CommunitySkill).where(CommunitySkill.id == skill_id).with_for_update())
    if not skill:
        return None

    old_slug = skill.slug
    update_dict = data.model_dump(exclude_unset=True)
    if update_dict.get("related_product_slug"):
        update_dict["related_product_slug"] = canonical_product_slug(update_dict["related_product_slug"])
    for key, value in update_dict.items():
        if hasattr(skill, key):
            setattr(skill, key, value)

    db.flush()
    queue_publication(db, skill.id, old_slug, skill.slug)
    db.commit()
    db.refresh(skill)
    return skill


def admin_delete_community_skill(db: Session, skill_id: int) -> bool:
    skill = db.scalar(select(CommunitySkill).where(CommunitySkill.id == skill_id).with_for_update())
    if not skill:
        return False
    queue_publication(db, skill.id, skill.slug)
    db.delete(skill)
    db.commit()
    return True


def admin_toggle_community_skill_visibility(db: Session, skill_id: int) -> CommunitySkill | None:
    skill = db.scalar(select(CommunitySkill).where(CommunitySkill.id == skill_id).with_for_update())
    if not skill:
        return None
    skill.is_visible = not skill.is_visible
    queue_publication(db, skill.id, skill.slug)
    db.commit()
    db.refresh(skill)
    return skill


def seed_default_community_skills(db: Session) -> int:
    from .seed_skills_data import INITIAL_SKILLS_DATA

    created_count = 0
    for item in INITIAL_SKILLS_DATA:
        existing = db.scalar(select(CommunitySkill).where(CommunitySkill.slug == item["slug"]))
        if not existing:
            skill = CommunitySkill(**item)
            db.add(skill)
            created_count += 1
    db.commit()
    return created_count
