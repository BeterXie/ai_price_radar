import importlib.util
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location('collector_firewall_test', ROOT / 'scripts/collector_firewall.py')
firewall = importlib.util.module_from_spec(spec)
spec.loader.exec_module(firewall)


def test_ldxp_proxy_rules_allow_only_listed_public_endpoints(tmp_path):
    path = tmp_path / 'ldxp-proxies.txt'
    path.write_text('# lanes\n192.157.58.130:8800\nhttp://209.127.24.246:8800\n192.157.58.130:8800\n', encoding='utf-8')
    assert firewall.ldxp_proxy_rules(str(path)) == [
        '-d 192.157.58.130/32 -p tcp --dport 8800 -j RETURN',
        '-d 209.127.24.246/32 -p tcp --dport 8800 -j RETURN',
    ]
    assert firewall.ldxp_proxy_rules('') == []


@pytest.mark.parametrize('entry', ['10.0.0.8:8800', '169.254.169.254:80', '129.146.71.73:8800',
                                   '120.26.109.131:22', 'proxy.example:8800', '1.2.3.4:0', '0/0:8800'])
def test_ldxp_proxy_rules_reject_private_host_or_malformed_entries(tmp_path, entry):
    path = tmp_path / 'ldxp-proxies.txt'
    path.write_text(entry + '\n', encoding='utf-8')
    with pytest.raises(RuntimeError):
        firewall.ldxp_proxy_rules(str(path))


def test_empty_ldxp_proxy_file_is_rejected(tmp_path):
    path = tmp_path / 'ldxp-proxies.txt'
    path.write_text('# nothing\n', encoding='utf-8')
    with pytest.raises(RuntimeError):
        firewall.ldxp_proxy_rules(str(path))


def test_additional_collector_public_address_is_blocked(monkeypatch, tmp_path):
    monkeypatch.setenv('COLLECTOR_NODE_IPV4', '8.8.8.8')
    assert firewall.host_endpoints() == firewall.HOST_ENDPOINTS + ['8.8.8.8/32']
    path = tmp_path / 'proxies.txt'
    path.write_text('8.8.8.8:8080', encoding='utf-8')
    with pytest.raises(RuntimeError):
        firewall.ldxp_proxy_rules(str(path))
    for invalid in ('', '10.0.0.1', '::1', '192.0.2.1/32'):
        monkeypatch.setenv('COLLECTOR_NODE_IPV4', invalid)
        with pytest.raises(ValueError):
            firewall.host_endpoints()
