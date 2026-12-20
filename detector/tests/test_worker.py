import signal
import time

import pytest

import worker
from qualify import QualificationResult


@pytest.mark.skipif(not hasattr(signal, "setitimer"), reason="production detector runs on Linux")
def test_probe_timeout_includes_blocking_resolver_time(monkeypatch):
    monkeypatch.setattr(worker, "probe_source", lambda _url: time.sleep(1))
    started_at = time.monotonic()
    with pytest.raises(TimeoutError, match="total time limit"):
        worker._probe_with_timeout("https://slow.example", timeout_seconds=0.01)
    assert time.monotonic() - started_at < 0.5


def test_run_once_claims_and_reports_candidate_tasks(monkeypatch):
    requests: list[tuple[str, dict]] = []

    def fake_request(path: str, payload: dict, **kwargs):
        requests.append((path, payload))
        if path.endswith("/source-detections/claim"):
            return []
        if path.endswith("/source-candidates/claim"):
            return [{
                "candidate_id": 7,
                "canonical_url": "https://woo.example.com/products/chatgpt",
                "platform_hint": "unknown",
                "attempt_count": 2,
                "lease_expires_at": "2099-01-01T00:00:00+00:00",
            }]
        if path.endswith("/source-candidates/7/result"):
            return {"candidate_id": 7, "status": "promoted"}
        return {}

    monkeypatch.setattr(worker, "DISCOVERY_WORKER_KEY", "discovery-test")
    monkeypatch.setattr(worker, "_request", fake_request)
    monkeypatch.setattr(
        worker,
        "qualify_candidate",
        lambda url, hint: QualificationResult(
            status="detected",
            detected_platform="woocommerce",
            detected_source_key="https://woo.example.com",
            detected_source_url="https://woo.example.com",
            total_product_count=1,
            ai_product_count=1,
            sample_products=[{"name": "ChatGPT Plus", "url": "https://woo.example.com/p/1"}],
            fingerprints=["woocommerce-store-api"],
            confidence_score=88,
        ),
    )
    processed = worker.run_once()
    assert processed == 1
    claim_call = next(item for item in requests if item[0].endswith("/source-candidates/claim"))
    assert claim_call[1] == {"limit": 5, "lease_seconds": 900, "scope": "all"}
    result_call = next(item for item in requests if item[0].endswith("/source-candidates/7/result"))
    assert result_call[1]["attempt_count"] == 2
    assert result_call[1]["status"] in {"detected", "no_match", "validation_failed"}


def test_oracle_worker_claims_one_scoped_intake_and_defers_pacing_without_failure(monkeypatch):
    from price_radar_http.pacing import OriginCoolingDown
    calls=[]
    monkeypatch.setattr(worker,'DETECTOR_SCOPE','16688')
    monkeypatch.setattr(worker,'WORKER_KEY','test')
    monkeypatch.setattr(worker,'DISCOVERY_WORKER_KEY','')
    def request(path,payload,**kwargs):
        calls.append((path,payload))
        return [{'intake_id':805,'source_url':'https://www.16688.store/shop/XIAOMO','attempt_count':2}]
    monkeypatch.setattr(worker,'_request',request)
    def busy(url):raise OriginCoolingDown('16688 pacing busy')
    monkeypatch.setattr(worker,'_probe_with_timeout',busy)
    assert worker.run_once()==0
    assert calls==[
        ('/api/v1/internal/offer-probes/claim',{'platform':'16688','limit':worker.OFFER_PROBE_CLAIM_LIMIT,'lease_seconds':60}),
        ('/api/v1/internal/source-detections/claim',{'limit':1,'lease_seconds':300,'scope':'16688'}),
    ]


def test_wrong_scope_is_rejected_before_any_probe(monkeypatch):
    monkeypatch.setattr(worker,'DETECTOR_SCOPE','other')
    monkeypatch.setattr(worker,'WORKER_KEY','test')
    monkeypatch.setattr(worker,'DISCOVERY_WORKER_KEY','')
    monkeypatch.setattr(worker,'_request',lambda *a,**kw:[{'intake_id':805,'source_url':'https://www.16688.store/shop/XIAOMO'}])
    monkeypatch.setattr(worker,'_probe_with_timeout',lambda url:pytest.fail('main detector must not contact 16688'))
    assert worker.run_once()==0


def test_scope_matches_idna_and_unsupported_port_routing():
    assert worker.is_16688('https://ｗｗｗ.１６６８８.com.cn/shop/XIAOMO')
    assert worker.is_16688('https://www.16688.store:443/shop/XIAOMO')
    assert not worker.is_16688('https://www.16688.store:8443/shop/XIAOMO')
    assert not worker.is_16688('https://www.16688.store.evil.example/shop/XIAOMO')


