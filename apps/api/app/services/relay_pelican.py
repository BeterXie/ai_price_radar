"""Periodic and on-demand Pelican 2D SVG animation tests for relay stations."""
from __future__ import annotations

import asyncio
from concurrent.futures import ThreadPoolExecutor
import json
import logging
import threading
import time
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from http.client import HTTPException
from urllib.parse import quote

from sqlalchemy import delete, func, nulls_first, or_, select, tuple_, update
from sqlalchemy.orm import Session

from ..models import RelayPelicanResult, RelayStation
from ..schemas import RelayPelicanArtworkSummary
from .credential_crypto import decrypt_secret
from .relay_benchmark import (
    PELICAN_FULL_PROMPT,
    PELICAN_MAX_HTML_BYTES,
    PELICAN_PROMPT,
    extract_pelican_html,
)
from .relay_probe_metrics import ProbeStream, completion_text, output_truncated

logger = logging.getLogger(__name__)

PELICAN_INTERVAL = timedelta(hours=1)
PELICAN_MANUAL_COOLDOWN = timedelta(seconds=60)
PELICAN_MAX_KEEP_PER_STATION = 12
PELICAN_MAX_FAILURES_KEEP = 4
PELICAN_RETENTION = timedelta(days=7)
PELICAN_MAX_STREAM_BYTES = 8 * 1024 * 1024
PELICAN_MAX_TASK_SECONDS = 480
PELICAN_REQUEST_TIMEOUT = 120
PELICAN_CONCURRENCY = 4


@dataclass(frozen=True)
class PelicanTarget:
    id: int
    monitor_revision: int
    base_url: str
    probe_protocol: str
    probe_model: str
    encrypted_api_key: str


@dataclass
class PelicanMeasurement:
    status: str
    latency_ms: int = 0
    http_status: int | None = None
    first_token_ms: int | None = None
    response_html: str = ""
    error_code: str | None = None


def _pelican_max_tokens(model: str) -> int:
    lower = (model or "").lower()
    if "deepseek" in lower or "3.5-haiku" in lower or "3-5-haiku" in lower or "haiku-2024" in lower:
        return 8192
    return 16384


def _pelican_request(station: RelayStation | PelicanTarget, key: str) -> tuple[str, dict, dict]:
    base = station.base_url.rstrip("/")
    model = station.probe_model
    max_tokens = _pelican_max_tokens(model)
    if station.probe_protocol == "anthropic":
        base = base if base.endswith("/v1") else base + "/v1"
        return base + "/messages", {
            "model": model,
            "max_tokens": max_tokens,
            "stream": True,
            "messages": [{"role": "user", "content": [{"type": "text", "text": PELICAN_FULL_PROMPT}]}],
        }, {"x-api-key": key, "anthropic-version": "2023-06-01"}
    if station.probe_protocol == "gemini":
        base = base if base.endswith(("/v1beta", "/v1")) else base + "/v1beta"
        model = model.removeprefix("models/")
        return base + "/models/" + quote(model, safe="") + ":streamGenerateContent?alt=sse", {
            "contents": [{"parts": [{"text": PELICAN_FULL_PROMPT}]}],
            "generationConfig": {"maxOutputTokens": max_tokens},
        }, {"x-goog-api-key": key}
    base = base if base.endswith("/v1") else base + "/v1"
    # Deliberately omit prompt_cache_key so upstream pools sample naturally
    # instead of sticky-pinning every drawing to a single pool account.
    return base + "/chat/completions", {
        "model": model,
        "max_tokens": max_tokens,
        "stream": True,
        "messages": [{"role": "user", "content": PELICAN_FULL_PROMPT}],
    }, {"Authorization": "Bearer " + key}


