from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text, update
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.database import Base, get_db
from app.main import app
from app.models import RelayProbeResult, RelayStation, SystemSetting
from app.services.credential_crypto import encrypt_secret
from app.services.relay_benchmark import BENCHMARK_VERSION
from app.services.relay_history import build_relay_history, clear_relay_history_cache
from app.site_models import SiteRelay

KEY = "sk-history-secret-only"
BASE_URL = "https://private-probe.example.com/v1"


@pytest.fixture
def history_api():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    with engine.connect() as conn:
        conn.execute(text("PRAGMA foreign_keys=ON"))
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, expire_on_commit=False)

    def override_db():
        with factory() as db:
            yield db

    clear_relay_history_cache()
    app.dependency_overrides[get_db] = override_db
    try:
        yield TestClient(app), factory
    finally:
        app.dependency_overrides.clear()
        clear_relay_history_cache()
        engine.dispose()


def add_station(db, **values):
    station = RelayStation(**{
        "name": "History", "url": "https://relay.example.com", "base_url": BASE_URL,
        "encrypted_api_key": encrypt_secret(KEY), "probe_model": "probe-model", "probe_protocol": "openai",
        "is_enabled": True, "review_status": "approved", "monitor_enabled": True, "monitor_revision": 3,
        "contact_email": "owner@example.com", **values,
    })
    db.add(station)
    db.flush()
    return station


def add_probe(db, station, checked_at, status="healthy", *, revision=3, http_status=None, candy=None, version=BENCHMARK_VERSION, latency=1000, first=None):
    db.add(RelayProbeResult(
        station_id=station.id, revision=revision, checked_at=checked_at, status=status,
        http_status=http_status, latency_ms=latency, first_token_ms=first,
        benchmark_version=version, candy_verdict=candy or ("passed" if status == "healthy" else "inconclusive"),
        candy_answer="21" if (candy or "passed") == "passed" else "29",
    ))


NOW = datetime(2026, 12, 9, 4, 0, tzinfo=timezone.utc)  # 12:00 Asia/Shanghai


def test_consecutive_failures_form_outages_and_single_failure_is_not_an_incident(history_api):
    _, factory = history_api
    with factory() as db:
        station = add_station(db)
        start = NOW - timedelta(hours=12)
        sequence = [
            ("healthy", None), ("timeout", None), ("unhealthy", 502), ("credential_error", 401), ("unhealthy", 503),
            ("healthy", 200), ("connection_error", None), ("healthy", 200),
            ("unhealthy", 500), ("rate_limited", 429),
        ]
        for index, (status, code) in enumerate(sequence):
            add_probe(db, station, start + timedelta(hours=index), status, http_status=code)
        db.commit()
        history = build_relay_history(db, station, now=NOW)
    outages = [item for item in history.incidents if item.kind == "outage"]
    assert len(outages) == 2
    ongoing, resolved = outages
    assert ongoing.ongoing and ongoing.ended_at is None and ongoing.probe_count == 2
    assert ongoing.started_at == start + timedelta(hours=8)
    assert ongoing.last_failed_at == start + timedelta(hours=9)
    # The configuration diagnostic neither breaks nor extends the outage.
    assert not resolved.ongoing and resolved.probe_count == 3
    assert resolved.started_at == start + timedelta(hours=1)
    assert resolved.last_failed_at == start + timedelta(hours=4)
    assert resolved.ended_at == start + timedelta(hours=5)
    assert resolved.status == "unhealthy" and resolved.http_status_class == "5xx"
    assert all(item.started_at != start + timedelta(hours=6) for item in history.incidents)


def test_candy_degradation_skips_inconclusive_and_legacy_benchmarks(history_api):
    _, factory = history_api
    with factory() as db:
        station = add_station(db)
        start = NOW - timedelta(hours=10)
        rows = [
            ("passed", BENCHMARK_VERSION), ("failed", BENCHMARK_VERSION), ("inconclusive", BENCHMARK_VERSION),
            ("failed", "legacy-v0"), ("failed", BENCHMARK_VERSION), ("failed", BENCHMARK_VERSION),
            ("passed", BENCHMARK_VERSION), ("failed", BENCHMARK_VERSION), ("passed", BENCHMARK_VERSION),
        ]
        for index, (verdict, version) in enumerate(rows):
            add_probe(db, station, start + timedelta(hours=index), "healthy", candy=verdict, version=version)
        db.commit()
        history = build_relay_history(db, station, now=NOW)
    assert [item.kind for item in history.incidents] == ["candy_degradation"]
    incident = history.incidents[0]
    assert incident.probe_count == 3 and not incident.ongoing
    assert incident.started_at == start + timedelta(hours=1)
    assert incident.last_failed_at == start + timedelta(hours=5)
    assert incident.ended_at == start + timedelta(hours=6)
    assert incident.status is None and incident.http_status_class is None
    today = history.daily[-1]
    assert today.candy_passed_count == 3 and today.candy_failed_count == 4
    assert today.candy_pass_rate == 42.86


def test_ongoing_candy_degradation(history_api):
    _, factory = history_api
    with factory() as db:
        station = add_station(db)
        for index, verdict in enumerate(["passed", "failed", "failed"]):
            add_probe(db, station, NOW - timedelta(hours=3 - index), candy=verdict)
        db.commit()
        history = build_relay_history(db, station, now=NOW)
    assert len(history.incidents) == 1
    assert history.incidents[0].ongoing and history.incidents[0].ended_at is None


