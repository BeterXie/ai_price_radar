import json
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from app.core.config import get_settings
from app.database import Base, get_db
from app.main import app
from app.models import RelayPelicanResult, RelayStation, SystemSetting
from app.security import require_admin
from app.services.relay_monitor import configure_relay, relay_health
from app.services.relay_pelican import (
    PELICAN_CONCURRENCY,
    PELICAN_INTERVAL,
    PELICAN_MAX_KEEP_PER_STATION,
    PELICAN_MAX_STREAM_BYTES,
    PELICAN_MAX_TASK_SECONDS,
    PELICAN_REQUEST_TIMEOUT,
    PelicanMeasurement,
    _measure_pelican,
    claim_pelican_probe,
    probe_pelican_relay,
    run_due_pelican_probes,
)

KEY = "sk-pelican-test-secret-12345"
SAMPLE_HTML = "<!doctype html><html><body><svg viewBox='0 0 400 300'><circle cx='200' cy='150' r='40'/></svg></body></html>"


class FakeStreamClient:
    def __init__(self, *, status=200, chunks=None, body=None, content_type="text/event-stream", error=None):
        self.status = status
        self.chunks = chunks
        self.body = body
        self.content_type = content_type
        self.error = error
        self.calls = []

    def post_json(self, url, payload, *, headers=None, accept=None, on_chunk=None):
        self.calls.append((url, payload, headers))
        if self.error is not None:
            raise self.error
        if self.chunks is not None:
            raw = b""
            for chunk in self.chunks:
                raw += chunk
                if on_chunk:
                    on_chunk(chunk)
            return SimpleNamespace(status_code=self.status, headers={"content-type": self.content_type}, body=raw, connect_latency_ms=25)
        raw = json.dumps(self.body).encode() if isinstance(self.body, dict) else (self.body or b"")
        return SimpleNamespace(status_code=self.status, headers={"content-type": self.content_type}, body=raw, connect_latency_ms=25)


@pytest.fixture
def pelican_api(tmp_path, monkeypatch):
    monkeypatch.setenv("APP_CREDENTIAL_ENCRYPTION_KEY", Fernet.generate_key().decode())
    engine = create_engine(f"sqlite:///{tmp_path / 'pelican.db'}", connect_args={"check_same_thread": False})
    Base.metadata.create_all(bind=engine)
    factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    def db_dep():
        with factory() as db:
            yield db

    app.dependency_overrides[get_db] = db_dep
    app.dependency_overrides[require_admin] = lambda: True
    monkeypatch.setattr(get_settings(), "admin_api_key", "pelican-admin-test")
    try:
        yield TestClient(app), factory
    finally:
        app.dependency_overrides.clear()
        engine.dispose()


def _make_station(db, *, name="Pelican Relay", protocol="openai", model="gpt-6-astra"):
    station = RelayStation(
        name=name, url="https://relay.example.com", base_url="https://api.example.com/v1",
        probe_protocol=protocol, probe_model=model, monitor_enabled=True, is_enabled=True, review_status="approved",
    )
    configure_relay(db, station, {}, SecretStr(KEY))
    db.add(station)
    db.commit()
    db.refresh(station)
    return station


