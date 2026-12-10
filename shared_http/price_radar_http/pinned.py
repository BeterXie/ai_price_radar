from __future__ import annotations

import http.client
import ipaddress
import json
import queue
import socket
import ssl
import threading
import time
import urllib.parse
from dataclasses import dataclass
from typing import Any, Callable


DEFAULT_MAX_RESPONSE_BYTES = 1024 * 1024
DEFAULT_MAX_TOTAL_BYTES = 2 * 1024 * 1024
DEFAULT_MAX_TOTAL_SECONDS = 15.0


@dataclass(frozen=True, slots=True)
class PinnedResponse:
    status: int
    headers: dict[str, str]
    body: bytes
    connect_latency_ms: int | None = None

    @property
    def status_code(self) -> int:
        return self.status


class PinnedHTTPSClient:
    """Bounded HTTPS client that connects only to a previously validated numeric IP."""

    def __init__(
        self,
        *,
        resolver: Callable[..., list[tuple[Any, ...]]] = socket.getaddrinfo,
        connector: Callable[..., socket.socket] = socket.create_connection,
        ssl_context: ssl.SSLContext | None = None,
        max_response_bytes: int = DEFAULT_MAX_RESPONSE_BYTES,
        max_task_bytes: int = DEFAULT_MAX_TOTAL_BYTES,
        max_task_seconds: float = DEFAULT_MAX_TOTAL_SECONDS,
        request_timeout: float = 5.0,
        user_agent: str = "AI-Price-Radar-SafeHTTP/1",
    ):
        if min(max_response_bytes, max_task_bytes) <= 0 or min(max_task_seconds, request_timeout) <= 0:
            raise ValueError("HTTPS limits must be positive")
        self.resolver = resolver
        self.connector = connector
        if ssl_context is None:
            ssl_context = ssl.create_default_context()
            ssl_context.minimum_version = ssl.TLSVersion.TLSv1_2
        self.ssl_context = ssl_context
        self.max_response_bytes = max_response_bytes
        self.remaining_bytes = max_task_bytes
        self.deadline = time.monotonic() + max_task_seconds
        self.request_timeout = request_timeout
        self.user_agent = user_agent
        self._pinned_addresses: dict[tuple[str, int], tuple[str, ...]] = {}

    @staticmethod
    def normalize_url(value: object) -> str:
        raw = str(value)
        if "\r" in raw or "\n" in raw:
            raise ValueError("source URL contains invalid control characters")
        parsed = urllib.parse.urlsplit(raw)
        host = (parsed.hostname or "").casefold().rstrip(".")
        if parsed.scheme.casefold() != "https" or not host or parsed.username or parsed.password:
            raise ValueError("source must be a public HTTPS URL")
        if host == "localhost" or host.endswith((".local", ".internal")):
            raise ValueError("source URL contains an internal hostname")
        try:
            port = parsed.port
        except ValueError as exc:
            raise ValueError("source port is invalid") from exc
        if port not in (None, 443):
            raise ValueError("source client only permits HTTPS port 443")
        try:
            literal_address = ipaddress.ip_address(host)
        except ValueError:
            host = host.encode("idna").decode("ascii")
        else:
            if not PinnedHTTPSClient._is_public(literal_address):
                raise ValueError("source URL contains a non-public address")
        rendered_host = f"[{host}]" if ":" in host else host
        path = urllib.parse.quote(parsed.path or "/", safe="/%:@!$&'()*+,;=-._~")
        query = urllib.parse.quote(parsed.query, safe="=&;%:@!$'()*+,-._~/?")
        return urllib.parse.urlunsplit(("https", rendered_host, path, query, ""))

    def _remaining_seconds(self) -> float:
        remaining = self.deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError("source request exceeded total time limit")
        return remaining

    @staticmethod
    def _is_public(address: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
        return (
            address.is_global
            and not address.is_private
            and not address.is_loopback
            and not address.is_link_local
            and not address.is_reserved
            and not address.is_unspecified
            and not address.is_multicast
        )

    def _resolve(self, host: str, port: int) -> list[tuple[Any, ...]]:
        results: queue.Queue[tuple[bool, object]] = queue.Queue(maxsize=1)

        def resolve() -> None:
            try:
                results.put((True, self.resolver(host, port, type=socket.SOCK_STREAM)))
            except BaseException as exc:
                results.put((False, exc))

        thread = threading.Thread(target=resolve, name="safe-https-resolver", daemon=True)
        thread.start()
        thread.join(min(self.request_timeout, self._remaining_seconds()))
        if thread.is_alive():
            raise TimeoutError("source DNS resolution exceeded total time limit")
        succeeded, value = results.get_nowait()
        if not succeeded:
            if isinstance(value, BaseException):
                raise value
            raise OSError("source DNS resolution failed")
        return list(value)  # type: ignore[arg-type]

    def _public_addresses(self, host: str, port: int = 443) -> list[str]:
        infos = self._resolve(host, port)
        addresses = sorted({str(info[4][0]) for info in infos})
        if not addresses:
            raise ValueError("source hostname did not resolve")
        parsed_addresses = [ipaddress.ip_address(address) for address in addresses]
        if any(not self._is_public(address) for address in parsed_addresses):
            raise ValueError("source hostname resolved to a non-public address")
        return addresses

    def _pinned_addresses_for(self, host: str, port: int) -> tuple[str, ...]:
        key = (host, port)
        cached = self._pinned_addresses.get(key)
        if cached is not None:
            return cached
        addresses = tuple(self._public_addresses(host, port))
        self._pinned_addresses[key] = addresses
        return addresses

    def _connect(self, host: str, port: int, proxy=None) -> socket.socket:
        from .egress import ProxyDestinationError, connect_tunnel, settings_for
        active_proxy = proxy if proxy is not None else settings_for(host)
        key = (host, port)
        candidates = self._pinned_addresses_for(host, port)
        failures: list[OSError | ValueError] = []
        for address in candidates:
            timeout = min(self.request_timeout, self._remaining_seconds())
            try:
                raw_socket = (connect_tunnel(active_proxy, self.connector, address, port, host, self.deadline, timeout) if active_proxy else
                              self.connector((address, port), timeout=timeout))
            except (OSError, ProxyDestinationError) as exc:
                failures.append(exc)
                continue
            if address != candidates[0]:
                self._pinned_addresses[key] = (
                    address,
                    *(candidate for candidate in candidates if candidate != address),
                )
            return raw_socket
        raise failures[-1]

    def _request(
        self, value: object, **kwargs,
    ) -> PinnedResponse:
        from .pacing import origin_budget
        from .egress import ProxyConnectionError, rotate, settings_for
        host = urllib.parse.urlsplit(self.normalize_url(value)).hostname or ""
        proxy = settings_for(host)
        if proxy and kwargs.get('extra_headers'):
            raise ValueError('16688 egress accepts public requests without credential headers')
        for attempt in range(3 if proxy else 1):
            lane = proxy.pool_entry if proxy else ""
            budget_ctx = origin_budget(host, timeout=self._remaining_seconds(), lane=lane) if lane else origin_budget(host, timeout=self._remaining_seconds())
            with budget_ctx as received:
                try:
                    direct_kwargs = dict(kwargs)
                    if proxy and proxy.pool_entry:
                        direct_kwargs["proxy"] = proxy
                    response = self._request_direct(value, skip_520_body=bool(proxy),
                        on_status=lambda status: received(status, allow_failover=bool(proxy and status == 520)), **direct_kwargs)
                except ssl.SSLCertVerificationError:
                    raise
                except ProxyConnectionError:
                    self._remaining_seconds()
                    if not proxy:
                        raise
                    if rotate(proxy, self.deadline, allow_switch=attempt < 2):
                        proxy = settings_for(host)
                        continue
                    self._remaining_seconds()
                    received(0)
                    raise
                if not proxy or response.status != 520:
                    return response
                if rotate(proxy, self.deadline, allow_switch=attempt < 2):
                    proxy = settings_for(host)
                    continue
                self._remaining_seconds()
                received(520)
                return response
        raise RuntimeError('16688 egress retry budget exhausted')

    def _request_direct(
        self,
        value: object,
        *,
        method: str,
        accept: str,
        body: bytes = b"",
        content_type: str = "",
        extra_headers: dict[str, str] | None = None,
        on_chunk: Callable[[bytes], None] | None = None,
        on_status=None,
        skip_520_body=False,
        proxy=None,
    ) -> PinnedResponse:
        for key, header_value in (extra_headers or {}).items():
            if key.casefold() not in {"authorization", "x-api-key", "anthropic-version", "x-goog-api-key"}:
                raise ValueError("unsupported credential header")
            if not header_value.isascii() or any(ord(ch) < 32 or ord(ch) == 127 for ch in header_value):
                raise ValueError("invalid credential header")
        url = self.normalize_url(value)
        parsed = urllib.parse.urlsplit(url)
        host = parsed.hostname or ""
        port = parsed.port or 443
        from .egress import ProxyConnectionError, settings_for
        active_proxy = proxy if proxy is not None else settings_for(host)
        # Resolve and validate before timing TCP + TLS. _connect reuses these
        # pinned addresses, including retries, without another DNS lookup.
        self._pinned_addresses_for(host, port)
        connect_started = time.monotonic()
        raw_socket = self._connect(host, port, proxy=active_proxy)
        tls_socket: ssl.SSLSocket | None = None
        response: http.client.HTTPResponse | None = None
        try:
            raw_socket.settimeout(min(self.request_timeout, self._remaining_seconds()))
            try:
                tls_socket = self.ssl_context.wrap_socket(raw_socket, server_hostname=host)
            except ssl.SSLCertVerificationError:
                raise
            except OSError:
                self._remaining_seconds()
                if active_proxy:
                    raise ProxyConnectionError('16688 proxy TLS transport is unavailable') from None
                raise
            connect_latency_ms = max(0, round((time.monotonic() - connect_started) * 1000))
            target = urllib.parse.urlunsplit(("", "", parsed.path or "/", parsed.query, ""))
            host_header = f"[{host}]" if ":" in host else host
            headers = [
                f"{method} {target} HTTP/1.1\r\n",
                f"Host: {host_header}\r\n",
                f"Accept: {accept}\r\n",
                f"User-Agent: {self.user_agent}\r\n",
                "Connection: close\r\n",
            ]
            if content_type:
                headers.extend((f"Content-Type: {content_type}\r\n", f"Content-Length: {len(body)}\r\n"))
            headers.extend(f"{key}: {value}\r\n" for key, value in (extra_headers or {}).items())
            from .deadline import socket_deadline
            try:
                with socket_deadline(lambda:tls_socket,self.deadline):
                    tls_socket.sendall("".join(headers).encode("ascii") + b"\r\n" + body)
                    response = http.client.HTTPResponse(tls_socket)
                    response.begin()
            except (OSError,http.client.HTTPException):
                self._remaining_seconds()
                if active_proxy:raise ProxyConnectionError('16688 proxy disconnected before response') from None
                raise
            self._remaining_seconds()
            if on_status:
                on_status(response.status)
            headers = {key.casefold(): header_value for key, header_value in response.getheaders()}
            if skip_520_body and response.status == 520:
                return PinnedResponse(520, headers, b'', connect_latency_ms)
            if 300 <= response.status < 400:
                raise ValueError("source redirects are not followed")
            try:
                content_length = int(headers.get("content-length") or 0)
            except (TypeError, ValueError):
                content_length = 0
            limit = min(self.max_response_bytes, self.remaining_bytes)
            if content_length > limit:
                raise ValueError("source response exceeds size limit")
            chunks: list[bytes] = []
            response_total = 0
            while True:
                tls_socket.settimeout(min(self.request_timeout, self._remaining_seconds()))
                read_size = min(64 * 1024, self.max_response_bytes - response_total + 1, self.remaining_bytes + 1)
                if read_size <= 0:
                    raise ValueError("source response exceeds total size limit")
                # read() may wait for the entire requested buffer. read1()
                # delivers available stream data so first-text timing is real.
                chunk = response.read1(read_size) if on_chunk else response.read(read_size)
                self._remaining_seconds()
                if not chunk:
                    if response.length is not None and response.length > 0:
                        # read1() can return EOF with a declared body still
                        # outstanding. Do not accept a truncated response.
                        raise http.client.IncompleteRead(b"", response.length)
                    break
                response_total += len(chunk)
                self.remaining_bytes -= len(chunk)
                if response_total > self.max_response_bytes:
                    raise ValueError("source response exceeds size limit")
                if self.remaining_bytes < 0:
                    raise ValueError("source response exceeds total size limit")
                chunks.append(chunk)
                if on_chunk:
                    on_chunk(chunk)
            return PinnedResponse(response.status, headers, b"".join(chunks), connect_latency_ms)
        finally:
            if response is not None:
                response.close()
            if tls_socket is not None:
                tls_socket.close()
            else:
                raw_socket.close()

    def get(self, value: object, *, accept: str, headers: dict[str, str] | None = None) -> PinnedResponse:
        return self._request(value, method="GET", accept=accept, extra_headers=headers)

    def post_json(
        self,
        value: object,
        payload: dict[str, Any],
        *,
        accept: str = "application/json",
        headers: dict[str, str] | None = None,
        on_chunk: Callable[[bytes], None] | None = None,
    ) -> PinnedResponse:
        body = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        return self._request(
            value,
            method="POST",
            accept=accept,
            body=body,
            content_type="application/json",
            extra_headers=headers,
            on_chunk=on_chunk,
        )
