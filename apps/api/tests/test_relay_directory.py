from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.database import Base, get_db
from app.main import app
from app.models import RelayPelicanResult, RelayProbeResult, RelayStation, SystemSetting
from app.services.promo import list_enabled_relay_stations


@pytest.fixture
def directory_db():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    with sessionmaker(bind=engine, expire_on_commit=False)() as db:
        def override():
            yield db
        app.dependency_overrides[get_db] = override
        try:
            yield db, TestClient(app)
        finally:
            app.dependency_overrides.clear()
    engine.dispose()


def station(db, **values):
    row = RelayStation(name="Public relay", url="https://relay.example.com", monitor_revision=2,
                       probe_model="test-model", **values)
    db.add(row)
    db.flush()
    return row


def test_batch_directory_queries_stay_bounded_and_keep_revision_windows(directory_db):
    db, _ = directory_db
    now = datetime.now(timezone.utc)
    rows = [station(db, monitor_enabled=True) for _ in range(18)]
    for row in rows:
        for revision, status, days in [(2, "healthy", 0), (2, "timeout", 1), (2, "credential_error", 2), (1, "timeout", 0), (2, "timeout", 8)]:
            db.add(RelayProbeResult(station_id=row.id, revision=revision, status=status,
                                    checked_at=now - timedelta(days=days, minutes=1), latency_ms=120))
        for revision, days in [(2, 0), (1, 0), (2, 8)]:
            db.add(RelayPelicanResult(station_id=row.id, revision=revision, status="healthy", latency_ms=120,
                                      checked_at=now - timedelta(days=days, minutes=1), response_html="<svg>private body</svg>"))
    old = station(db, monitor_enabled=True)
    db.add(RelayProbeResult(station_id=old.id, revision=2, status="healthy", latency_ms=120, checked_at=now - timedelta(days=9)))
    disabled_monitor = station(db, monitor_enabled=False)
    db.commit()
    queries = []
    def record(_conn, _cursor, statement, _params, _context, _many):
        queries.append(statement)
    event.listen(db.bind, "before_cursor_execute", record)
    try:
        data = {item.id: item for item in list_enabled_relay_stations(db)}
    finally:
        event.remove(db.bind, "before_cursor_execute", record)
    assert len(queries) == 5  # stations, weekly probes, old latest, two artwork metadata queries
    for row in rows:
        health = data[row.id].health
        assert health.status == "healthy"
        assert health.sample_count_7d == 2 and health.diagnostic_count_7d == 1
        assert health.availability_7d == 50
        assert len(health.recent_samples) == 3
        assert health.pelican_sample_count == 1
        assert "private body" not in health.model_dump_json()
    assert data[old.id].health.status == "stale"
    assert data[old.id].health.recent_samples == []
    assert data[disabled_monitor.id].health.status == "disabled"


def test_summary_defers_models_but_preserves_counts_groups_and_full_endpoint(directory_db):
    db, client = directory_db
    catalog = {"status": "ok", "models": [{"id": "claude-test", "name": "Claude Test"}],
               "group_catalog": {"groups": [{"id": "default", "name": "默认", "ratio": 1, "models": ["claude-test"]}]}}
    row = station(db, model_catalog=catalog, monitor_enabled=False, contact_email="private@example.com",
                  base_url="https://secret-probe.example.com", encrypted_api_key="private-secret")
    db.commit()
    full = client.get("/api/v1/relays").json()["items"][0]
    summary = client.get("/api/v1/relays?summary=true").json()["items"][0]
    assert full["model_catalog"]["models"][0]["id"] == "claude-test"
    assert full["models_deferred"] is False
    assert summary["models_deferred"] is True and summary["model_count"] == 1
    assert summary["model_catalog"]["models"] == []
    assert summary["model_catalog"]["group_catalog"] == full["model_catalog"]["group_catalog"]
    detail = client.get(f"/api/v1/relays/{row.id}/models")
    assert detail.status_code == 200
    assert detail.json() == full["model_catalog"]
    assert detail.headers["cache-control"] == "no-store"
    assert "private" not in detail.text and "secret-probe" not in detail.text
    assert db.get(RelayStation, row.id).model_catalog == catalog


@pytest.mark.parametrize("change", ["disabled", "pending", "rejected", "hub_off"])
def test_deferred_models_recheck_visibility(directory_db, change):
    db, client = directory_db
    row = station(db)
    db.commit()
    assert client.get(f"/api/v1/relays/{row.id}/models").status_code == 200
    if change == "disabled":
        row.is_enabled = False
    elif change == "hub_off":
        db.add(SystemSetting(key="relay_hub_enabled", value="false"))
    else:
        row.review_status = change
    db.commit()
    assert client.get(f"/api/v1/relays/{row.id}/models").status_code == 404
    assert client.get("/api/v1/relays/9223372036854775808/models").status_code == 404