def _measure_pelican(station: RelayStation | PelicanTarget, key: str, *, client=None) -> PelicanMeasurement:
    """Run one bounded streaming drawing call; never persist raw exceptions."""
    from price_radar_http import PinnedHTTPSClient

    started = time.monotonic()
    http_status = None
    first_token_ms = None
    answer = ""
    answer_truncated = False
    error_code = None
    try:
        if not (key and station.base_url and station.probe_model):
            status = "config_error"
            error_code = "config_error"
        else:
            url, payload, headers = _pelican_request(station, key)
            started = time.monotonic()
            client = client or PinnedHTTPSClient(
                max_response_bytes=PELICAN_MAX_STREAM_BYTES,
                max_task_bytes=PELICAN_MAX_STREAM_BYTES,
                max_task_seconds=PELICAN_MAX_TASK_SECONDS,
                request_timeout=PELICAN_REQUEST_TIMEOUT,
            )
            stream = ProbeStream(station.probe_protocol, time.monotonic(), max_answer_chars=PELICAN_MAX_HTML_BYTES)
            response = client.post_json(url, payload, headers=headers, accept="text/event-stream", on_chunk=stream.feed)
            http_status = response.status_code
            if http_status in (401, 403):
                status, error_code = "credential_error", "credential_error"
            elif http_status in (400, 404, 405, 422):
                status, error_code = "config_error", "config_error"
            elif http_status == 429:
                status, error_code = "rate_limited", "rate_limited"
            elif 200 <= http_status < 300:
                try:
                    content_type = response.headers.get("content-type", "").split(";", 1)[0].strip().lower()
                    if content_type == "text/event-stream":
                        stream.finish()
                        if stream.healthy:
                            status = "healthy"
                            first_token_ms = stream.first_token_ms
                            answer = stream.answer
                            answer_truncated = stream.answer_truncated
                        else:
                            status, error_code = "invalid_response", "stream_incomplete"
                    else:
                        body = json.loads(response.body)
                        answer = completion_text(station.probe_protocol, body) if isinstance(body, dict) and not body.get("error") else ""
                        if answer.strip():
                            status = "healthy"
                            answer_truncated = output_truncated(station.probe_protocol, body)
                        else:
                            status, error_code = "invalid_response", "empty_output"
                except (ValueError, TypeError, RecursionError):
                    status, error_code = "invalid_response", "invalid_json"
            else:
                status, error_code = "unhealthy", f"http_{http_status}"
    except TimeoutError:
        status, error_code = "timeout", "timeout"
    except ValueError as exc:
        if "size limit" in str(exc).lower():
            status, error_code = "invalid_response", "too_large"
        else:
            status, error_code = "connection_error", "connection_error"
    except (OSError, HTTPException):
        status, error_code = "connection_error", "connection_error"
    except RuntimeError:
        status, error_code = "credential_error", "credential_error"

    latency_ms = max(0, round((time.monotonic() - started) * 1000))
    response_html = ""
    if status == "healthy":
        # Never persist or publicly expose upstream responses that echo our API key.
        if key and key in answer:
            status = "invalid_response"
            error_code = "credential_echo"
        else:
            extracted, extract_err = extract_pelican_html(answer, truncated=answer_truncated)
            if extracted is not None and (not key or key not in extracted):
                response_html = extracted
            else:
                status = "invalid_response"
                error_code = "credential_echo" if (extracted is not None and key and key in extracted) else (extract_err or "no_html")
    return PelicanMeasurement(
        status=status,
        latency_ms=latency_ms,
        http_status=http_status,
        first_token_ms=first_token_ms,
        response_html=response_html,
        error_code=error_code,
    )


def _prune_station_pelican(db: Session, station_id: int, revision: int) -> None:
    keep_healthy = list(db.scalars(
        select(RelayPelicanResult.id)
        .where(
            RelayPelicanResult.station_id == station_id,
            RelayPelicanResult.revision == revision,
            RelayPelicanResult.status == "healthy",
            RelayPelicanResult.response_html != "",
        )
        .order_by(RelayPelicanResult.checked_at.desc(), RelayPelicanResult.id.desc())
        .limit(PELICAN_MAX_KEEP_PER_STATION)
    ))
    keep_failed = list(db.scalars(
        select(RelayPelicanResult.id)
        .where(
            RelayPelicanResult.station_id == station_id,
            RelayPelicanResult.revision == revision,
            or_(RelayPelicanResult.status != "healthy", RelayPelicanResult.response_html == ""),
        )
        .order_by(RelayPelicanResult.checked_at.desc(), RelayPelicanResult.id.desc())
        .limit(PELICAN_MAX_FAILURES_KEEP)
    ))
    keep_ids = set(keep_healthy) | set(keep_failed)
    stmt = delete(RelayPelicanResult).where(
        RelayPelicanResult.station_id == station_id,
        RelayPelicanResult.revision == revision,
    )
    if keep_ids:
        stmt = stmt.where(RelayPelicanResult.id.notin_(keep_ids))
    db.execute(stmt)


