"""Durable article cache invalidations committed with editorial changes."""
from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from html.parser import HTMLParser
import json
import logging
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from uuid import uuid4

from sqlalchemy import delete, select, update
from ..core.config import get_settings
from ..models import CommunitySkill, SystemSetting

PREFIX = "skill-publication:"
logger = logging.getLogger(__name__)


def queue_publication(db, skill_id: int, *slugs: str) -> None:
    key = PREFIX + str(skill_id)
    pending = db.scalar(select(SystemSetting).where(SystemSetting.key == key).with_for_update())
    previous = json.loads(pending.value)["slugs"] if pending else []
    value = json.dumps({"slugs": sorted(set(previous).union(slugs)), "revision": uuid4().hex})
    if pending:
        pending.value = value
    else:
        db.add(SystemSetting(key=key, value=value))


class ArticleMetadata(HTMLParser):
    def __init__(self):
        super().__init__()
        self.values = {}

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "meta" and attrs.get("name") in {"article-slug", "article-revision"}:
            self.values[attrs["name"]] = attrs.get("content", "")


def publish_pending(session_factory, *, limit: int = 10) -> int:
    settings = get_settings()
    if not settings.content_revalidate_key:
        return 0
    with session_factory() as db:
        pending = list(db.execute(select(SystemSetting.key, SystemSetting.value)
                                  .where(SystemSetting.key.startswith(PREFIX)).order_by(SystemSetting.updated_at).limit(limit)))
    completed = 0
    base = settings.content_web_url.rstrip("/")
    for key, value in pending:
        slugs = json.loads(value)["slugs"]
        # Web reads this API. Do not hold a DB connection during network I/O.
        with session_factory() as db:
            current = dict(db.execute(select(CommunitySkill.slug, CommunitySkill.updated_at)
                                      .where(CommunitySkill.slug.in_(slugs), CommunitySkill.is_visible.is_(True))).all())
        try:
            for offset in range(0, len(slugs), 100):
                request = Request(base + "/api/content/revalidate", data=json.dumps({"slugs": slugs[offset:offset + 100]}).encode(),
                                  headers={"Content-Type": "application/json", "X-Content-Key": settings.content_revalidate_key}, method="POST")
                with urlopen(request, timeout=15) as response:
                    if response.status != 200 or json.load(response).get("ok") is not True:
                        raise ValueError("Web rejected article invalidation")
            # App Router invalidation is lazy: warm after its handler returns.
            for slug in slugs:
                try:
                    with urlopen(Request(base + "/skills/" + slug, headers={"User-Agent": "PriceMemo-Publisher/1"}), timeout=25) as response:
                        status, html = response.status, response.read(8 * 1024 * 1024 + 1)
                except HTTPError as exc:
                    status, html = exc.code, b""
                    exc.close()
                if slug not in current:
                    if status != 404:
                        raise ValueError("Withdrawn article remains accessible")
                    continue
                if status != 200 or len(html) > 8 * 1024 * 1024:
                    raise ValueError("Article generation failed")
                metadata = ArticleMetadata()
                metadata.feed(html.decode("utf-8"))
                stamp = datetime.fromisoformat(metadata.values.get("article-revision", "").replace("Z", "+00:00"))
                if stamp.tzinfo is None:
                    stamp = stamp.replace(tzinfo=timezone.utc)
                expected = current[slug].replace(tzinfo=timezone.utc) if current[slug].tzinfo is None else current[slug]
                if metadata.values.get("article-slug") != slug or stamp != expected:
                    raise ValueError("Article generation returned an outdated revision")
            with session_factory() as db:
                # Preserve new work queued by an edit during generation.
                db.execute(delete(SystemSetting).where(SystemSetting.key == key, SystemSetting.value == value))
                db.commit()
            completed += 1
        except Exception as exc:
            logger.warning("Article publication pending for %s: %s", key, type(exc).__name__)
            # Move failures behind other work without changing the revision.
            # The next polling cycle provides a bounded retry delay.
            with session_factory() as db:
                db.execute(update(SystemSetting).where(SystemSetting.key == key, SystemSetting.value == value)
                           .values(updated_at=datetime.now(timezone.utc)))
                db.commit()
    return completed


async def publication_loop(session_factory) -> None:
    while True:
        try:
            await asyncio.to_thread(publish_pending, session_factory)
        except Exception:
            logger.exception("Article publication queue could not be processed")
        await asyncio.sleep(10)
