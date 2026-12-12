"""Dedicated 16688 CONNECT egress (Mihomo gateway or IP-whitelisted HTTP proxy pool)."""
from __future__ import annotations

import base64
import http.client
import ipaddress
import json
import os
import re
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from .deadline import socket_deadline

from .platform_16688 import HOSTS
PROXY_ADDRESS = '172.30.93.10'
PROXY_PORT = 7891
POOL_QUARANTINE_SECONDS = 1800
_POOL_LINE_RE = re.compile(r'^(?:http://)?(\d{1,3}(?:\.\d{1,3}){3}):(\d{1,5})/?$')
_POOL_LOCK = threading.Lock()
_POOL_CACHE: dict[str, tuple[tuple[int, int], tuple[tuple[str, int, str], ...]]] = {}
_POOL_CURSOR: dict[str, int] = {}
_POOL_QUARANTINE: dict[str, float] = {}


class ProxyConnectionError(OSError):
    """Only failures to establish the dedicated proxy tunnel may select another node."""


class ProxyDestinationError(ValueError):
    """A local policy rejection is not evidence of a broken proxy node."""


@dataclass(frozen=True)
class ProxySettings:
    authorization: str = field(repr=False)
    host: str = PROXY_ADDRESS
    port: int = PROXY_PORT
    pool_entry: str = ''


def _parse_pool_file(path_str: str) -> tuple[tuple[str, int, str], ...]:
    path = Path(path_str)
    try:
        stat = path.stat()
        key = (stat.st_mtime_ns, stat.st_size)
        cached = _POOL_CACHE.get(path_str)
        if cached is not None and cached[0] == key:
            return cached[1]
        raw = path.read_text(encoding='utf-8')
    except OSError:
        raise ValueError('16688 proxy pool file is unavailable') from None
    entries: list[tuple[str, int, str]] = []
    seen: set[str] = set()
    for line in raw.splitlines():
        text = line.strip()
        if not text or text.startswith('#'):
            continue
        match = _POOL_LINE_RE.match(text)
        if not match:
            raise ValueError('16688 proxy pool contains an invalid entry')
        try:
            address = ipaddress.IPv4Address(match.group(1))
        except ipaddress.AddressValueError:
            raise ValueError('16688 proxy pool contains an invalid IPv4 address') from None
        port = int(match.group(2))
        if (
            not address.is_global
            or address.is_private
            or address.is_loopback
            or address.is_link_local
            or address.is_reserved
            or address.is_multicast
            or address.is_unspecified
            or not 0 < port < 65536
        ):
            raise ValueError('16688 proxy pool only permits public IPv4 endpoints')
        label = f'{address}:{port}'
        if label not in seen:
            seen.add(label)
            entries.append((str(address), port, label))
    if not entries:
        raise ValueError('16688 proxy pool file has no endpoints')
    result = tuple(entries)
    _POOL_CACHE[path_str] = (key, result)
    return result


def _select_pool_settings(path_str: str) -> ProxySettings:
    with _POOL_LOCK:
        entries = _parse_pool_file(path_str)
        now = time.time()
        expired = [entry for entry, until in _POOL_QUARANTINE.items() if until <= now]
        for entry in expired:
            del _POOL_QUARANTINE[entry]
        start = _POOL_CURSOR.get(path_str, 0) % len(entries)
        for offset in range(len(entries)):
            idx = (start + offset) % len(entries)
            host, port, label = entries[idx]
            if label not in _POOL_QUARANTINE:
                _POOL_CURSOR[path_str] = (idx + 1) % len(entries)
                return ProxySettings('', host=host, port=port, pool_entry=label)
        return ProxySettings('', host='', port=0, pool_entry='exhausted')


def reset_pool_state() -> None:
    """Clear cached proxy pool and quarantine state (used by tests)."""
    with _POOL_LOCK:
        _POOL_CACHE.clear()
        _POOL_CURSOR.clear()
        _POOL_QUARANTINE.clear()


