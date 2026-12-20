from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

DETECTOR_DIR = Path(__file__).resolve().parents[1]
if str(DETECTOR_DIR) not in sys.path:
    sys.path.insert(0, str(DETECTOR_DIR))

from price_radar_http import PinnedResponse
from price_radar_http.pacing import OriginCoolingDown
import probe
import worker


class FakeClient:
    def __init__(self, response):
        self.response = response

    def post_json(self, url, payload):
        if isinstance(self.response, Exception):
            raise self.response
        return PinnedResponse(200, {"content-type": "application/json"}, json.dumps(self.response, ensure_ascii=False).encode())


@pytest.mark.parametrize(
    ("api_body", "expected_status", "expected_count", "expected_price"),
    [
        ({"code": 1, "data": {"goods_no": "G1", "stock_available_quantity": 5, "price": "45.5"}}, "in_stock", 5, "45.50"),
        ({"code": 1, "data": {"goods_no": "G1", "stock_available_quantity": 0, "price": "45.5"}}, "out_of_stock", 0, "45.50"),
        ({"code": 1, "data": {"goods_no": "G1", "stock_available_quantity": -1, "price": "45.5"}}, "in_stock", None, "45.50"),
        ({"code": 1, "data": {"goods_no": "G1", "stock_available_quantity": 10, "status": 0}}, "unavailable", 0, None),
        ({"code": 0, "msg": "商品已下架"}, "unavailable", 0, None),
        ({"code": 0, "msg": "该商户已封禁"}, "unavailable", 0, None),
    ],
)
def test_probe_16688_goods_live_statuses(api_body, expected_status, expected_count, expected_price):
    result = probe.probe_16688_goods_live("G1", FakeClient(api_body))
    assert result["status"] == "done"
    assert result["stock_status"] == expected_status
    assert result["stock_count"] == expected_count
    assert result["price"] == expected_price


def test_detector_worker_offer_probes_defers_on_origin_cooling_down(monkeypatch):
    reported = []
    monkeypatch.setattr(worker, "WORKER_KEY", "test-key")
    monkeypatch.setattr(worker, "DETECTOR_SCOPE", "16688")
    monkeypatch.setattr(
        worker,
        "_request",
        lambda path, payload, **_kw: [{"probe_id": 7, "offer_id": 99, "target_key": "G7"}]
        if path.endswith("/claim")
        else reported.append((path, payload)),
    )
    monkeypatch.setattr(
        worker,
        "probe_16688_goods_live",
        lambda _goods_no, _client: (_ for _ in ()).throw(OriginCoolingDown("cooling down")),
    )
    assert worker._run_offer_probes() == 0
    assert reported == []