def probe_pelican_relay(db: Session, station: RelayStation | PelicanTarget, *, client=None) -> RelayPelicanResult | None:
    """Run one Pelican drawing test and persist the bounded result."""
    if isinstance(station, PelicanTarget):
        exists = db.scalar(select(RelayStation.id).where(
            RelayStation.id == station.id,
            RelayStation.monitor_revision == station.monitor_revision,
            RelayStation.is_enabled.is_(True),
            RelayStation.review_status == "approved",
            RelayStation.monitor_enabled.is_(True),
        ))
        # Release the read transaction before long streaming network I/O.
        db.rollback()
        if exists is None:
            return None
    checked_at = datetime.now(timezone.utc)
    try:
        key = decrypt_secret(station.encrypted_api_key)
        measured = _measure_pelican(station, key, client=client)
    except RuntimeError:
        measured = PelicanMeasurement("credential_error", error_code="credential_error")

    # Re-verify station existence/revision and serialize pruning per station row
    # so concurrent probes cannot prune each other's newly committed artworks and
    # a station deleted or reconfigured mid-request never fails FK or writes stale rev.
    lock_stmt = select(RelayStation.id).where(
        RelayStation.id == station.id,
        RelayStation.monitor_revision == station.monitor_revision,
    )
    if isinstance(station, PelicanTarget):
        lock_stmt = lock_stmt.where(
            RelayStation.is_enabled.is_(True),
            RelayStation.review_status == "approved",
            RelayStation.monitor_enabled.is_(True),
        )
    if db.bind is not None and db.bind.dialect.name in ("postgresql", "postgres"):
        lock_stmt = lock_stmt.with_for_update()
    if db.scalar(lock_stmt) is None:
        db.rollback()
        return None

    result = RelayPelicanResult(
        station_id=station.id,
        revision=station.monitor_revision,
        checked_at=checked_at,
        status=measured.status,
        http_status=measured.http_status,
        latency_ms=measured.latency_ms,
        first_token_ms=measured.first_token_ms,
        probe_model=station.probe_model,
        prompt=PELICAN_PROMPT,
        response_html=measured.response_html,
        error_code=measured.error_code,
    )
    db.add(result)
    db.flush()
    _prune_station_pelican(db, station.id, station.monitor_revision)
    db.commit()
    from .relay_snapshot import request_relay_snapshot
    request_relay_snapshot()
    return result


def claim_pelican_probe(db: Session, station_id: int, *, manual: bool = False) -> PelicanTarget | None:
    now = datetime.now(timezone.utc)
    threshold = now + PELICAN_INTERVAL - PELICAN_MANUAL_COOLDOWN if manual else now
    claimed = db.execute(update(RelayStation).where(
        RelayStation.id == station_id,
        RelayStation.is_enabled.is_(True),
        RelayStation.review_status == "approved",
        RelayStation.monitor_enabled.is_(True),
        or_(RelayStation.next_pelican_at.is_(None), RelayStation.next_pelican_at <= threshold),
    ).values(next_pelican_at=now + PELICAN_INTERVAL).returning(
        RelayStation.id,
        RelayStation.monitor_revision,
        RelayStation.base_url,
        RelayStation.probe_protocol,
        RelayStation.probe_model,
        RelayStation.encrypted_api_key,
    ).execution_options(synchronize_session=False)).mappings().one_or_none()
    target = PelicanTarget(**claimed) if claimed else None
    db.commit()
    return target


