from __future__ import annotations

import logging
import threading
import time
from contextlib import contextmanager
from pathlib import Path

import pytest

from ldxp_crawler.models import ShopScanResult
from ldxp_crawler.parallel_scan import (
    Lane,
    build_lanes,
    load_proxy_pool,
    parse_proxy,
    run_lanes,
    seed_lane_state,
)

LOGGER = logging.getLogger("parallel-scan-test")


def candidates(count: int) -> list[dict[str, str]]:
    return [{"token": f"S{index}", "url": f"https://pay.ldxp.cn/shop/S{index}"} for index in range(count)]


class Recorder:
    def __init__(self, outcome):
        self.outcome = outcome
        self.calls: list[tuple[str, str]] = []
        self.lock = threading.Lock()

    @contextmanager
    def factory(self, lane: Lane):
        recorder = self

        class Scanner:
            def scan_shop(self, candidate, _keywords):
                with recorder.lock:
                    recorder.calls.append((lane.name, candidate["token"]))
                status, error = recorder.outcome(lane, candidate)
                return ShopScanResult(token=candidate["token"], status=status, error=error)

        yield Scanner()


def collect(results: list, stop_after=None):
    def handle(candidate, result, lane_name):
        results.append((lane_name, result.token, result.status))
        return stop_after is not None and stop_after(results)
    return handle


def test_parse_proxy_accepts_only_public_ipv4_endpoints():
    assert parse_proxy("192.157.58.130:8800") == "http://192.157.58.130:8800"
    assert parse_proxy("http://209.127.24.246:8800/") == "http://209.127.24.246:8800"
    for invalid in ("10.0.0.5:8800", "127.0.0.1:8800", "169.254.169.254:80", "172.30.93.1:18081",
                    "example.com:8800", "1.2.3.4:0", "1.2.3.4:70000", "socks5://1.2.3.4:1080", "user:pw@1.2.3.4:80"):
        assert parse_proxy(invalid) is None, invalid


def test_proxy_pool_rejects_invalid_lines_and_dedupes(tmp_path: Path):
    path = tmp_path / "proxies.txt"
    path.write_text("# provider list\n192.157.58.130:8800\n\n192.157.58.130:8800\n209.127.24.246:8800\n", encoding="utf-8")
    assert load_proxy_pool(path) == ["http://192.157.58.130:8800", "http://209.127.24.246:8800"]
    path.write_text("192.157.58.130:8800\n10.0.0.1:3128\n", encoding="utf-8")
    with pytest.raises(ValueError):
        load_proxy_pool(path)
    assert load_proxy_pool(None) == []


def test_build_lanes_keeps_direct_lane_and_rotates_proxy_start(tmp_path: Path):
    proxies = [f"http://8.8.8.{index}:8800" for index in range(1, 6)]
    lanes, spares = build_lanes(tmp_path / "browser_profile", tmp_path / "state.json", proxies, 3, offset=2)
    assert [lane.proxy for lane in lanes] == ["", "http://8.8.8.3:8800", "http://8.8.8.4:8800"]
    assert lanes[0].profile_dir == tmp_path / "browser_profile"
    assert lanes[1].profile_dir == tmp_path / "browser_profile-lanes" / "slot-1"
    assert lanes[2].profile_dir == tmp_path / "browser_profile-lanes" / "slot-2"
    assert [lane.proxy for lane in spares] == ["http://8.8.8.5:8800", "http://8.8.8.1:8800", "http://8.8.8.2:8800"]
    only_direct, none = build_lanes(tmp_path / "p", tmp_path / "s.json", [], 4)
    assert [lane.proxy for lane in only_direct] == [""] and none == []


def test_seed_lane_state_copies_verified_session_once(tmp_path: Path):
    verified = tmp_path / "state.json"
    verified.write_text('{"cookies": [1]}', encoding="utf-8")
    lane = Lane("proxy-x", "http://8.8.8.8:8800", tmp_path / "lanes" / "x", tmp_path / "lanes" / "x.json")
    seed_lane_state(lane, verified)
    assert lane.storage_state.read_text(encoding="utf-8") == '{"cookies": [1]}'
    lane.storage_state.write_text('{"cookies": [2]}', encoding="utf-8")
    seed_lane_state(lane, verified)
    assert lane.storage_state.read_text(encoding="utf-8") == '{"cookies": [2]}'