def settings_for(host: str) -> ProxySettings | None:
    if host not in HOSTS:
        return None
    pool_path = os.getenv('COLLECTOR_16688_PROXY_POOL_FILE', '').strip()
    if pool_path:
        if not os.getenv('COLLECTOR_RATE_DIR', ''):
            raise ValueError('16688 proxy requires the shared collection rate directory')
        return _select_pool_settings(pool_path)
    path = os.getenv('COLLECTOR_16688_PROXY_KEY_FILE', '')
    if not path:
        return None
    if not os.getenv('COLLECTOR_RATE_DIR', ''):
        raise ValueError('16688 proxy requires the shared collection rate directory')
    try:
        with Path(path).open('rb') as stream:
            raw = stream.read(4097)
        if len(raw) > 4096:
            raise ValueError()
        secret = json.loads(raw)
        password = secret['proxy_password']
        if not isinstance(password, str) or not 32 <= len(password) <= 128 or not password.isascii() or not password.isalnum():
            raise ValueError()
    except (OSError, ValueError, TypeError, KeyError):
        raise ValueError('16688 proxy credential is unavailable or invalid') from None
    return ProxySettings('Basic ' + base64.b64encode(('collector:' + password).encode()).decode())


def connect_tunnel(settings, connector, address, port, host, deadline, request_timeout):
    if not settings.host or not settings.port:
        raise ProxyConnectionError('all 16688 pool proxies are quarantined')
    connection = http.client.HTTPConnection(settings.host, settings.port,
                                            timeout=min(request_timeout, max(0.001, deadline-time.monotonic())))
    try:
        connection.sock = connector((settings.host, settings.port), timeout=connection.timeout)
        raw_socket=connection.sock
        with socket_deadline(lambda: connection.sock, deadline):
            target=('['+address+']' if ':' in address else address)+':'+str(port)
            lines = [f'CONNECT {target} HTTP/1.1', f'Host: {target}']
            if settings.authorization:
                lines.append(f'Proxy-Authorization: {settings.authorization}')
                lines.append(f'X-PriceMemo-Source: {host}')
            request = '\r\n'.join(lines) + '\r\n\r\n'
            raw_socket.sendall(request.encode('ascii'))
            response=http.client.HTTPResponse(raw_socket)
            try:
                response.begin()
                if response.status==403:
                    if settings.pool_entry:
                        raise ProxyConnectionError('16688 pool proxy rejected CONNECT')
                    raise ProxyDestinationError('16688 proxy rejected the pinned destination')
                if response.status in (407,503):
                    if settings.pool_entry:
                        raise ProxyConnectionError(f'16688 pool proxy returned HTTP {response.status}')
                    raise ValueError('16688 proxy authentication or local validation unavailable')
                if response.status!=200:raise ProxyConnectionError('16688 proxy tunnel is unavailable')
            finally:response.close()
        sock, connection.sock = connection.sock, None
        return sock
    except ValueError:
        connection.close();raise
    except (OSError, http.client.HTTPException):
        connection.close()
        if time.monotonic()>=deadline:
            raise TimeoutError('source request exceeded total time limit') from None
        raise ProxyConnectionError('16688 proxy tunnel is unavailable') from None


def rotate(settings, deadline, *, allow_switch=True) -> bool:
    """Quarantine a failed proxy and report whether another node is available."""
    if settings.pool_entry:
        pool_path = os.getenv('COLLECTOR_16688_PROXY_POOL_FILE', '').strip()
        if not pool_path:
            return False
        with _POOL_LOCK:
            now = time.time()
            if settings.pool_entry != 'exhausted':
                _POOL_QUARANTINE[settings.pool_entry] = now + POOL_QUARANTINE_SECONDS
            if not allow_switch:
                return False
            try:
                entries = _parse_pool_file(pool_path)
            except ValueError:
                return False
            return any(_POOL_QUARANTINE.get(label, 0.0) <= now for _, _, label in entries)
    remaining = deadline-time.monotonic()
    if remaining <= 0:
        return False
    connection = http.client.HTTPConnection(settings.host, settings.port, timeout=min(5, remaining))
    try:
        connection.connect()
        raw_socket=connection.sock
        with socket_deadline(lambda: raw_socket, min(deadline, time.monotonic()+5)):
            connection.request('POST', '/rotate', body=json.dumps({'switch': bool(allow_switch)}),
                               headers={'Proxy-Authorization': settings.authorization,'Content-Type':'application/json'})
            response = connection.getresponse()
            body = response.read(4097)
            if response.status != 200 or len(body)>4096:
                return False
            result = json.loads(body)
            return isinstance(result, dict) and result.get('changed') is True
    except (OSError, ValueError, http.client.HTTPException):
        return False
    finally:
        connection.close()