def test_daily_buckets_use_shanghai_days_and_keep_empty_days(history_api):
    _, factory = history_api
    with factory() as db:
        station = add_station(db)
        add_probe(db, station, datetime(2026, 12, 8, 17, 30, tzinfo=timezone.utc), latency=900, first=300)  # 12-09 01:30 CST
        add_probe(db, station, datetime(2026, 12, 8, 18, 30, tzinfo=timezone.utc), latency=1100, first=500)
        add_probe(db, station, datetime(2026, 12, 8, 19, 30, tzinfo=timezone.utc), "timeout")
        add_probe(db, station, datetime(2026, 12, 8, 20, 30, tzinfo=timezone.utc), "config_error", http_status=404)
        add_probe(db, station, datetime(2026, 12, 8, 15, 30, tzinfo=timezone.utc))  # 12-08 23:30 CST
        add_probe(db, station, datetime(2026, 11, 9, 15, 59, tzinfo=timezone.utc))  # 11-09 23:59 CST, outside
        add_probe(db, station, NOW + timedelta(minutes=5))  # future rows are ignored
        add_probe(db, station, NOW - timedelta(hours=1), "unhealthy", revision=2)
        db.commit()
        history = build_relay_history(db, station, now=NOW)
    assert history.days == 30 and len(history.daily) == 30
    assert history.daily[0].date == "2026-11-10" and history.daily[-1].date == "2026-12-09"
    assert history.window_start == datetime(2026, 11, 9, 16, 0, tzinfo=timezone.utc)
    today, yesterday = history.daily[-1], history.daily[-2]
    assert (today.sample_count, today.success_count, today.diagnostic_count) == (3, 2, 1)
    assert today.availability == 66.67
    assert today.latency_p50_ms == 1000 and today.first_token_p50_ms == 400
    assert (yesterday.sample_count, yesterday.availability) == (1, 100)
    empty = history.daily[0]
    assert empty.sample_count == 0 and empty.availability is None and empty.candy_pass_rate is None
    assert empty.latency_p50_ms is None and empty.first_token_p50_ms is None
    assert sum(day.sample_count + day.diagnostic_count for day in history.daily) == 5
    assert history.incidents == []


def test_public_history_contract_hides_secrets_and_follows_current_revision(history_api):
    client, factory = history_api
    now = datetime.now(timezone.utc)
    with factory() as db:
        station = add_station(db)
        for hours, status, revision in [(3, "timeout", 2), (2, "timeout", 2), (2, "healthy", 3), (1, "unhealthy", 3)]:
            add_probe(db, station, now - timedelta(hours=hours), status, revision=revision, http_status=502 if status == "unhealthy" else None)
        db.commit()
        station_id = station.id
    response = client.get(f"/api/v1/relays/{station_id}/history")
    assert response.status_code == 200
    body = response.json()
    assert body["probe_model"] == "probe-model" and body["timezone"] == "Asia/Shanghai"
    assert len(body["daily"]) == 30
    assert sum(day["sample_count"] for day in body["daily"]) == 2
    assert body["incidents"] == []  # revision 2 failures are not part of the current configuration
    raw = response.text
    for secret in (KEY, BASE_URL, "private-probe", "owner@example.com", "candy_answer", "encrypted"):
        assert secret not in raw
    assert set(body) == {"station_id", "probe_model", "probe_protocol", "timezone", "days", "window_start", "window_end", "daily", "incidents"}

    # A configuration change advances the revision and must not serve cached data.
    with factory() as db:
        db.execute(update(RelayStation).where(RelayStation.id == station_id).values(monitor_revision=2))
        db.commit()
    rolled_back = client.get(f"/api/v1/relays/{station_id}/history").json()
    assert sum(day["sample_count"] for day in rolled_back["daily"]) == 2
    assert [item["kind"] for item in rolled_back["incidents"]] == ["outage"]


@pytest.mark.parametrize("values", [
    {"review_status": "pending", "is_enabled": False},
    {"review_status": "rejected", "is_enabled": False},
    {"is_enabled": False},
    {"monitor_enabled": False},
])
def test_non_public_or_unmonitored_station_history_is_404(history_api, values):
    client, factory = history_api
    with factory() as db:
        station = add_station(db, **values)
        add_probe(db, station, datetime.now(timezone.utc) - timedelta(hours=1))
        db.commit()
        station_id = station.id
    assert client.get(f"/api/v1/relays/{station_id}/history").status_code == 404
    assert client.get("/api/v1/relays/999999/history").status_code == 404
    assert client.get("/api/v1/relays/0/history").status_code == 404
    assert client.get("/api/v1/relays/9223372036854775808/history").status_code == 404
    assert client.get("/api/v1/sites/aiprice/relays/9223372036854775808/history").status_code == 404


def test_history_respects_hub_switch_even_when_cached(history_api):
    client, factory = history_api
    with factory() as db:
        station_id = add_station(db).id
        db.commit()
    path = f"/api/v1/relays/{station_id}/history"
    assert client.get(path).status_code == 200
    with factory() as db:
        db.add(SystemSetting(key="relay_hub_enabled", value="false"))
        db.commit()
    assert client.get(path).status_code == 404
    with factory() as db:
        db.execute(update(SystemSetting).where(SystemSetting.key == "relay_hub_enabled").values(value="true"))
        db.execute(update(RelayStation).where(RelayStation.id == station_id).values(monitor_enabled=False))
        db.commit()
    assert client.get(path).status_code == 404


def test_brand_site_history_requires_site_publication(history_api):
    client, factory = history_api
    with factory() as db:
        station_id = add_station(db).id
        db.commit()
    path = f"/api/v1/sites/aiprice/relays/{station_id}/history"
    assert client.get(path).status_code == 404
    with factory() as db:
        db.add(SiteRelay(site_id="aiprice", station_id=station_id, is_enabled=True))
        db.commit()
    assert client.get(path).status_code == 200
    assert client.get(f"/api/v1/sites/pricememo/relays/{station_id}/history").status_code == 200