def test_pelican_openai_sse_captures_html_omits_cache_key_and_exposes_json_endpoint(pelican_api):
    client, factory = pelican_api
    chunks = [
        b'data: {"choices":[{"delta":{"content":"```html\\n<!doctype html><html><body>"}}]}\n\n',
        b'data: {"choices":[{"delta":{"content":"<svg viewBox=\\"0 0 200 150\\"><circle r=\\"20\\"/></svg></body></html>\\n```"}}]}\n\n',
        b"data: [DONE]\n\n",
    ]
    fake = FakeStreamClient(chunks=chunks)
    with factory() as db:
        station = _make_station(db)
        res = probe_pelican_relay(db, station, client=fake)
        assert res is not None and res.status == "healthy" and res.error_code is None
        assert res.response_html.startswith("<!doctype html>")
        assert res.first_token_ms is not None
        # Must not send sticky prompt_cache_key on Pelican drawings
        assert "prompt_cache_key" not in fake.calls[0][1]
        assert fake.calls[0][1]["max_tokens"] == 16384
        station_id, artwork_id = station.id, res.id

    # Public list returns lightweight summaries without response_html
    list_resp = client.get("/api/v1/relays")
    assert list_resp.status_code == 200
    item = list_resp.json()["items"][0]
    assert item["health"]["pelican_sample_count"] == 1
    assert len(item["health"]["pelican_artworks"]) == 1
    assert "response_html" not in item["health"]["pelican_artworks"][0]

    # Detail endpoint returns JSON with strict no-store + sandbox/nosniff headers
    art_resp = client.get(f"/api/v1/relays/{station_id}/pelican/{artwork_id}")
    assert art_resp.status_code == 200
    assert art_resp.headers["content-type"].startswith("application/json")
    assert art_resp.headers["cache-control"] == "no-store"
    assert art_resp.headers["x-content-type-options"] == "nosniff"
    assert "sandbox" in art_resp.headers["content-security-policy"]
    assert "<svg" in art_resp.json()["response_html"]


@pytest.mark.parametrize(("protocol", "model", "expected_max_tokens", "chunks"), [
    (
        "openai",
        "deepseek-chat",
        8192,
        [b'data: {"choices":[{"delta":{"content":"<svg><rect/></svg>"}}]}\n\n', b"data: [DONE]\n\n"],
    ),
    (
        "anthropic",
        "claude-3-5-haiku-20241022",
        8192,
        [
            b'data: {"type":"content_block_delta","delta":{"type":"text_delta","text":"<svg><circle/></svg>"}}\n\n',
            b'data: {"type":"message_stop"}\n\n',
        ],
    ),
    (
        "gemini",
        "gemini-2.5-pro",
        16384,
        [b'data: {"candidates":[{"content":{"parts":[{"text":"<!doctype html><html><body><svg><circle r=\\"5\\"/></svg></body></html>"}]},"finishReason":"STOP"}]}\n\n'],
    ),
])
def test_pelican_supports_all_three_protocols_and_safe_max_tokens(pelican_api, protocol, model, expected_max_tokens, chunks):
    _, factory = pelican_api
    fake = FakeStreamClient(chunks=chunks)
    with factory() as db:
        station = _make_station(db, protocol=protocol, model=model)
        res = probe_pelican_relay(db, station, client=fake)
        assert res is not None and res.status == "healthy" and "<svg" in res.response_html
        payload = fake.calls[0][1]
        sent_max = payload["generationConfig"]["maxOutputTokens"] if protocol == "gemini" else payload["max_tokens"]
        assert sent_max == expected_max_tokens


@pytest.mark.parametrize(("fake_kwargs", "expected_status", "expected_error"), [
    ({"status": 404, "body": {"error": "not found"}, "content_type": "application/json"}, "config_error", "config_error"),
    ({"status": 429, "body": {"error": "slow"}, "content_type": "application/json"}, "rate_limited", "rate_limited"),
    ({"status": 502, "body": b"bad gateway", "content_type": "text/plain"}, "unhealthy", "http_502"),
    ({"error": TimeoutError()}, "timeout", "timeout"),
    ({"error": ValueError("source response exceeds size limit")}, "invalid_response", "too_large"),
    ({"error": ValueError("source hostname resolved to a non-public address")}, "connection_error", "connection_error"),
    ({"status": 200, "body": {"choices": [{"message": {"content": "I cannot draw that"}}]}, "content_type": "application/json"}, "invalid_response", "no_html"),
    ({"status": 200, "body": {"choices": [{"message": {"content": SAMPLE_HTML}, "finish_reason": "length"}]}, "content_type": "application/json"}, "invalid_response", "max_tokens"),
])
def test_pelican_failure_modes_never_expose_broken_artworks(pelican_api, fake_kwargs, expected_status, expected_error):
    client, factory = pelican_api
    fake = FakeStreamClient(**fake_kwargs)
    with factory() as db:
        station = _make_station(db)
        res = probe_pelican_relay(db, station, client=fake)
        assert res is not None and res.status == expected_status and res.error_code == expected_error
        assert res.response_html == ""
        station_id, failed_id = station.id, res.id
        health = relay_health(db, station)
        assert health.pelican_sample_count == 0 and health.pelican_artworks == []
        assert health.pelican_latest_status == expected_status
        assert health.pelican_latest_error == expected_error

    assert client.get(f"/api/v1/relays/{station_id}/pelican/{failed_id}").status_code == 404


