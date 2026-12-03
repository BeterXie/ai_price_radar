import json
from types import SimpleNamespace

import pytest

import sync_source


@pytest.mark.parametrize("mode", ["published", "dry-run", "publish-failed", "onboarding-failed"])
def test_inventory_command_finishes_intake_only_after_successful_publication(monkeypatch, tmp_path, capsys, mode):
    source = tmp_path / "crawler.db"
    source.touch()
    argv = ["sync_source.py", "--connector", "ldxp", "--source", str(source), "--database-url", "sqlite://"]
    if mode == "dry-run":
        argv.append("--dry-run")
    monkeypatch.setattr("sys.argv", argv)
    monkeypatch.setenv("INTAKE_API_URL", "http://api:8000")
    monkeypatch.setenv("INTAKE_WORKER_KEY", "test-worker")
    events = []
    db = SimpleNamespace(close=lambda: events.append("closed"))
    monkeypatch.setattr(sync_source, "session_for", lambda _url: db)
    monkeypatch.setattr(sync_source, "load_ldxp_records", lambda _source: iter([
        {"token": "TARGET", "intake_id": 883, "intake_attempt_count": 2},
    ]))

    def publish(*_args, **kwargs):
        assert kwargs["carry_forward_current"] is True
        events.append("publication")
        if mode == "publish-failed":
            raise RuntimeError("publication failed")
        imported = SimpleNamespace(connector="ldxp", total=1, raw_record_count=1,
            classified_offer_count=1, public_offer_count=1, created=1, changed=0, pruned=0)
        return SimpleNamespace(snapshot_id=42, offer_count=1, imports=[imported])

    def onboard(session, **kwargs):
        assert session is db and events == ["publication"]
        assert kwargs == {"snapshot_id": 42, "intake_tokens": {883: {"TARGET"}},
            "intake_attempts": {883: 2}, "api_url": "http://api:8000", "worker_key": "test-worker"}
        events.append("onboarding")
        return [{"intake_id": 883, "error": "bridge unavailable"}] if mode == "onboarding-failed" else []

    monkeypatch.setattr(sync_source, "publish_sources", publish)
    monkeypatch.setattr(sync_source, "onboard_validated_ldxp_intakes", onboard)
    assert sync_source.main() == (2 if mode.endswith("failed") else 0)
    assert ("onboarding" in events) == (mode in {"published", "onboarding-failed"})
    assert events[-1] == "closed"
    result = json.loads(capsys.readouterr().out)
    if mode == "onboarding-failed":
        assert result["onboarding_failed"] == 1 and result["snapshot_id"] == 42