def test_running_scan_prioritizes_only_approved_tokens_and_deduplicates_request(tmp_path: Path):
    priority = tmp_path / "priority.json"
    lanes, spares = build_lanes(tmp_path / "profile", tmp_path / "state.json", [], 1)
    def outcome(lane, row):
        if row["token"] == "S0":
            priority.write_text('[[1, "outside"], [2, "S4"]]', encoding="utf-8")
        if row["token"] == "S1":
            priority.write_text('[[2, "S4"], [3, "S0"]]', encoding="utf-8")
        return "success", ""
    recorder = Recorder(outcome)
    results = []
    summary = run_lanes(candidates(5), lanes, spares, recorder.factory, [], collect(results),
                        lane_block_limit=3, logger=LOGGER, priority_file=priority)
    assert not summary.circuit_broken and summary.unscanned == 0
    assert [r[1] for r in results] == ["S0", "S4", "S1", "S0", "S2", "S3"]


@pytest.mark.parametrize("status", ["blocked", "challenge_required", "rate_limited"])
def test_priority_never_retries_blocked_shop(tmp_path: Path, status):
    path = tmp_path / "priority.json"
    lanes, spares = build_lanes(tmp_path / "profile", tmp_path / "state.json", [], 1)
    def outcome(_lane, candidate):
        if candidate["token"] == "S0":
            path.write_text('[[1,"S0"]]', encoding="utf-8")
            return status, ""
        return "success", ""
    recorder = Recorder(outcome)
    run_lanes(candidates(3), lanes, spares, recorder.factory, [], collect([]),
              lane_block_limit=3, logger=LOGGER, priority_file=path)
    assert [token for _, token in recorder.calls].count("S0") == 1


def test_every_candidate_is_scanned_once_across_lanes(tmp_path: Path):
    proxies = [f"http://8.8.8.{index}:8800" for index in range(1, 4)]
    lanes, spares = build_lanes(tmp_path / "p", tmp_path / "s.json", proxies, 4)
    recorder = Recorder(lambda _lane, _candidate: ("success", ""))
    results: list = []
    summary = run_lanes(candidates(40), lanes, spares, recorder.factory, ["gpt"], collect(results),
                        lane_block_limit=3, logger=LOGGER)
    assert sorted(token for _, token, _ in results) == sorted(f"S{index}" for index in range(40))
    assert len(recorder.calls) == 40
    assert summary.circuit_broken is False and summary.unscanned == 0


def test_blocked_proxy_lane_stops_and_its_shop_is_not_retried_elsewhere(tmp_path: Path):
    lanes, spares = build_lanes(tmp_path / "p", tmp_path / "s.json", ["http://8.8.8.1:8800"], 2)
    def outcome(lane, _candidate):
        if lane.proxy:
            return "challenge_required", "verification page"
        time.sleep(0.01)
        return "success", ""
    recorder = Recorder(outcome)
    results: list = []
    summary = run_lanes(candidates(30), lanes, spares, recorder.factory, ["gpt"], collect(results),
                        lane_block_limit=2, logger=LOGGER)
    blocked = [token for lane, token, status in results if status == "challenge_required"]
    assert 1 <= len(blocked) <= 2
    scanned = [token for _, token in recorder.calls]
    assert len(scanned) == len(set(scanned)) == 30
    assert summary.lanes["proxy-8.8.8.1_8800"] == "blocked"
    assert summary.circuit_broken is False


def test_rate_limit_on_any_lane_stops_every_lane(tmp_path: Path):
    proxies = [f"http://8.8.8.{index}:8800" for index in range(1, 4)]
    lanes, spares = build_lanes(tmp_path / "p", tmp_path / "s.json", proxies, 4)
    gate = threading.Event()
    def outcome(_lane, candidate):
        if candidate["token"] == "S0":
            gate.set()
            return "rate_limited", "HTTP 429"
        gate.wait(5)
        return "success", ""
    recorder = Recorder(outcome)
    results: list = []
    summary = run_lanes(candidates(200), lanes, spares, recorder.factory, ["gpt"],
                        collect(results, stop_after=lambda rows: rows[-1][2] == "rate_limited"),
                        lane_block_limit=3, logger=LOGGER)
    assert summary.circuit_broken is True
    assert summary.unscanned > 150
    assert len(recorder.calls) == len(results)


