"""30-day public health history and derived incidents for one relay station.

Follows the live rollup semantics in ``relay_monitor.relay_health``: only the
station's current monitor revision counts, configuration diagnostics are
excluded from availability, and candy/latency figures use the current
benchmark version only. Nothing upstream-specific (base URL, key, raw
response) is read or returned.
"""
from __future__ import annotations

from collections import Counter
from datetime import datetime, timedelta, timezone
from statistics import median

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..core.config import get_settings
from ..models import RelayProbeResult, RelayStation
from ..schemas import RelayHistoryDayOut, RelayHistoryOut, RelayIncidentOut
from .catalog import _BoundedTTLCache, _engine_cache_key
from .relay_benchmark import CACHE_BENCHMARK_VERSIONS
from .relay_monitor import DIAGNOSTIC_STATUSES

HISTORY_DAYS = 30
HISTORY_TTL_SECONDS = 300
MAX_INCIDENTS = 20
MIN_INCIDENT_PROBES = 2
# Hourly probes give ~720 rows; the cap only bounds manual-probe bursts.
MAX_HISTORY_ROWS = 5000
CST = timezone(timedelta(hours=8))

_history_cache = _BoundedTTLCache(maxsize=256)


def clear_relay_history_cache() -> None:
    _history_cache.clear()


def _utc(value: datetime) -> datetime:
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)


def _rate(part: int, whole: int) -> float | None:
    return round(part / whole * 100, 2) if whole else None


def _p50(values: list[int]) -> int | None:
    return round(median(values)) if values else None


def _status_class(code: int | None) -> str | None:
    return f"{code // 100}xx" if code is not None and 100 <= code <= 599 else None


def _incidents(probes: list, failed, kind: str) -> list[RelayIncidentOut]:
    """Runs of >= MIN_INCIDENT_PROBES consecutive failures in chronological probes."""
    incidents: list[RelayIncidentOut] = []
    run: list = []

    def close(recovered_at: datetime | None) -> None:
        if len(run) >= MIN_INCIDENT_PROBES:
            statuses = Counter(row.status for row in run) if kind == "outage" else None
            classes = Counter(c for c in (_status_class(row.http_status) for row in run) if c) if kind == "outage" else None
            incidents.append(RelayIncidentOut(
                kind=kind,
                started_at=_utc(run[0].checked_at),
                last_failed_at=_utc(run[-1].checked_at),
                ended_at=recovered_at,
                ongoing=recovered_at is None,
                probe_count=len(run),
                status=statuses.most_common(1)[0][0] if statuses else None,
                http_status_class=classes.most_common(1)[0][0] if classes else None,
            ))
        run.clear()

    for row in probes:
        if failed(row):
            run.append(row)
        elif run:
            close(_utc(row.checked_at))
    if run:
        close(None)
    return incidents


def build_relay_history(db: Session, station: RelayStation, *, now: datetime | None = None) -> RelayHistoryOut:
    now = _utc(now or datetime.now(timezone.utc))
    today = now.astimezone(CST).date()
    first_day = today - timedelta(days=HISTORY_DAYS - 1)
    window_start = datetime(first_day.year, first_day.month, first_day.day, tzinfo=CST).astimezone(timezone.utc)
    rows = list(reversed(db.execute(
        select(
            RelayProbeResult.checked_at, RelayProbeResult.status, RelayProbeResult.http_status,
            RelayProbeResult.latency_ms, RelayProbeResult.first_token_ms,
            RelayProbeResult.benchmark_version, RelayProbeResult.candy_verdict,
        ).where(
            RelayProbeResult.station_id == station.id,
            RelayProbeResult.checked_at >= window_start,
            RelayProbeResult.checked_at <= now,
            RelayProbeResult.revision == station.monitor_revision,
        ).order_by(RelayProbeResult.checked_at.desc(), RelayProbeResult.id.desc()).limit(MAX_HISTORY_ROWS)
    ).all()))

    by_day: dict[str, list] = {}
    for row in rows:
        by_day.setdefault(_utc(row.checked_at).astimezone(CST).date().isoformat(), []).append(row)
    daily: list[RelayHistoryDayOut] = []
    for offset in range(HISTORY_DAYS):
        day = (first_day + timedelta(days=offset)).isoformat()
        day_rows = by_day.get(day, [])
        valid = [row for row in day_rows if row.status not in DIAGNOSTIC_STATUSES]
        successes = sum(row.status == "healthy" for row in valid)
        benchmarks = [row for row in day_rows if row.benchmark_version in CACHE_BENCHMARK_VERSIONS]
        benchmark_successes = [row for row in benchmarks if row.status == "healthy"]
        passed = sum(row.candy_verdict == "passed" for row in benchmarks)
        failed = sum(row.candy_verdict == "failed" for row in benchmarks)
        daily.append(RelayHistoryDayOut(
            date=day,
            sample_count=len(valid),
            success_count=successes,
            diagnostic_count=len(day_rows) - len(valid),
            availability=_rate(successes, len(valid)),
            candy_passed_count=passed,
            candy_failed_count=failed,
            candy_pass_rate=_rate(passed, passed + failed),
            latency_p50_ms=_p50([row.latency_ms for row in benchmark_successes]),
            first_token_p50_ms=_p50([row.first_token_ms for row in benchmark_successes if row.first_token_ms is not None]),
        ))

    # Diagnostics are configuration evidence, not availability: they neither
    # extend nor break an outage. Inconclusive candy answers are likewise skipped.
    outages = _incidents(
        [row for row in rows if row.status not in DIAGNOSTIC_STATUSES],
        lambda row: row.status != "healthy", "outage",
    )
    degradations = _incidents(
        [row for row in rows if row.benchmark_version in CACHE_BENCHMARK_VERSIONS and row.candy_verdict in ("passed", "failed")],
        lambda row: row.candy_verdict == "failed", "candy_degradation",
    )
    incidents = sorted(outages + degradations, key=lambda item: (item.started_at, item.kind), reverse=True)[:MAX_INCIDENTS]
    return RelayHistoryOut(
        station_id=station.id,
        probe_model=station.probe_model or "",
        probe_protocol=station.probe_protocol or "openai",
        days=HISTORY_DAYS,
        window_start=window_start,
        window_end=now,
        daily=daily,
        incidents=incidents,
    )


def cached_relay_history(db: Session, station: RelayStation) -> RelayHistoryOut:
    """Callers must check public visibility first; the cache never bypasses it."""
    if get_settings().public_read_cache_ttl_seconds <= 0:
        return build_relay_history(db, station)
    key = (
        _engine_cache_key(db), station.id, station.monitor_revision,
        station.probe_model, station.probe_protocol,
        datetime.now(CST).date().isoformat(),
    )
    cached, generation = _history_cache.get(key, ttl_seconds=HISTORY_TTL_SECONDS)
    if cached is not None:
        return cached
    history = build_relay_history(db, station)
    _history_cache.put(key, history, expected_generation=generation)
    return history


def public_relay_station(db: Session, station_id: int) -> RelayStation | None:
    """Station visible on the public hub with monitoring on, else None."""
    station = db.get(RelayStation, station_id)
    if (
        station is None or not station.is_enabled or station.review_status != "approved"
        or not station.monitor_enabled
    ):
        return None
    return station
