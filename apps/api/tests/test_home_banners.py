from datetime import datetime, timedelta, timezone
import importlib.util
import io
import json
from pathlib import Path
from urllib.parse import urlsplit

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.config import get_settings
from app.database import Base, get_db
from app.main import app
from app.models import AdSlot, CommunitySkill, SystemSetting
from app.services.db_migration import ensure_home_banner_columns
from app.services.home_banners import MOTION_KEY

ADMIN = {"X-Admin-Key": "home-banner-test-key"}
ADMIN_PATH = "/api/v1/admin/home-banners"
PUBLIC_PATH = "/api/v1/home-banners"
DEFAULT_MOTION = {
    "interval_ms": 7000, "transition_ms": 220, "shrink_enabled": True,
    "shrink_delay_ms": 5000, "shrink_duration_ms": 2600, "settled_height": "standard",
}


@pytest.fixture
def setup(monkeypatch):
    monkeypatch.setattr(get_settings(), "admin_api_key", ADMIN["X-Admin-Key"])
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    db = sessionmaker(bind=engine)()
    app.dependency_overrides[get_db] = lambda: db
    try:
        yield TestClient(app), db
    finally:
        app.dependency_overrides.clear()
        db.close()
        engine.dispose()


def create(client, **values):
    payload = {"title": "首页推荐", "link_url": "/skills", "content_type": "news", "is_enabled": True, **values}
    response = client.post(ADMIN_PATH, headers=ADMIN, json=payload)
    assert response.status_code == 201, response.text
    return response.json()


def enable(client, value=True):
    response = client.patch(ADMIN_PATH + "/settings", headers=ADMIN, json={"enabled": value})
    assert response.status_code == 200, response.text


def test_banner_master_switch_retains_content_and_does_not_leak_to_ads(setup):
    client, db = setup
    assert client.get(ADMIN_PATH).status_code == 401
    assert client.patch(ADMIN_PATH + "/settings", json={"enabled": True}).status_code == 401
    row = create(client)
    assert client.get(PUBLIC_PATH).json() == {"enabled": False, "autoplay": True, "motion": DEFAULT_MOTION, "items": []}
    enable(client)
    public = client.get(PUBLIC_PATH)
    assert public.headers["cache-control"] == "no-store"
    assert [x["id"] for x in public.json()["items"]] == [row["id"]]
    assert client.get("/api/v1/ads").json()["items"] == []
    assert client.get("/api/v1/ads?placement=home_banner").json()["items"] == []
    assert client.get("/api/v1/admin/ads", headers=ADMIN).json() == []
    assert client.patch(f"/api/v1/admin/ads/{row['id']}", headers=ADMIN, json={"placement": "home_hero"}).status_code == 404
    assert client.post(f"/api/v1/ads/{row['id']}/click").status_code == 404
    assert client.post(f"{PUBLIC_PATH}/{row['id']}/click").json()["click_count"] == 1
    enable(client, False)
    assert client.get(PUBLIC_PATH).json()["items"] == []
    assert client.post(f"{PUBLIC_PATH}/{row['id']}/click").status_code == 404
    saved = client.get(ADMIN_PATH, headers=ADMIN).json()["items"][0]
    assert saved["id"] == row["id"] and saved["is_enabled"] and saved["click_count"] == 1
    enable(client)
    assert len(client.get(PUBLIC_PATH).json()["items"]) == 1


def test_motion_settings_are_independent_partial_updates_and_survive_toggles(setup):
    client, _ = setup
    row = create(client)
    url = ADMIN_PATH + "/settings"
    patch = {"interval_ms": 3500, "transition_ms": 0, "shrink_delay_ms": 0,
             "shrink_duration_ms": 900, "settled_height": "tall"}
    assert client.patch(url, json={"motion": patch}).status_code == 401
    result = client.patch(url, headers=ADMIN, json={"autoplay": False, "motion": patch})
    assert result.json() == {"enabled": False, "autoplay": False, "motion": {**DEFAULT_MOTION, **patch}}
    client.patch(url, headers=ADMIN, json={"motion": {"shrink_enabled": False}})
    enable(client)
    public = client.get(PUBLIC_PATH).json()
    assert public["motion"] == {**patch, "shrink_enabled": False}
    assert public["enabled"] and not public["autoplay"]
    assert [item["id"] for item in public["items"]] == [row["id"]]
    assert client.get(ADMIN_PATH, headers=ADMIN).json()["motion"] == public["motion"]