def _utc(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


def relay_pelican_summary(db: Session, station: RelayStation, now: datetime) -> dict:
    return relay_pelican_summaries(db, [station], now)[station.id]


def relay_pelican_summaries(db: Session, stations: list[RelayStation], now: datetime) -> dict[int, dict]:
    """Return lightweight artwork metadata without reading response_html bodies."""
    if not stations:
        return {}
    cutoff = now - PELICAN_RETENTION
    keys = [(station.id, station.monitor_revision) for station in stations]
    scope = tuple_(RelayPelicanResult.station_id, RelayPelicanResult.revision).in_(keys)
    rank = func.row_number().over(
        partition_by=RelayPelicanResult.station_id,
        order_by=(RelayPelicanResult.checked_at.desc(), RelayPelicanResult.id.desc()),
    ).label("rank")
    healthy = (
        select(
            RelayPelicanResult.station_id,
            RelayPelicanResult.id,
            RelayPelicanResult.checked_at,
            RelayPelicanResult.latency_ms,
            RelayPelicanResult.first_token_ms,
            RelayPelicanResult.probe_model,
            rank,
        )
        .where(
            scope,
            RelayPelicanResult.status == "healthy",
            RelayPelicanResult.response_html != "",
            RelayPelicanResult.checked_at >= cutoff,
            RelayPelicanResult.checked_at <= now,
        )
    ).subquery()
    healthy_rows = db.execute(select(healthy).where(
        healthy.c.rank <= PELICAN_MAX_KEEP_PER_STATION,
    ).order_by(healthy.c.station_id, healthy.c.rank)).all()
    latest_query = (
        select(
            RelayPelicanResult.station_id,
            RelayPelicanResult.status,
            RelayPelicanResult.error_code,
            RelayPelicanResult.checked_at,
            rank,
        )
        .where(scope)
    ).subquery()
    latest_by_station = {row.station_id: row for row in db.execute(
        select(latest_query).where(latest_query.c.rank == 1),
    )}
    by_id = {station.id: station for station in stations}
    artworks: dict[int, list[RelayPelicanArtworkSummary]] = {station.id: [] for station in stations}
    for row in healthy_rows:
        artworks[row.station_id].append(RelayPelicanArtworkSummary(
            id=row.id,
            checked_at=_utc(row.checked_at),
            latency_ms=row.latency_ms,
            first_token_ms=row.first_token_ms,
            probe_model=row.probe_model or by_id[row.station_id].probe_model,
        ))
    summaries = {}
    for station in stations:
        latest = latest_by_station.get(station.id)
        summaries[station.id] = {
            "pelican_artworks": artworks[station.id],
            "pelican_latest_status": latest.status if latest else None,
            "pelican_latest_error": latest.error_code if latest else None,
            "pelican_latest_at": _utc(latest.checked_at) if latest else None,
            "pelican_sample_count": len(artworks[station.id]),
        }
    return summaries


def get_visible_pelican_artwork(db: Session, station: RelayStation, artwork_id: int) -> RelayPelicanResult | None:
    """Fetch one artwork only if it is inside the station's visible window."""
    now = datetime.now(timezone.utc)
    cutoff = now - PELICAN_RETENTION
    visible_ids = list(db.scalars(
        select(RelayPelicanResult.id)
        .where(
            RelayPelicanResult.station_id == station.id,
            RelayPelicanResult.revision == station.monitor_revision,
            RelayPelicanResult.status == "healthy",
            RelayPelicanResult.response_html != "",
            RelayPelicanResult.checked_at >= cutoff,
            RelayPelicanResult.checked_at <= now,
        )
        .order_by(RelayPelicanResult.checked_at.desc(), RelayPelicanResult.id.desc())
        .limit(PELICAN_MAX_KEEP_PER_STATION)
    ))
    if artwork_id not in visible_ids:
        return None
    return db.get(RelayPelicanResult, artwork_id)


def run_due_pelican_probes(
    session_factory,
    stop_event: threading.Event | None = None,
    *,
    max_workers: int | None = None,
) -> None:
    if stop_event is not None and stop_event.is_set():
        return
    now = datetime.now(timezone.utc)
    with session_factory() as db:
        dialect = db.bind.dialect.name if db.bind is not None else ""
        ids = list(db.scalars(select(RelayStation.id).where(
            RelayStation.is_enabled.is_(True),
            RelayStation.review_status == "approved",
            RelayStation.monitor_enabled.is_(True),
            or_(RelayStation.next_pelican_at.is_(None), RelayStation.next_pelican_at <= now),
        ).order_by(nulls_first(RelayStation.next_pelican_at.asc()), RelayStation.id.asc()).limit(100)))

    def _run_station(station_id: int) -> None:
        try:
            with session_factory() as db:
                target = claim_pelican_probe(db, station_id)
                if target is not None:
                    probe_pelican_relay(db, target)
        except Exception as exc:
            # Isolate per-station failures and never log upstream bodies or credentials.
            logger.error("Relay Pelican probe failed for station_id=%s (%s)", station_id, type(exc).__name__)

    if len(ids) <= 1:
        workers = 1
    elif max_workers is not None:
        workers = max(1, min(max_workers, len(ids)))
    elif dialect == "sqlite":
        workers = 1
    else:
        workers = min(PELICAN_CONCURRENCY, len(ids))

    if workers <= 1:
        for station_id in ids:
            if stop_event is not None and stop_event.is_set():
                return
            _run_station(station_id)
    else:
        pending = iter(ids)
        pending_lock = threading.Lock()

        def _worker() -> None:
            while True:
                if stop_event is not None and stop_event.is_set():
                    return
                with pending_lock:
                    station_id = next(pending, None)
                if station_id is None:
                    return
                _run_station(station_id)

        with ThreadPoolExecutor(max_workers=workers, thread_name_prefix="relay-pelican") as pool:
            futures = [pool.submit(_worker) for _ in range(workers)]
            for future in futures:
                future.result()

    if stop_event is not None and stop_event.is_set():
        return
    with session_factory() as db:
        db.execute(delete(RelayPelicanResult).where(RelayPelicanResult.checked_at < now - PELICAN_RETENTION))
        db.commit()


async def relay_pelican_loop(session_factory, stop_event: threading.Event | None = None) -> None:
    while stop_event is None or not stop_event.is_set():
        try:
            await asyncio.to_thread(run_due_pelican_probes, session_factory, stop_event)
        except Exception:
            # Never log upstream exceptions: credentials may appear in their message.
            logger.error("Relay Pelican cycle failed; will retry next cycle")
        if stop_event is not None and stop_event.is_set():
            break
        await asyncio.sleep(60)