def test_pelican_prunes_to_window_and_isolates_revisions_and_stations(pelican_api):
    client, factory = pelican_api
    fake = FakeStreamClient(body={"choices": [{"message": {"content": SAMPLE_HTML}}]}, content_type="application/json")
    with factory() as db:
        s1 = _make_station(db, name="S1")
        s2 = _make_station(db, name="S2")
        ids = []
        for _ in range(PELICAN_MAX_KEEP_PER_STATION + 3):
            res = probe_pelican_relay(db, s1, client=fake)
            ids.append(res.id)
        remaining = list(db.scalars(select(RelayPelicanResult.id).where(RelayPelicanResult.station_id == s1.id)))
        assert len(remaining) == PELICAN_MAX_KEEP_PER_STATION
        assert ids[0] not in remaining and ids[-1] in remaining
        s1_id, s2_id, latest_id, pruned_id = s1.id, s2.id, ids[-1], ids[0]

    # Pruned or cross-station IDs must 404
    assert client.get(f"/api/v1/relays/{s1_id}/pelican/{pruned_id}").status_code == 404
    assert client.get(f"/api/v1/relays/{s2_id}/pelican/{latest_id}").status_code == 404
    assert client.get(f"/api/v1/relays/{s1_id}/pelican/{latest_id}").status_code == 200

    # Changing model bumps revision, resets next_pelican_at, and hides prior revision artworks
    with factory() as db:
        s1 = db.get(RelayStation, s1_id)
        s1.next_pelican_at = datetime.now(timezone.utc) + PELICAN_INTERVAL
        configure_relay(db, s1, {"probe_model": "gpt-6.2-astra"})
        db.commit()
        assert s1.next_pelican_at is None
        assert relay_health(db, s1).pelican_artworks == []
    assert client.get(f"/api/v1/relays/{s1_id}/pelican/{latest_id}").status_code == 404


def test_pelican_claim_enforces_hourly_schedule_and_60s_manual_cooldown(pelican_api, monkeypatch):
    client, factory = pelican_api
    fake = FakeStreamClient(body={"choices": [{"message": {"content": SAMPLE_HTML}}]}, content_type="application/json")
    with factory() as db:
        station = _make_station(db)
        sid = station.id
        # First scheduled claim succeeds, second immediate scheduled claim is rejected
        t1 = claim_pelican_probe(db, sid, manual=False)
        assert t1 is not None
        assert claim_pelican_probe(db, sid, manual=False) is None
        # Manual within 60s cooldown is also rejected
        assert claim_pelican_probe(db, sid, manual=True) is None
        # Backdate next_pelican_at by 65s: still blocked for scheduled (1h), allowed for manual!
        st = db.get(RelayStation, sid)
        st.next_pelican_at = datetime.now(timezone.utc) + PELICAN_INTERVAL - timedelta(seconds=65)
        db.commit()
        assert claim_pelican_probe(db, sid, manual=False) is None
        t2 = claim_pelican_probe(db, sid, manual=True)
        assert t2 is not None

    # Admin POST endpoint enforces cooldown and runs probe_pelican_relay
    monkeypatch.setattr("app.services.relay_pelican._measure_pelican", lambda station, key, client=None: probe_pelican_relay.__globals__["PelicanMeasurement"]("healthy", 500, 200, 120, SAMPLE_HTML, None))
    assert client.post(f"/api/v1/admin/relays/{sid}/pelican").status_code == 409
    with factory() as db:
        st = db.get(RelayStation, sid)
        st.next_pelican_at = None
        db.commit()
    resp = client.post(f"/api/v1/admin/relays/{sid}/pelican")
    assert resp.status_code == 200
    assert resp.json()["health"]["pelican_sample_count"] == 1


