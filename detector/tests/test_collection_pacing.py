import json
import sys
from pathlib import Path

import pytest

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'shared_http'))
from price_radar_http import pacing


@pytest.mark.skipif(sys.platform=='win32',reason='Shared collection lock runs on Linux')
def test_pacing_is_shared_across_www_alias_and_blocks_without_additional_requests(tmp_path,monkeypatch):
    monkeypatch.setenv('COLLECTOR_RATE_DIR',str(tmp_path))
    now=[1000.0]
    sleeps=[]
    monkeypatch.setattr(pacing.time,'time',lambda:now[0])
    def sleep(seconds):
        sleeps.append(seconds)
        now[0]+=seconds
    monkeypatch.setattr(pacing.time,'sleep',sleep)
    with pacing.origin_budget('16688.com.cn') as result:result(200)
    with pytest.raises(pacing.OriginCoolingDown,match='520'):
        with pacing.origin_budget('www.16688.store') as result:result(520)
    assert sleeps==[2.0]
    with pytest.raises(pacing.OriginCoolingDown,match='cooling'):
        with pacing.origin_budget('www.16688.com.cn'):pytest.fail('blocked origin must not send')
    now[0]+=901
    with pacing.origin_budget('16688.store') as result:result(200)


def test_pacing_does_not_change_unconfigured_or_other_hosts(monkeypatch):
    monkeypatch.delenv('COLLECTOR_RATE_DIR',raising=False)
    with pacing.origin_budget('16688.store') as result:result(520)
    monkeypatch.setenv('COLLECTOR_RATE_DIR','invalid path that must not be accessed')
    with pacing.origin_budget('other.example') as result:result(200)


def test_pool_lane_pacing_is_per_lane_but_shares_global_cooldown(tmp_path, monkeypatch):
    pacing.reset_lane_pacing()
    monkeypatch.setenv('COLLECTOR_RATE_DIR', str(tmp_path))
    monkeypatch.setenv('COLLECTOR_16688_POOL_INTERVAL', '1.0')
    now = [2000.0]
    sleeps = []
    monkeypatch.setattr(pacing.time, 'time', lambda: now[0])
    def fake_sleep(seconds):
        sleeps.append(seconds)
        now[0] += seconds
    monkeypatch.setattr(pacing.time, 'sleep', fake_sleep)
    try:
        # Distinct proxy lanes do not sleep on each other.
        with pacing.origin_budget('www.16688.com.cn', lane='198.51.100.10:8800') as r1:
            r1(200)
        with pacing.origin_budget('www.16688.com.cn', lane='203.0.113.20:8800') as r2:
            r2(200)
        assert sleeps == []
        # Same lane paces politely.
        with pacing.origin_budget('www.16688.com.cn', lane='198.51.100.10:8800') as r3:
            r3(200)
        assert sleeps == [1.0]
        # Site-level 429 on one lane trips global cooldown for every other lane immediately.
        with pytest.raises(pacing.OriginCoolingDown, match='429'):
            with pacing.origin_budget('www.16688.com.cn', lane='198.51.100.10:8800') as r4:
                r4(429)
        with pytest.raises(pacing.OriginCoolingDown, match='cooling'):
            with pacing.origin_budget('www.16688.store', lane='203.0.113.20:8800'):
                pytest.fail('other lane must stop immediately during global cooldown')
    finally:
        pacing.reset_lane_pacing()