def test_oracle_candidate_qualification_receives_full_network_budget(monkeypatch):
    monkeypatch.setattr(worker,'DETECTOR_SCOPE','16688')
    monkeypatch.setattr(worker,'WORKER_KEY','')
    monkeypatch.setattr(worker,'DISCOVERY_WORKER_KEY','test')
    calls=[]
    def request(path,payload,**kwargs):
        if path.endswith('/claim'):
            assert payload['scope']=='16688' and payload['limit']==1
            return [{'candidate_id':1,'canonical_url':'https://16688.store/shop/S1','platform_hint':'unknown','attempt_count':1}]
        calls.append(payload)
        return {}
    monkeypatch.setattr(worker,'_request',request)
    def qualify(url,hint,*,client):
        assert 59 < client.deadline-time.monotonic() <= 60 and client.request_timeout==20
        assert client.max_response_bytes == 10 * 1024 * 1024
        assert client.remaining_bytes == 24 * 1024 * 1024
        return QualificationResult('no_match','16688',url,url,0,0,[],[],90)
    monkeypatch.setattr(worker,'qualify_candidate',qualify)
    assert worker.run_once()==1
    assert calls[0]['status']=='no_match'


def test_official_large_shop_budget_does_not_expand_untrusted_source_limits(monkeypatch):
    calls=[]
    def probe(url, **kwargs):
        calls.append(kwargs)
        if 'client' in kwargs:
            client=kwargs['client']
            # Large 16688 storefronts (e.g. S531753 at 6.18 MiB) need up to 10 MiB;
            # untrusted non-16688 sources must keep the default 1 MiB limit.
            assert 6_479_189 < client.max_response_bytes <= 10 * 1024 * 1024
            assert client.remaining_bytes == 24 * 1024 * 1024
        return 'checked'
    monkeypatch.setattr(worker,'probe_source',probe)
    assert worker._probe_with_timeout('https://www.16688.store/shop/S440585') == 'checked'
    assert worker._probe_with_timeout('https://untrusted.example/shop/S440585') == 'checked'
    assert len(calls)==2 and 'client' in calls[0] and calls[1]=={}


def test_rejected_result_does_not_abandon_other_claims(monkeypatch):
    from urllib.error import HTTPError
    from probe import ProbeResult
    calls=[]
    monkeypatch.setattr(worker,'DETECTOR_SCOPE','all')
    monkeypatch.setattr(worker,'WORKER_KEY','test')
    monkeypatch.setattr(worker,'DISCOVERY_WORKER_KEY','')
    monkeypatch.setattr(worker,'_probe_with_timeout',lambda url:ProbeResult('ldxp',url,url,'long-name'*30,1))
    def request(path,payload,**kwargs):
        calls.append((path,payload))
        if path.endswith('/claim'):
            return [{'intake_id':i,'source_url':f'https://ldxp.cn/shop/{i}','attempt_count':1} for i in (1,2)]
        if '/1/result' in path:raise HTTPError(path,422,'stale',None,None)
        return {'status':'approved'}
    monkeypatch.setattr(worker,'_request',request)
    assert worker.run_once()==1
    assert calls[-1][0].endswith('/2/result')
    assert len(calls[-1][1]['shop_name'])==120


def test_oversized_candidate_key_is_sanitized_and_422_falls_back_to_validation_failed(monkeypatch):
    from urllib.error import HTTPError
    calls = []
    monkeypatch.setattr(worker, "DETECTOR_SCOPE", "other")
    monkeypatch.setattr(worker, "WORKER_KEY", "")
    monkeypatch.setattr(worker, "DISCOVERY_WORKER_KEY", "disc-test")

    def request(path, payload, **kwargs):
        calls.append((path, payload))
        if path.endswith("/source-candidates/claim"):
            return [
                {"candidate_id": 5035, "canonical_url": "https://long.example/" + ("x" * 350), "platform_hint": "unknown", "attempt_count": 3},
                {"candidate_id": 5036, "canonical_url": "https://poison.example/", "platform_hint": "unknown", "attempt_count": 4},
            ]
        if "/5036/result" in path and payload["status"] != "validation_failed":
            raise HTTPError(path, 422, "unprocessable", None, None)
        return {"status": "ok"}

    monkeypatch.setattr(worker, "_request", request)
    monkeypatch.setattr(
        worker,
        "qualify_candidate",
        lambda url, hint: QualificationResult(
            status="no_match",
            detected_platform="other",
            detected_source_key=url,
            detected_source_url=url,
            total_product_count=0,
            ai_product_count=0,
            sample_products=[],
            fingerprints=[],
            confidence_score=0,
            failure_reason="unsupported",
        ),
    )
    assert worker.run_once() == 2
    sent_5035 = [p for path, p in calls if path.endswith("/5035/result")]
    assert len(sent_5035) == 1
    assert sent_5035[0]["detected_source_key"] == ""
    sent_5036 = [p for path, p in calls if path.endswith("/5036/result")]
    assert len(sent_5036) == 2
    assert sent_5036[1]["status"] == "validation_failed"
    assert sent_5036[1]["detected_source_key"] == ""
