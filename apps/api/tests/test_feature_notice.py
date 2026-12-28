import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.config import get_settings
from app.database import Base, get_db
from app.main import app

ADMIN = {"X-Admin-Key": "feature-notice-test-key"}
PUBLIC_PATH = "/api/v1/feature-notice"
ADMIN_PATH = "/api/v1/admin/feature-notice"


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr(get_settings(), "admin_api_key", ADMIN["X-Admin-Key"])
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    with sessionmaker(bind=engine)() as db:
        app.dependency_overrides[get_db] = lambda: db
        try:
            yield TestClient(app)
        finally:
            app.dependency_overrides.clear()
    engine.dispose()


def test_retired_message_is_disabled_and_admin_changes_require_auth(client):
    response = client.get(PUBLIC_PATH)
    assert response.status_code == 200 and response.headers["cache-control"] == "no-store"
    default = response.json()
    assert not default["enabled"] and default["revision"] == "skills_benchmark_v3753"
    assert len(default["highlights"]) == 2 and len(default["actions"]) == 2
    assert client.get(ADMIN_PATH).status_code == 401
    assert client.put(ADMIN_PATH, json={"enabled": False}).status_code == 401


def test_content_revisions_change_only_with_content_and_switch_preserves_draft(client):
    default = client.get(ADMIN_PATH, headers=ADMIN).json()
    payload = {k: v for k, v in default.items() if k != "revision"}
    unchanged = client.put(ADMIN_PATH, headers=ADMIN, json=payload).json()
    assert unchanged == default
    payload.update(title="AI 服务已更新", content="查看最新入口", enabled=True,
                   actions=[{"label": "查看 AI 服务", "url": "/relays"}])
    saved = client.put(ADMIN_PATH, headers=ADMIN, json=payload)
    assert saved.status_code == 200
    revision = saved.json()["revision"]
    assert revision != default["revision"]
    assert client.get(PUBLIC_PATH).json() == saved.json()
    for enabled in (False, True):
        changed = client.put(ADMIN_PATH, headers=ADMIN, json={**payload, "enabled": enabled})
        assert changed.status_code == 200 and changed.json()["revision"] == revision
        assert changed.json()["actions"] == payload["actions"]
    updated = client.put(ADMIN_PATH, headers=ADMIN, json={**payload, "content": "另一条正文"}).json()
    assert updated["revision"] != revision


@pytest.mark.parametrize("value", ["javascript:alert(1)", "//evil.example", "/%5cevil.example", "https://127.0.0.1/secret"])
def test_unsafe_links_are_rejected_without_changing_notice(client, value):
    before = client.get(PUBLIC_PATH).json()
    response = client.put(ADMIN_PATH, headers=ADMIN, json={"title": "通知", "actions": [{"label": "查看", "url": value}]})
    assert response.status_code == 422
    assert client.get(PUBLIC_PATH).json() == before


def test_enabled_message_requires_title_and_bounds_content(client):
    for payload in ({"enabled": True, "title": "  "}, {"title": "a" * 81},
                    {"highlights": [{"title": "要点"}] * 3}, {"actions": [{"label": "查看", "url": "/relays"}] * 3}):
        assert client.put(ADMIN_PATH, headers=ADMIN, json=payload).status_code == 422
