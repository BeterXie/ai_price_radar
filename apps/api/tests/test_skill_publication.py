import io
import json
from datetime import datetime, timezone
from urllib.error import HTTPError

from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from app.database import Base
from app.models import CommunitySkill, SystemSetting
from app.schemas import AdminCommunitySkillCreate, AdminCommunitySkillUpdate
from app.services.community_skills import (
    admin_create_community_skill, admin_update_community_skill, admin_delete_community_skill,
    get_community_skill_by_slug, record_community_skill_copy,
)
from app.services import skill_publication as publication
from app.routers.admin import skill_publication_status, rebuild_skill_pages
from app.core.config import Settings
from pydantic import ValidationError
import pytest


def setup(monkeypatch):
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    monkeypatch.setattr(publication.get_settings(), "content_revalidate_key", "x" * 40)
    monkeypatch.setattr(publication.get_settings(), "content_web_url", "http://web:3000")
    with factory() as db:
        row = admin_create_community_skill(db, AdminCommunitySkillCreate(slug="article-a", title="A", content_markdown="Full article"))
        identity = row.id
    return factory, identity


def test_reads_and_counts_do_not_change_editorial_timestamp(monkeypatch):
    factory, identity = setup(monkeypatch)
    with factory() as db:
        before = db.get(CommunitySkill, identity).updated_at
        assert get_community_skill_by_slug(db, "article-a").view_count == 0
        assert get_community_skill_by_slug(db, "article-a", increment_view=True).view_count == 1
        assert record_community_skill_copy(db, "article-a")
        assert db.get(CommunitySkill, identity).updated_at == before
        assert len(list(db.scalars(select(SystemSetting)))) == 1
        assert skill_publication_status(db)["enabled"] is True
        assert skill_publication_status(db)["pending"][0]["slugs"] == ["article-a"]
        assert rebuild_skill_pages(db)["queued"] == 1
        admin_update_community_skill(db, identity, AdminCommunitySkillUpdate(title="Revised"))
        assert db.get(CommunitySkill, identity).updated_at != before


def test_rename_delete_and_retry_keep_old_urls_in_durable_queue(monkeypatch):
    factory, identity = setup(monkeypatch)
    with factory() as db:
        admin_update_community_skill(db, identity, AdminCommunitySkillUpdate(slug="article-b"))
        admin_update_community_skill(db, identity, AdminCommunitySkillUpdate(slug="article-c"))
        pending = db.get(SystemSetting, publication.PREFIX + str(identity))
        assert json.loads(pending.value)["slugs"] == ["article-a", "article-b", "article-c"]
    monkeypatch.setattr(publication, "urlopen", lambda *a, **k: (_ for _ in ()).throw(OSError("offline")))
    assert publication.publish_pending(factory) == 0
    with factory() as db:
        assert db.get(SystemSetting, publication.PREFIX + str(identity)) is not None
        admin_delete_community_skill(db, identity)
    calls = []
    class Response(io.BytesIO):
        status = 200
    def fetch(request, **kwargs):
        calls.append(request.full_url)
        if request.get_method() == "POST":
            return Response(b'{"ok":true}')
        raise HTTPError(request.full_url, 404, "deleted", {}, None)
    monkeypatch.setattr(publication, "urlopen", fetch)
    assert publication.publish_pending(factory) == 1
    assert len(calls) == 4
    with factory() as db:
        assert db.get(SystemSetting, publication.PREFIX + str(identity)) is None


def test_successful_prewarmer_checks_revision_and_does_not_drop_concurrent_edit(monkeypatch):
    factory, identity = setup(monkeypatch)
    with factory() as db:
        stamp = db.get(CommunitySkill, identity).updated_at.replace(tzinfo=timezone.utc).isoformat()
    class Response(io.BytesIO):
        status = 200
    def fetch(request, **kwargs):
        if request.get_method() == "POST":
            return Response(b'{"ok":true}')
        with factory() as db:
            admin_update_community_skill(db, identity, AdminCommunitySkillUpdate(title="Concurrent edit"))
        return Response(f'<meta name="article-slug" content="article-a"><meta name="article-revision" content="{stamp}">'.encode())
    monkeypatch.setattr(publication, "urlopen", fetch)
    assert publication.publish_pending(factory) == 1
    with factory() as db:
        assert db.get(SystemSetting, publication.PREFIX + str(identity)) is not None
    monkeypatch.setattr(publication, "urlopen", lambda *a, **k: Response(b'{"ok":true}'))
    assert publication.publish_pending(factory) == 0  # 200 without article metadata is not success


def test_more_than_one_hundred_old_slugs_are_invalidated_in_batches(monkeypatch):
    factory, identity = setup(monkeypatch)
    with factory() as db:
        publication.queue_publication(db, identity, *[f"previous-{i}" for i in range(105)])
        db.commit()
        admin_delete_community_skill(db, identity)
    batches = []
    class Response(io.BytesIO):
        status = 200
    def fetch(request, **kwargs):
        if request.get_method() == "POST":
            batches.append(json.loads(request.data)["slugs"])
            return Response(b'{"ok":true}')
        raise HTTPError(request.full_url, 404, "deleted", {}, None)
    monkeypatch.setattr(publication, "urlopen", fetch)
    assert publication.publish_pending(factory) == 1
    assert [len(batch) for batch in batches] == [100, 6]


def test_failed_oldest_work_does_not_starve_later_publications(monkeypatch):
    factory, identity = setup(monkeypatch)
    with factory() as db:
        admin_delete_community_skill(db, identity)
        publication.queue_publication(db, 999, "later")
        db.commit()
    class Response(io.BytesIO):
        status = 200
    def fetch(request, **kwargs):
        if request.get_method() == "POST":
            if "article-a" in json.loads(request.data)["slugs"]:
                raise OSError("first article fails")
            return Response(b'{"ok":true}')
        raise HTTPError(request.full_url, 404, "deleted", {}, None)
    monkeypatch.setattr(publication, "urlopen", fetch)
    assert publication.publish_pending(factory, limit=1) == 0
    assert publication.publish_pending(factory, limit=1) == 1
    with factory() as db:
        assert db.get(SystemSetting, publication.PREFIX + str(identity)) is not None
        assert db.get(SystemSetting, publication.PREFIX + "999") is None


def test_sqlite_naive_revision_is_normalized_and_success_clears_work(monkeypatch):
    factory, identity = setup(monkeypatch)
    with factory() as db:
        stamp = db.get(CommunitySkill, identity).updated_at.isoformat()
    class Response(io.BytesIO):
        status = 200
    def fetch(request, **kwargs):
        if request.get_method() == "POST": return Response(b'{"ok":true}')
        return Response(f'<meta name="article-slug" content="article-a"><meta name="article-revision" content="{stamp}">'.encode())
    monkeypatch.setattr(publication, "urlopen", fetch)
    assert publication.publish_pending(factory) == 1
    with factory() as db:
        assert db.get(SystemSetting, publication.PREFIX + str(identity)) is None


def test_invalid_publication_key_fails_before_running_a_worker():
    with pytest.raises(ValidationError): Settings(content_revalidate_key="short")
    with pytest.raises(ValidationError): Settings(content_revalidate_key="密" * 40)
    for suffix in ["\r", "\n", "\t", " "]:
        with pytest.raises(ValidationError): Settings(content_revalidate_key="x" * 40 + suffix)
        with pytest.raises(ValidationError): Settings(content_revalidate_key=suffix + "x" * 40)
    assert Settings(content_revalidate_key="").content_revalidate_key == ""