def test_proxy_transport_failure_switches_to_spare_and_requeues_once(tmp_path: Path):
    lanes, spares = build_lanes(tmp_path / "p", tmp_path / "s.json",
                                ["http://8.8.8.1:8800", "http://8.8.8.2:8800"], 2)
    def outcome(lane, _candidate):
        if lane.proxy == "http://8.8.8.1:8800":
            return "network_error", "页面打开失败：net::ERR_TUNNEL_CONNECTION_FAILED"
        return "success", ""
    recorder = Recorder(outcome)
    results: list = []
    summary = run_lanes(candidates(10), lanes, spares, recorder.factory, ["gpt"], collect(results),
                        lane_block_limit=3, logger=LOGGER)
    assert sorted(token for _, token, _ in results) == sorted(f"S{index}" for index in range(10))
    assert all(status == "success" for _, _, status in results)
    assert not any(lane == "proxy-8.8.8.1_8800" for lane, _, _ in results)
    assert summary.unscanned == 0


def test_priority_request_during_transport_retry_has_one_result(tmp_path: Path):
    priority = tmp_path / "priority.json"
    lanes, spares = build_lanes(tmp_path / "p", tmp_path / "s.json",
                                ["http://8.8.8.1:8800", "http://8.8.8.2:8800"], 2)
    failed = threading.Event()
    retrying = threading.Event()
    def outcome(lane, candidate):
        if lane.proxy == "http://8.8.8.1:8800":
            priority.write_text(f'[[1,"{candidate["token"]}"]]', encoding="utf-8")
            failed.set()
            return "network_error", "net::ERR_TUNNEL_CONNECTION_FAILED"
        if not lane.proxy and not retrying.is_set():
            failed.wait(3)
            retrying.wait(3)
        if lane.proxy:
            retrying.set()
        return "success", ""
    recorder = Recorder(outcome)
    results = []
    summary = run_lanes(candidates(8), lanes, spares, recorder.factory, [], collect(results),
                        lane_block_limit=3, logger=LOGGER, priority_file=priority)
    assert failed.is_set() and retrying.is_set() and not summary.unscanned
    assert sorted(token for _, token, _ in results) == [f"S{i}" for i in range(8)]


def test_all_lanes_blocked_reports_circuit_break(tmp_path: Path):
    lanes, spares = build_lanes(tmp_path / "p", tmp_path / "s.json", [], 1)
    recorder = Recorder(lambda _lane, _candidate: ("blocked", "403"))
    results: list = []
    summary = run_lanes(candidates(5), lanes, spares, recorder.factory, ["gpt"], collect(results),
                        lane_block_limit=3, logger=LOGGER)
    assert len(results) == 3
    assert summary.circuit_broken is True and summary.unscanned == 2


def test_proxy_switch_budget_prevents_burning_entire_pool_when_all_proxies_fail(tmp_path: Path):
    proxies = [f"http://8.8.8.{index}:8800" for index in range(1, 20)]
    lanes, spares = build_lanes(tmp_path / "p", tmp_path / "s.json", proxies, 2)
    seen_profiles: list[Path] = []

    def outcome(lane, _candidate):
        if lane.proxy:
            seen_profiles.append(lane.profile_dir)
            return "network_error", "页面打开失败：net::ERR_INVALID_AUTH_CREDENTIALS"
        time.sleep(0.01)
        return "success", ""

    recorder = Recorder(outcome)
    results: list = []
    summary = run_lanes(candidates(15), lanes, spares, recorder.factory, ["gpt"], collect(results),
                        lane_block_limit=3, max_proxy_switches=2, logger=LOGGER)
    # 1 initial proxy + at most 2 switches = 3 failed proxy attempts, reusing slot-1.
    assert len(seen_profiles) == 3
    assert set(seen_profiles) == {tmp_path / "p-lanes" / "slot-1"}
    assert sorted(token for _, token, _ in results) == sorted(f"S{index}" for index in range(15))
    assert summary.lanes[lanes[1].name] == "no_proxy"
    assert summary.circuit_broken is False
