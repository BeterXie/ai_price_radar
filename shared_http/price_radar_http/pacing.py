"""Shared process-level pacing for the explicitly configured collection origin."""
from contextlib import contextmanager
import json
import math
import os
from pathlib import Path
import threading
import time
from .platform_16688 import HOSTS

_LANE_LOCK = threading.Lock()
_LANE_LAST_REQUEST: dict[str, float] = {}


class OriginCoolingDown(Exception):
    """Local pacing, not proof that a source is invalid."""


class PacingStorageError(OriginCoolingDown):
    """Local infrastructure fault; collectors must abort the batch."""


def _persist(root, state):
    try:
        temporary = root / f"16688.{os.getpid()}.{threading.get_ident()}.tmp"
        with temporary.open('w') as stream:
            stream.write(json.dumps(state))
            stream.flush()
            os.fsync(stream.fileno())
        temporary.replace(root / "16688.json")
        if hasattr(os, "O_DIRECTORY"):
            descriptor = os.open(root, os.O_RDONLY | os.O_DIRECTORY)
            try:
                os.fsync(descriptor)
            finally:
                os.close(descriptor)
    except OSError as exc:
        raise PacingStorageError("16688 local pacing storage unavailable") from exc


def _read_state(root: Path) -> dict[str, float]:
    state_path = root / "16688.json"
    try:
        state = json.loads(state_path.read_text()) if state_path.exists() else {}
        if not isinstance(state, dict) or any(type(value) not in (float, int) or not math.isfinite(value) for value in state.values()):
            raise ValueError("invalid pacing state")
        return state
    except (ValueError, OSError) as exc:
        raise PacingStorageError("16688 pacing state unavailable; retry later") from exc


def _pool_interval() -> float:
    raw = os.getenv("COLLECTOR_16688_POOL_INTERVAL", "1.0").strip()
    try:
        value = float(raw or "1.0")
    except ValueError:
        value = 1.0
    return max(0.5, min(10.0, value))


def _record_global_cooldown(root: Path, duration: float = 15 * 60) -> None:
    try:
        root.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise PacingStorageError("16688 local pacing storage unavailable") from exc
    if hasattr(os, "name") and os.name == "nt":
        state = _read_state(root)
        state["blocked_until"] = time.time() + duration
        _persist(root, state)
        return
    import fcntl
    try:
        lock_file = (root / "16688.lock").open("a+")
    except OSError as exc:
        raise PacingStorageError("16688 local pacing storage unavailable") from exc
    with lock_file as lock:
        fcntl.flock(lock.fileno(), fcntl.LOCK_EX)
        state = _read_state(root)
        state["blocked_until"] = time.time() + duration
        _persist(root, state)


def reset_lane_pacing() -> None:
    """Clear per-lane in-process request timestamps (used by tests)."""
    with _LANE_LOCK:
        _LANE_LAST_REQUEST.clear()


@contextmanager
def origin_budget(host: str, timeout: float = 45, *, lane: str = ""):
    directory = os.getenv("COLLECTOR_RATE_DIR", "")
    if not directory or host.casefold() not in HOSTS:
        yield lambda status, **kwargs: None
        return
    root = Path(directory)
    if lane:
        try:
            root.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            raise PacingStorageError("16688 local pacing storage unavailable") from exc
        deadline = time.monotonic() + min(10.0, timeout)
        state = _read_state(root)
        now = time.time()
        if state.get("blocked_until", 0) > now:
            raise OriginCoolingDown("16688 cooling down; retry after 15 minutes")
        interval = _pool_interval()
        with _LANE_LOCK:
            last_req = _LANE_LAST_REQUEST.get(lane, 0.0)
            delay = min(interval, max(0.0, last_req + interval - now))
            target_ts = now + delay
            _LANE_LAST_REQUEST[lane] = target_ts
        if delay:
            if delay > deadline - time.monotonic():
                raise OriginCoolingDown("16688 pacing deadline exceeded")
            time.sleep(delay)
            # Re-check global cooldown after waiting in case another lane tripped it.
            if _read_state(root).get("blocked_until", 0) > time.time():
                raise OriginCoolingDown("16688 cooling down; retry after 15 minutes")

        def pool_status_received(status, *, allow_failover=False):
            with _LANE_LOCK:
                _LANE_LAST_REQUEST[lane] = time.time()
            if status in (0, 403, 429, 520) and not (status == 520 and allow_failover):
                _record_global_cooldown(root)
                detail = f'response {status}' if status else 'proxy unavailable'
                raise OriginCoolingDown(f"16688 {detail}; cooling down")

        yield pool_status_received
        return
    import fcntl
    try:
        root.mkdir(parents=True, exist_ok=True)
        lock_file = (root / "16688.lock").open("a+")
    except OSError as exc:
        raise PacingStorageError("16688 local pacing storage unavailable") from exc
    # A fixed filename avoids arbitrary paths from upstream DNS names.
    with lock_file as lock:
        deadline = time.monotonic() + min(10.0, timeout)
        while True:
            try:
                fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if time.monotonic() >= deadline:
                    raise OriginCoolingDown("16688 pacing busy; retry after 15 minutes")
                time.sleep(min(.1, max(0, deadline-time.monotonic())))
            except OSError as exc:
                raise PacingStorageError("16688 local pacing lock unavailable") from exc
        state = _read_state(root)
        now = time.time()
        if state.get("blocked_until", 0) > now:
            raise OriginCoolingDown("16688 cooling down; retry after 15 minutes")
        interval = 5.0 if os.getenv('COLLECTOR_16688_PROXY_KEY_FILE') else 2.0
        delay = min(interval, max(0.0, state.get("last_request", 0) + interval - now))
        if delay:
            if delay > deadline-time.monotonic():
                raise OriginCoolingDown("16688 pacing deadline exceeded")
            time.sleep(delay)
        state["last_request"] = time.time()
        _persist(root, state)
        def status_received(status, *, allow_failover=False):
            state['last_request'] = time.time()
            if status in (0, 403, 429, 520) and not (status == 520 and allow_failover):
                state["blocked_until"] = time.time() + 15 * 60
                _persist(root, state)
                detail = f'response {status}' if status else 'proxy unavailable'
                raise OriginCoolingDown(f"16688 {detail}; cooling down")
            _persist(root, state)
        yield status_received
