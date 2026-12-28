import asyncio
from datetime import datetime, timedelta, timezone
import io
import json
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.config import get_settings
from app.database import Base, get_db
from app.main import app
from app.models import AdSlot, RelayStation, SystemSetting
from app.services import relay_snapshot as service


@pytest.fixture
def snapshot_db(tmp_path, monkeypatch):
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    monkeypatch.setattr(get_settings(), "relay_snapshot_dir", str(tmp_path))
    monkeypatch.setattr(get_settings(), "admin_api_key", "snapshot-test-admin")
    service._changed.clear()
    with factory() as db:
        app.dependency_overrides[get_db] = lambda: db
        try:
            yield db, factory, tmp_path
        finally:
            app.dependency_overrides.clear()
            service._changed.clear()
    engine.dispose()


def test_public_snapshot_uses_whitelist_and_preserves_manual_groups(snapshot_db):
    db, factory, _ = snapshot_db
    group = {"id": "default", "name": "Default", "ratio": 1.5, "models": ["claude-test"]}
    catalog = {"status": "ok", "models": [{"id": "claude-test", "name": "Test"}],
               "group_catalog": {"groups": [group]}}
    station = RelayStation(name="Visible", url="https://relay.example.com", model_catalog=catalog,
                           groups=[group], base_url="https://private-probe.example.com", encrypted_api_key="secret-key",
                           contact_email="private@example.com", submission_note="private-note")
    db.add_all([station, RelayStation(name="Disabled", is_enabled=False), RelayStation(name="Pending", review_status="pending"),
                RelayStation(name="Rejected", review_status="rejected")])
    now = datetime.now(timezone.utc)
    db.add_all([AdSlot(title="Live", placement="relay_hub", link_url="https://relay.example.com/?ref=keep"),
                AdSlot(title="Expired", placement="relay_hub", ends_at=now - timedelta(days=1)),
                AdSlot(title="Future", placement="relay_hub", starts_at=now + timedelta(days=1)),
                AdSlot(title="Elsewhere", placement="catalog_top")])
    db.commit()
    snapshot = service.publish_relay_snapshot(factory)
    assert [row.name for row in snapshot.relays.items] == ["Visible"]
    row = snapshot.relays.items[0]
    assert row.models_deferred and row.model_count == 1
    assert row.model_catalog.models == []
    assert row.model_catalog.group_catalog.groups[0].models is None
    assert row.groups[0].models == ["claude-test"]
    assert [ad.title for ad in snapshot.sponsors.items] == ["Live"]
    assert snapshot.sponsors.items[0].link_url.endswith("?ref=keep")
    assert "private" not in snapshot.model_dump_json() and "secret-key" not in snapshot.model_dump_json()
    db.expire_all()
    assert station.model_catalog == catalog and station.groups == [group]

    db.add_all([SystemSetting(key="relay_hub_enabled", value="false"), SystemSetting(key="ad_slots_enabled", value="false"),
                SystemSetting(key="advertise_enabled", value="true")])
    db.commit()
    closed = service.publish_relay_snapshot(factory)
    assert not closed.relays.enabled and closed.relays.items == []
    assert not closed.sponsors.enabled and closed.sponsors.items == []
    assert closed.advertise_enabled
    assert closed.revision != snapshot.revision


def test_atomic_publication_preserves_revision_and_last_complete_file(snapshot_db, monkeypatch):
    db, factory, directory = snapshot_db
    row = RelayStation(name="Original")
    db.add(row)
    db.commit()
    first = service.publish_relay_snapshot(factory)
    second = service.publish_relay_snapshot(factory)
    assert second.revision == first.revision
    assert second.generated_at >= first.generated_at
    file = directory / "directory.json"
    previous = file.read_bytes()
    row.is_enabled = False
    db.commit()
    with monkeypatch.context() as patch:
        def fail_replace(*_):
            raise OSError("disk failure")
        patch.setattr(service.os, "replace", fail_replace)
        with pytest.raises(OSError):
            service.publish_relay_snapshot(factory)
    assert file.read_bytes() == previous
    assert list(directory.glob(".relays-*.tmp")) == []
    latest = service.publish_relay_snapshot(factory)
    assert latest.revision != first.revision and latest.relays.total == 0
    with monkeypatch.context() as patch:
        patch.setattr(service, "MAX_SNAPSHOT_BYTES", 10)
        with pytest.raises(ValueError, match="size limit"):
            service.publish_relay_snapshot(factory)
    assert json.loads(file.read_bytes())["revision"] == latest.revision