@pytest.mark.parametrize("field,invalid", [
    ("interval_ms", 1999), ("interval_ms", 60001), ("transition_ms", 1501), ("transition_ms", -1),
    ("shrink_enabled", "yes"), ("shrink_delay_ms", -1), ("shrink_delay_ms", 30001),
    ("shrink_duration_ms", 0), ("shrink_duration_ms", 10001), ("settled_height", "8px"),
    ("interval_ms", 2000.5), ("transition_ms", True), ("unrelated", 10),
])
def test_invalid_motion_rejects_entire_patch(setup, field, invalid):
    client, _ = setup
    response = client.patch(ADMIN_PATH + "/settings", headers=ADMIN,
                            json={"enabled": True, "motion": {field: invalid}})
    assert response.status_code == 422
    assert client.get(PUBLIC_PATH).json() == {"enabled": False, "autoplay": True, "motion": DEFAULT_MOTION, "items": []}


def test_malformed_stored_motion_falls_back_without_hiding_banner(setup):
    client, db = setup
    create(client)
    enable(client)
    db.add(SystemSetting(key=MOTION_KEY, value='{"interval_ms":0}'))
    db.commit()
    public = client.get(PUBLIC_PATH).json()
    assert public["items"] and public["motion"] == DEFAULT_MOTION


def test_ad_toggle_only_filters_sponsors_and_keeps_original_placement(setup):
    client, db = setup
    sponsor = create(client, content_type="sponsor", sponsor_name="示例赞助商", link_url="https://example.com")
    news = create(client)
    old = AdSlot(placement="home_hero", title="原有赞助", link_url="https://example.com")
    db.add(old)
    db.commit()
    enable(client)
    client.patch("/api/v1/admin/settings", headers=ADMIN, json={"ad_slots_enabled": False})
    assert [x["id"] for x in client.get(PUBLIC_PATH).json()["items"]] == [news["id"]]
    assert client.post(f"{PUBLIC_PATH}/{sponsor['id']}/click").status_code == 404
    assert client.post(f"{PUBLIC_PATH}/{news['id']}/click").status_code == 200
    assert client.put(f"{ADMIN_PATH}/{old.id}", headers=ADMIN, json={"title": "不能覆盖"}).status_code == 404
    client.patch("/api/v1/admin/settings", headers=ADMIN, json={"ad_slots_enabled": True})
    assert client.get("/api/v1/ads?placement=home_hero").json()["items"][0]["id"] == old.id


def test_schedule_update_clear_and_invalid_update_are_atomic(setup):
    client, db = setup
    now = datetime.now(timezone.utc)
    row = create(client, starts_at=(now + timedelta(days=1)).isoformat())
    enable(client)
    assert not client.get(PUBLIC_PATH).json()["items"]
    values = {k: v for k, v in row.items() if k not in {"id", "sort_order", "click_count", "content_available"}}
    invalid = client.put(f"{ADMIN_PATH}/{row['id']}", headers=ADMIN, json={**values, "ends_at": now.isoformat()})
    assert invalid.status_code == 422
    assert db.get(AdSlot, row["id"]).ends_at is None
    saved = client.put(f"{ADMIN_PATH}/{row['id']}", headers=ADMIN, json={**values, "starts_at": None})
    assert saved.status_code == 200, saved.text
    assert len(client.get(PUBLIC_PATH).json()["items"]) == 1
    client.put(f"{ADMIN_PATH}/{row['id']}", headers=ADMIN, json={**values, "starts_at": None, "ends_at": (now - timedelta(seconds=1)).isoformat()})
    enable(client, False)
    enable(client)
    assert not client.get(PUBLIC_PATH).json()["items"]


def test_bound_content_unpublishing_and_deletion_hide_banner(setup):
    client, db = setup
    article = CommunitySkill(slug="new-article", title="站内文章", kind="article", is_visible=True)
    db.add(article)
    db.commit()
    row = create(client, content_id=article.id, link_url="https://example.com")
    enable(client)
    assert client.get(PUBLIC_PATH).json()["items"][0]["link_url"] == "/skills/new-article"
    article.is_visible = False
    db.commit()
    assert not client.get(PUBLIC_PATH).json()["items"]
    assert not client.get(ADMIN_PATH, headers=ADMIN).json()["items"][0]["content_available"]
    assert client.post(f"{PUBLIC_PATH}/{row['id']}/click").status_code == 404
    db.delete(article)
    db.commit()
    assert not client.get(PUBLIC_PATH).json()["items"]
    assert client.patch(f"{ADMIN_PATH}/{row['id']}", headers=ADMIN, json={"is_enabled": False}).status_code == 200


