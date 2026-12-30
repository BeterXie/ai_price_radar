"""Scan shops through several browser egress lanes without retrying blocked shops elsewhere.

Each lane owns one browser profile and one egress (direct, or one HTTP proxy) and keeps
the per-process request interval of a single scanner. Lanes only scan; the caller's
``handle_result`` runs on the calling thread so SQLite and intake reporting stay
single-threaded.

Site responses are never routed around: a lane that keeps getting blocked/challenged
stops, a rate limit anywhere stops every lane, and the blocked shop is not re-queued.
Only proxy transport failures (the proxy itself refused or failed the tunnel) switch the
lane to a spare proxy and re-queue that shop once.
"""
from __future__ import annotations

import ipaddress
import json
import logging
import queue
import re
import shutil
import threading
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, Callable, ContextManager, Optional, Protocol, Sequence

from .models import ShopScanResult

BLOCK_STATUSES = frozenset({"blocked", "challenge_required", "rate_limited"})
PROXY_FAILURE_RE = re.compile(
    r"ERR_PROXY|ERR_TUNNEL_CONNECTION_FAILED|ERR_NO_SUPPORTED_PROXIES|ERR_SOCKS|ERR_MANDATORY_PROXY|ERR_INVALID_AUTH_CREDENTIALS",
    re.IGNORECASE,
)
_PROXY_RE = re.compile(r"^(?:http://)?(\d{1,3}(?:\.\d{1,3}){3}):(\d{1,5})/?$")


class Scanner(Protocol):
    def scan_shop(self, candidate: Any, keywords: Sequence[str]) -> ShopScanResult: ...


@dataclass(frozen=True)
class Lane:
    name: str
    proxy: str
    profile_dir: Path
    storage_state: Path


def parse_proxy(value: str) -> Optional[str]:
    """Return ``http://ip:port`` for a public IPv4 HTTP proxy entry, else None."""
    match = _PROXY_RE.match(value.strip())
    if not match:
        return None
    try:
        address = ipaddress.IPv4Address(match.group(1))
    except ipaddress.AddressValueError:
        return None
    port = int(match.group(2))
    if not address.is_global or not 0 < port < 65536:
        return None
    return f"http://{address}:{port}"


def load_proxy_pool(path: Optional[Path]) -> list[str]:
    if not path:
        return []
    proxies: list[str] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        proxy = parse_proxy(line)
        if proxy is None:
            raise ValueError(f"invalid proxy entry in {path.name}")
        if proxy not in proxies:
            proxies.append(proxy)
    return proxies


def _proxy_lane(proxy: str, profile_dir: Path, storage_state: Path, slot: int = 0) -> Lane:
    label = proxy.removeprefix("http://").replace(":", "_")
    root = profile_dir.parent / f"{profile_dir.name}-lanes"
    slot_name = f"slot-{slot}" if slot > 0 else label
    return Lane(f"proxy-{label}", proxy, root / slot_name, root / f"{slot_name}.json")


def build_lanes(
    profile_dir: Path,
    storage_state: Path,
    proxies: Sequence[str],
    workers: int,
    offset: int = 0,
) -> tuple[list[Lane], list[Lane]]:
    """One direct lane plus ``workers - 1`` proxy lanes; the remaining proxies are spares.

    Active proxy lanes reuse bounded ``slot-N`` profile directories so rotating
    through a large proxy pool never accumulates unbounded Chromium caches.
    """
    lanes = [Lane("direct", "", profile_dir, storage_state)]
    if not proxies:
        return lanes, []
    start = offset % len(proxies)
    rotated = list(proxies[start:]) + list(proxies[:start])
    used = max(0, min(workers - 1, len(rotated)))
    active = [_proxy_lane(proxy, profile_dir, storage_state, slot=index + 1) for index, proxy in enumerate(rotated[:used])]
    spares = [_proxy_lane(proxy, profile_dir, storage_state, slot=0) for proxy in rotated[used:]]
    return lanes + active, spares


def seed_lane_state(lane: Lane, verified_state: Path) -> None:
    """Start a new lane from the verified session; never overwrite a lane's own state."""
    if lane.proxy and not lane.storage_state.exists() and verified_state.is_file():
        lane.storage_state.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(verified_state, lane.storage_state)


@dataclass
class LaneSummary:
    circuit_broken: bool
    unscanned: int
    lanes: dict[str, str]