def test_public_pelican_endpoint_respects_relay_hub_toggle_and_station_enabled(pelican_api):
    client, factory = pelican_api
    fake = FakeStreamClient(body={"choices": [{"message": {"content": SAMPLE_HTML}}]}, content_type="application/json")
    with factory() as db:
        station = _make_station(db)
        res = probe_pelican_relay(db, station, client=fake)
        sid, aid = station.id, res.id

    assert client.get(f"/api/v1/relays/{sid}/pelican/{aid}").status_code == 200

    with factory() as db:
        db.add(SystemSetting(key="relay_hub_enabled", value="false"))
        db.commit()
    assert client.get(f"/api/v1/relays/{sid}/pelican/{aid}").status_code == 404

    # Admin endpoint can still inspect when hub is toggled off
    assert client.get(f"/api/v1/admin/relays/{sid}/pelican/{aid}").status_code == 200


def test_run_due_pelican_probes_runs_due_station_and_prunes_expired(pelican_api, monkeypatch):
    _, factory = pelican_api
    monkeypatch.setattr("app.services.relay_pelican._measure_pelican", lambda station, key, client=None: probe_pelican_relay.__globals__["PelicanMeasurement"]("healthy", 420, 200, 90, SAMPLE_HTML, None))
    with factory() as db:
        station = _make_station(db)
        sid = station.id
        db.add(RelayPelicanResult(
            station_id=sid, revision=station.monitor_revision,
            checked_at=datetime.now(timezone.utc) - timedelta(days=9),
            status="healthy", latency_ms=100, probe_model=station.probe_model,
            prompt="old", response_html=SAMPLE_HTML,
        ))
        db.commit()
    run_due_pelican_probes(factory)
    with factory() as db:
        rows = list(db.scalars(select(RelayPelicanResult).where(RelayPelicanResult.station_id == sid)))
        assert len(rows) == 1 and rows[0].prompt != "old"


@pytest.mark.parametrize("streaming", [True, False])
def test_pelican_rejects_responses_echoing_api_key(pelican_api, streaming):
    _, factory = pelican_api
    leaked = f"<!doctype html><html><body><svg><circle r='5'/></svg><!-- {KEY} --></body></html>"
    fake = (
        FakeStreamClient(chunks=[b"data: " + json.dumps({"choices": [{"delta": {"content": leaked}}]}).encode() + b"\n\n", b"data: [DONE]\n\n"])
        if streaming
        else FakeStreamClient(body={"choices": [{"message": {"content": leaked}}]}, content_type="application/json")
    )
    with factory() as db:
        station = _make_station(db)
        res = probe_pelican_relay(db, station, client=fake)
        assert res is not None and res.status == "invalid_response" and res.error_code == "credential_echo"
        assert res.response_html == ""


def test_delete_relay_station_clears_pelican_rows_without_sqlite_fk_cascade(pelican_api):
    client, factory = pelican_api
    fake = FakeStreamClient(body={"choices": [{"message": {"content": SAMPLE_HTML}}]}, content_type="application/json")
    with factory() as db:
        station = _make_station(db, name="Deleted Station")
        res = probe_pelican_relay(db, station, client=fake)
        sid, aid = station.id, res.id

    assert client.delete(f"/api/v1/admin/relays/{sid}").status_code == 204
    with factory() as db:
        assert list(db.scalars(select(RelayPelicanResult).where(RelayPelicanResult.station_id == sid))) == []
    assert client.get(f"/api/v1/relays/{sid}/pelican/{aid}").status_code == 404


def test_pelican_discards_result_when_station_reconfigured_mid_probe(pelican_api):
    _, factory = pelican_api
    with factory() as db:
        station = _make_station(db)
        sid = station.id
        target = claim_pelican_probe(db, sid, manual=False)
        assert target is not None

    class MutatingClient(FakeStreamClient):
        def post_json(self, url, payload, **kwargs):
            with factory() as other_db:
                s = other_db.get(RelayStation, sid)
                configure_relay(other_db, s, {"probe_model": "gpt-6.3-astra"})
                other_db.commit()
            return super().post_json(url, payload, **kwargs)

    fake = MutatingClient(body={"choices": [{"message": {"content": SAMPLE_HTML}}]}, content_type="application/json")
    with factory() as db:
        assert probe_pelican_relay(db, target, client=fake) is None
        assert list(db.scalars(select(RelayPelicanResult).where(RelayPelicanResult.station_id == sid))) == []