def test_content_picker_filters_before_pagination(setup):
    client, db = setup
    db.add_all([CommunitySkill(slug=f"draft-{i}", title="未公开文章", is_visible=False) for i in range(24)])
    db.add(CommunitySkill(slug="public-article", title="公开文章", is_visible=True))
    db.commit()
    response = client.get(ADMIN_PATH + "/contents?q=文章", headers=ADMIN)
    assert response.status_code == 200, response.text
    assert response.json()["total"] == 1
    assert [row["slug"] for row in response.json()["items"]] == ["public-article"]


@pytest.mark.parametrize("field,value", [
    ("title", "  "), ("title", "字" * 29), ("link_url", "javascript:alert(1)"),
    ("image_url", "//evil.example/image.png"), ("mobile_image_url", "https://127.0.0.1/image.png"),
    ("link_url", "/%5cevil.example"), ("theme", "custom-css"),
    ("video_url", "https://example.com/watch?id=1"), ("video_url", "javascript:alert(1).mp4"),
    ("video_url", "https://127.0.0.1/video.mp4"), ("video_url", "//evil.example/video.mp4"),
    ("video_url", "/article-media/../secret.mp4"), ("navigation_mode", "custom-script"),
    ("content_id", 2**31),
    ("logo_url", "javascript:alert(1)"), ("logo_url", "https://127.0.0.1/logo.svg"),
])
def test_banner_input_validation(setup, field, value):
    client, _ = setup
    response = client.post(ADMIN_PATH, headers=ADMIN, json={"title": "有效标题", field: value})
    assert response.status_code == 422


def test_enable_limit_order_and_stale_reorder(setup):
    client, _ = setup
    rows = [create(client, title=f"内容 {i}") for i in range(4)]
    draft = create(client, is_enabled=False)
    assert client.patch(f"{ADMIN_PATH}/{draft['id']}", headers=ADMIN, json={"is_enabled": True}).status_code == 422
    ids = [row["id"] for row in reversed(rows)] + [draft["id"]]
    assert client.post(ADMIN_PATH + "/order", headers=ADMIN, json={"ids": ids}).status_code == 200
    assert client.post(ADMIN_PATH + "/order", headers=ADMIN, json={"ids": ids[:-1]}).status_code == 409
    enable(client)
    assert [x["id"] for x in client.get(PUBLIC_PATH).json()["items"]] == ids[:4]
    assert client.patch(f"{ADMIN_PATH}/{rows[0]['id']}", headers=ADMIN, json={"is_enabled": False}).status_code == 200
    assert client.patch(f"{ADMIN_PATH}/{draft['id']}", headers=ADMIN, json={"is_enabled": True}).status_code == 200
    assert len(client.get(PUBLIC_PATH).json()["items"]) == 4


def test_legacy_columns_migrate_without_changing_sponsors():
    engine = create_engine("sqlite://")
    with engine.begin() as conn:
        conn.execute(text("CREATE TABLE ad_slots (id INTEGER PRIMARY KEY, placement TEXT, title TEXT)"))
        conn.execute(text("INSERT INTO ad_slots VALUES (1, 'home_hero', '原有赞助')"))
        ensure_home_banner_columns(conn)
        ensure_home_banner_columns(conn)
        row = conn.execute(text("SELECT * FROM ad_slots")).mappings().one()
        assert row["placement"] == "home_hero" and row["title"] == "原有赞助"
        assert row["content_type"] == "sponsor" and row["theme"] == "jade"
        assert row["mobile_image_url"] == "" and row["content_id"] is None
        assert row["video_url"] == "" and row["video_autoplay"] and row["navigation_mode"] == "radial"
        assert not row["image_only"]
        assert "published_at" in {x["name"] for x in inspect(conn).get_columns("ad_slots")}


@pytest.mark.parametrize("mode", ["radial", "expand", "fade", "direct", "new_tab"])
def test_video_and_navigation_configuration_roundtrip(setup, mode):
    client, _ = setup
    video = "https://example.com/preview.webm?version=2"
    row = create(client, video_url=video, video_autoplay=False, navigation_mode=mode,
                 image_url="/article-media/poster.webp")
    assert row["video_url"] == video and not row["video_autoplay"] and row["navigation_mode"] == mode
    enable(client)
    public = client.get(PUBLIC_PATH).json()["items"][0]
    assert public["video_url"] == video and not public["video_autoplay"] and public["navigation_mode"] == mode
    enable(client, False)
    assert not client.get(PUBLIC_PATH).json()["items"]
    assert client.get(ADMIN_PATH, headers=ADMIN).json()["items"][0]["video_url"] == video