def test_only_successful_admin_changes_wake_publisher(snapshot_db):
    db, _, _ = snapshot_db
    station = RelayStation(name="Original")
    ad = AdSlot(title="Sponsor", placement="relay_hub")
    db.add_all([station, ad])
    db.commit()
    client = TestClient(app)
    headers = {"X-Admin-Key": "snapshot-test-admin"}
    assert client.patch("/api/v1/admin/relays/999999", headers=headers, json={"is_enabled": False}).status_code == 404
    assert not service._changed.is_set()
    response = client.patch(f"/api/v1/admin/relays/{station.id}", headers=headers, json={"is_enabled": False})
    assert response.status_code == 200, response.text
    assert service._changed.is_set()
    service._changed.clear()
    assert client.patch(f"/api/v1/admin/relays/{station.id}", headers=headers, json={"url": "javascript:bad"}).status_code == 422
    assert not service._changed.is_set()
    assert client.patch(f"/api/v1/admin/ads/{ad.id}", headers=headers, json={"placement": "catalog_top"}).status_code == 200
    assert service._changed.is_set(), "moving an ad away must clear the old placement"
    service._changed.clear()
    assert client.patch("/api/v1/admin/settings", headers=headers, json={"relay_hub_enabled": False}).status_code == 200
    assert service._changed.is_set()


@pytest.mark.parametrize("revision", ["current", "old"])
def test_warmup_authenticates_and_checks_the_rendered_revision(monkeypatch, revision):
    monkeypatch.setattr(get_settings(), "content_revalidate_key", "x" * 32)
    monkeypatch.setattr(get_settings(), "content_web_url", "http://web:3000")
    calls = []
    def opener(request, timeout):
        calls.append(request)
        body = b'{"ok":true}' if request.get_method() == "POST" else f'<meta name="relay-snapshot-revision" content="{revision}">'.encode()
        response = io.BytesIO(body)
        response.status = 200
        return response
    if revision == "current":
        service.warm_relay_page("current", opener=opener)
    else:
        with pytest.raises(ValueError, match="older snapshot"):
            service.warm_relay_page("current", opener=opener)
    assert [request.full_url for request in calls] == ["http://web:3000/api/content/relays", "http://web:3000/relays"]
    assert calls[0].get_header("X-content-key") == "x" * 32
    assert calls[1].get_header("X-content-key") is None


def test_loop_retains_edits_during_build_and_retries_failed_warmup(snapshot_db, monkeypatch):
    ticks = 0
    builds = []
    warmed = []
    monkeypatch.setattr(service.time, "monotonic", lambda: ticks * 11)
    def publish(_):
        builds.append(len(builds))
        if len(builds) == 1:
            service.request_relay_snapshot()
        return SimpleNamespace(revision=str(len(builds)))
    def warm(revision):
        warmed.append(revision)
        if len(warmed) < 3:
            raise OSError("web temporarily unavailable")
    async def sleep(_):
        nonlocal ticks
        ticks += 1
        if ticks == 3:
            raise asyncio.CancelledError
    monkeypatch.setattr(service, "publish_relay_snapshot", publish)
    monkeypatch.setattr(service, "warm_relay_page", warm)
    monkeypatch.setattr(service.asyncio, "sleep", sleep)
    with pytest.raises(asyncio.CancelledError):
        asyncio.run(service.relay_snapshot_loop(None))
    assert len(builds) == 2, "edits committed while building must survive the event clear"
    assert warmed == ["1", "2", "2"]