def test_run_due_pelican_probes_honors_stop_event(pelican_api, monkeypatch):
    import threading
    _, factory = pelican_api
    called = []
    monkeypatch.setattr("app.services.relay_pelican._measure_pelican", lambda *a, **kw: called.append(1))
    with factory() as db:
        _make_station(db)
    stop = threading.Event()
    stop.set()
    run_due_pelican_probes(factory, stop_event=stop)
    assert called == []


def test_pelican_default_client_uses_extended_stream_limits(pelican_api, monkeypatch):
    _, factory = pelican_api
    captured = {}

    class RecordingClient(FakeStreamClient):
        def __init__(self, **kwargs):
            captured.update(kwargs)
            super().__init__(
                chunks=[
                    b"data: " + json.dumps({"choices": [{"delta": {"content": SAMPLE_HTML}}]}).encode() + b"\n\n",
                    b"data: [DONE]\n\n",
                ]
            )

    monkeypatch.setattr("price_radar_http.PinnedHTTPSClient", RecordingClient)
    with factory() as db:
        station = _make_station(db, model="gpt-6.3-astra")
        measured = _measure_pelican(station, KEY)

    assert measured.status == "healthy"
    assert measured.response_html == SAMPLE_HTML
    assert captured["max_task_seconds"] == PELICAN_MAX_TASK_SECONDS == 480
    assert captured["request_timeout"] == PELICAN_REQUEST_TIMEOUT == 120
    assert captured["max_response_bytes"] == PELICAN_MAX_STREAM_BYTES == 8 * 1024 * 1024
    assert captured["max_task_bytes"] == PELICAN_MAX_STREAM_BYTES == 8 * 1024 * 1024
    assert PELICAN_CONCURRENCY == 4


def test_run_due_pelican_probes_runs_concurrently_and_isolates_failures(pelican_api, monkeypatch):
    import threading

    _, factory = pelican_api
    with factory() as db:
        s1 = _make_station(db, name="Parallel-1")
        s2 = _make_station(db, name="Parallel-2")
        s3 = _make_station(db, name="Parallel-3")
        s1_id, s2_id, s3_id = s1.id, s2.id, s3.id

    barrier = threading.Barrier(2, timeout=5)
    lock = threading.Lock()
    entered = []

    def fake_measure(station, key, *, client=None):
        with lock:
            entered.append(station.id)
            should_wait = len(entered) <= 2
        if should_wait:
            # Both workers must arrive concurrently; serial execution would time out.
            barrier.wait()
        if station.id == s2_id:
            raise OSError("simulated unexpected worker failure")
        return PelicanMeasurement("healthy", 420, 200, 90, SAMPLE_HTML, None)

    monkeypatch.setattr("app.services.relay_pelican._measure_pelican", fake_measure)
    run_due_pelican_probes(factory, max_workers=2)

    with factory() as db:
        rows = list(db.scalars(select(RelayPelicanResult).order_by(RelayPelicanResult.station_id)))
        assert [r.station_id for r in rows] == [s1_id, s3_id]
        assert all(r.status == "healthy" and r.response_html == SAMPLE_HTML for r in rows)


def test_run_due_pelican_probes_parallel_honors_stop_event(pelican_api, monkeypatch):
    import threading

    _, factory = pelican_api
    with factory() as db:
        for i in range(4):
            _make_station(db, name=f"Stop-{i}")

    stop = threading.Event()
    started = []
    lock = threading.Lock()

    def fake_measure(station, key, *, client=None):
        with lock:
            started.append(station.id)
        stop.set()
        return PelicanMeasurement("healthy", 100, 200, 50, SAMPLE_HTML, None)

    monkeypatch.setattr("app.services.relay_pelican._measure_pelican", fake_measure)
    run_due_pelican_probes(factory, stop_event=stop, max_workers=2)

    # At most the initial batch of 2 workers could start before stop_event halted remaining claims.
    assert 1 <= len(started) <= 2