def test_content_picker_includes_article_video_and_its_own_poster(setup):
    client, db = setup
    markdown = "![另一张图](/article-media/lead.png)\n\n[![播放影片](/article-media/movie.webp)](/article-media/movie.mp4)"
    db.add_all([
        CommunitySkill(slug="video", title="视频文章", content_markdown=markdown, kind="article", is_visible=True),
        CommunitySkill(slug="text", title="普通文章", content_markdown="[下载](/article-media/file.mp4)", is_visible=True),
        CommunitySkill(slug="hidden-video", title="隐藏视频", content_markdown=markdown, is_visible=False),
    ])
    db.commit()
    response = client.get(ADMIN_PATH + "/contents", headers=ADMIN)
    assert response.status_code == 200, response.text
    rows = {row["slug"]: row for row in response.json()["items"]}
    assert rows["video"]["video_url"] == "/article-media/movie.mp4"
    assert rows["video"]["video_poster_url"] == "/article-media/movie.webp"
    assert rows["text"]["video_url"] == "" and "hidden-video" not in rows


def test_untrusted_stored_media_falls_back_to_poster(setup):
    client, db = setup
    row = create(client, image_url="/article-media/poster.webp")
    slot = db.get(AdSlot, row["id"])
    slot.video_url = "javascript:bad.mp4"
    slot.navigation_mode = "unknown"
    db.commit()
    enable(client)
    public = client.get(PUBLIC_PATH).json()["items"][0]
    assert public["video_url"] == "" and public["image_url"] == "/article-media/poster.webp"
    assert public["navigation_mode"] == "direct"


def test_image_only_banner_keeps_video_configuration_private_and_retains_it_when_disabled(setup):
    client, _ = setup
    row = create(client, image_only=True, image_url="/article-media/poster.webp",
                 mobile_image_url="/article-media/mobile.png", video_url="/article-media/movie.mp4")
    assert row["image_only"] and row["video_url"] == "/article-media/movie.mp4"
    enable(client)
    public = client.get(PUBLIC_PATH).json()["items"][0]
    assert public["image_only"] and public["video_url"] == ""
    assert public["image_url"] == "/article-media/poster.webp"
    enable(client, False)
    assert not client.get(PUBLIC_PATH).json()["items"]
    stored = client.get(ADMIN_PATH, headers=ADMIN).json()["items"][0]
    assert stored["image_only"] and stored["video_url"] == row["video_url"]


def test_image_only_banner_requires_an_image_to_publish_but_allows_a_draft(setup):
    client, _ = setup
    draft = create(client, image_only=True, is_enabled=False)
    assert client.patch(f"{ADMIN_PATH}/{draft['id']}", headers=ADMIN, json={"is_enabled": True}).status_code == 422
    response = client.post(ADMIN_PATH, headers=ADMIN, json={"title": "海报", "link_url": "/skills", "image_only": True, "is_enabled": True})
    assert response.status_code == 422
    create(client, image_only=True, mobile_image_url="/article-media/mobile.png")
    enable(client)
    assert client.get(PUBLIC_PATH).json()["items"][0]["image_only"]


@pytest.fixture
def launch_case(setup, monkeypatch):
    client, db = setup
    root = Path(__file__).resolve().parents[3]
    spec = importlib.util.spec_from_file_location("banner_launch", root / "scripts" / "configure_home_banner_launch.py")
    launch = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(launch)
    config = json.loads((root / "config" / "homepage-banner-launch.json").read_text(encoding="utf-8"))
    monkeypatch.setenv("ADMIN_API_KEY", ADMIN["X-Admin-Key"])
    link = "https://ai.sglbl.cn/sign-up?utm_source=live&aff=preserved&extra=1"
    db.add(AdSlot(id=23, placement="relay_hub", title="Existing sponsor", sponsor_name="SglblAPI", link_url=link))
    for position, entry in enumerate(config["items"]):
        if entry.get("content_slug"):
            db.add(CommunitySkill(id=163 + position, slug=entry["content_slug"], title=entry["title"], is_visible=True,
                                  content_markdown=entry.get("video_url", "") + " " + entry["image_url"]))
    db.commit()

    def opener(request, timeout):
        parts = urlsplit(request.full_url)
        response = client.request(request.get_method(), parts.path + ("?" + parts.query if parts.query else ""),
                                  content=request.data, headers=dict(request.header_items()))
        response.raise_for_status()
        return io.BytesIO(response.content)

    return client, db, launch, config, opener, link