def run_lanes(
    candidates: Sequence[Any],
    lanes: Sequence[Lane],
    spares: list[Lane],
    scanner_factory: Callable[[Lane], ContextManager[Scanner]],
    keywords: Sequence[str],
    handle_result: Callable[[Any, ShopScanResult, str], bool],
    *,
    lane_block_limit: int,
    max_proxy_switches: int = 3,
    logger: logging.Logger,
    priority_file: Optional[Path] = None,
) -> LaneSummary:
    """Scan ``candidates`` across lanes; ``handle_result`` returns True to stop every lane."""
    approved = {row["token"]: row for row in candidates}
    work = {token: (candidate, False) for token, candidate in approved.items()}
    work_lock = threading.Lock()
    running: set[str] = set()
    blocked: set[str] = set()
    handled: set[int] = set()

    def take_next():
        with work_lock:
            if stop.is_set():
                return None
            token = next((key for key in work if key not in running), None)
            if priority_file and priority_file.is_file():
                try:
                    priorities = json.loads(priority_file.read_text(encoding="utf-8"))
                    for rid, requested in priorities:
                        if requested not in approved or rid in handled or requested in running or requested in blocked:
                            continue
                        handled.add(rid)
                        token = requested
                        work.setdefault(token, (approved[token], False))
                        break
                except (OSError, ValueError, TypeError):
                    logger.warning("优先核验列表不可读，继续原扫描顺序")
            if token is None:
                return None
            running.add(token)
            return work.pop(token)
    messages: "queue.Queue[tuple[str, Any, Any, str]]" = queue.Queue()
    stop = threading.Event()
    spare_lock = threading.Lock()

    def next_spare() -> Optional[Lane]:
        with spare_lock:
            return spares.pop(0) if spares else None

    def scan_egress(lane: Lane, switches_left: int) -> tuple[str, Optional[Lane]]:
        consecutive_blocks = 0
        with scanner_factory(lane) as scanner:
            while not stop.is_set():
                task = take_next()
                if task is None:
                    return "done", None
                candidate, retried = task
                result = scanner.scan_shop(candidate, keywords)
                transport_failed = lane.proxy and result.status == "network_error" and PROXY_FAILURE_RE.search(result.error or "")
                with work_lock:
                    if result.status in BLOCK_STATUSES:
                        blocked.add(candidate["token"])
                    if result.status == "rate_limited":
                        stop.set()
                    # Enqueue the result or its single retry before releasing
                    # the token to either the ordinary or priority queue.
                    if transport_failed and not retried:
                        work[candidate["token"]] = (candidate, True)
                    else:
                        messages.put(("result", candidate, result, lane.name))
                    running.discard(candidate["token"])
                if transport_failed:
                    logger.warning("代理出口 %s 连接失败，停用该出口：%s", lane.name, (result.error or "")[:200])
                    replacement = next_spare() if switches_left > 0 else None
                    if replacement is not None:
                        replacement = replace(replacement, profile_dir=lane.profile_dir, storage_state=lane.storage_state)
                        return "proxy_failed", replacement
                    return "no_proxy", None
                if result.status in BLOCK_STATUSES:
                    consecutive_blocks += 1
                    if result.status == "rate_limited" or (lane_block_limit > 0 and consecutive_blocks >= lane_block_limit):
                        return "blocked", None
                else:
                    consecutive_blocks = 0
        return "stopped", None

    def lane_main(lane: Lane) -> None:
        reason = "stopped"
        current: Optional[Lane] = lane
        switches_left = max(0, max_proxy_switches)
        try:
            while current is not None and not stop.is_set():
                reason, nxt = scan_egress(current, switches_left)
                if nxt is not None:
                    switches_left -= 1
                current = nxt
        except Exception as exc:  # A lane failure must not strand the coordinator.
            reason = "failed"
            logger.error("扫描出口 %s 异常：%s: %s", lane.name, type(exc).__name__, exc)
        finally:
            messages.put(("exit", None, reason, lane.name))

    threads = [threading.Thread(target=lane_main, args=(lane,), name=f"ldxp-{lane.name}", daemon=True) for lane in lanes]
    for thread in threads:
        thread.start()
    active = len(threads)
    lane_reasons: dict[str, str] = {}
    stopped_by_policy = False
    while active:
        kind, candidate, payload, lane_name = messages.get()
        if kind == "exit":
            active -= 1
            lane_reasons[lane_name] = payload
            continue
        if handle_result(candidate, payload, lane_name):
            stopped_by_policy = True
            stop.set()
    for thread in threads:
        thread.join()
    unscanned = len(work)
    every_lane_blocked = unscanned > 0 and all(reason in {"blocked", "no_proxy", "failed"} for reason in lane_reasons.values())
    return LaneSummary(stopped_by_policy or every_lane_blocked, unscanned, lane_reasons)