@pytest.mark.parametrize("ads_enabled", [True, False])
def test_launch_script_uses_live_affiliate_link_and_is_repeatable(launch_case, ads_enabled):
    client, db, launch, config, opener, link = launch_case
    client.patch("/api/v1/admin/settings", headers=ADMIN, json={"ad_slots_enabled": ads_enabled})

    plan = launch.configure(config, opener=opener)
    assert plan["changed"] and plan["items"][1]["link_url"] == link
    assert client.get(ADMIN_PATH, headers=ADMIN).json()["items"] == []
    applied = launch.configure(config, apply=True, opener=opener)
    live = client.get(PUBLIC_PATH).json()
    assert [item["id"] for item in live["items"]] == (applied["ids"] if ads_enabled else [applied["ids"][0], applied["ids"][2]])
    assert live["items"][0]["video_url"] == config["items"][0]["video_url"]
    stored = client.get(ADMIN_PATH, headers=ADMIN).json()["items"]
    assert stored[1]["image_only"] and stored[1]["navigation_mode"] == "new_tab"
    assert stored[1]["link_url"] == link
    assert stored[1]["logo_url"] == "/sponsors/sglbl.svg"
    if ads_enabled:
        assert live["items"][1]["logo_url"] == "/sponsors/sglbl.svg"
    assert live["items"][-1]["link_url"].endswith(config["items"][2]["content_slug"])
    assert client.post(f"{PUBLIC_PATH}/{applied['ids'][0]}/click").status_code == 200
    assert not launch.configure(config, apply=True, opener=opener)["changed"]
    assert client.get(ADMIN_PATH, headers=ADMIN).json()["items"][0]["click_count"] == 1
    db.add(AdSlot(placement="home_banner", title="Unrelated draft", content_type="news", is_enabled=False, content_id=999))
    db.commit()
    with pytest.raises(ValueError, match="Unexpected"):
        launch.configure(config, apply=True, opener=opener)
    assert client.get(PUBLIC_PATH).json()["enabled"]


@pytest.mark.parametrize("failure", ["enable_response", "public_read"])
def test_launch_verification_failure_closes_master_switch(launch_case, failure):
    client, _, launch, config, opener, _ = launch_case

    def failing_opener(request, timeout):
        response = opener(request, timeout)
        path = urlsplit(request.full_url).path
        enabling = path == ADMIN_PATH + "/settings" and request.data and json.loads(request.data).get("enabled") is True
        if (failure == "enable_response" and enabling) or (failure == "public_read" and path == PUBLIC_PATH):
            raise OSError("Simulated response timeout after the server processed the request")
        return response

    with pytest.raises(OSError, match="Simulated"):
        launch.configure(config, apply=True, opener=failing_opener)
    saved = client.get(ADMIN_PATH, headers=ADMIN).json()
    assert not saved["enabled"] and len(saved["items"]) == 3


@pytest.mark.parametrize("master_enabled", [True, False])
def test_ai_services_banner_appends_once_and_preserves_existing_configuration(setup, monkeypatch, master_enabled):
    client, _ = setup
    root = Path(__file__).resolve().parents[3]
    spec = importlib.util.spec_from_file_location("configure_ai_services_banner", root / "scripts" / "configure_ai_services_banner.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setenv("ADMIN_API_KEY", ADMIN["X-Admin-Key"])
    target = json.loads((root / "config" / "homepage-ai-services-banner.json").read_text(encoding="utf-8"))
    originals = [create(client, title=f"原有内容 {i}") for i in range(3)]
    enable(client, master_enabled)

    def opener(request, timeout):
        response = client.request(request.get_method(), urlsplit(request.full_url).path,
                                  content=request.data, headers=dict(request.header_items()))
        response.raise_for_status()
        return io.BytesIO(response.content)

    assert module.configure(target, opener=opener)["changed"]
    assert len(client.get(ADMIN_PATH, headers=ADMIN).json()["items"]) == 3
    applied = module.configure(target, apply=True, opener=opener)
    saved = client.get(ADMIN_PATH, headers=ADMIN).json()
    assert saved["enabled"] is master_enabled
    assert saved["items"][:3] == originals
    assert saved["items"][3]["id"] == applied["id"]
    assert saved["items"][3]["image_only"] and saved["items"][3]["link_url"] == "/relays"
    assert not module.configure(target, apply=True, opener=opener)["changed"]
    with pytest.raises(ValueError, match="differs"):
        module.configure({**target, "title": "另一条推荐"}, apply=True, opener=opener)
    assert len(client.get(ADMIN_PATH, headers=ADMIN).json()["items"]) == 4
