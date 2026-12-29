"""Query-level click popularity for search ranking.

Clicks logged with a search context (``UserActionLog`` rows of type
``offer_click`` whose ``extra_data`` carries ``q``/``position``) are aggregated
per normalized query into weighted clicks per (product_id, item fingerprint)
group. Each click weighs ``min(3, sqrt(position))`` to offset position bias,
and one IP counts at most once per query, group and UTC day.

The aggregation is cached in-process, refreshed at most every
``REFRESH_SECONDS`` and bounded in size. Callers pass already-normalized
queries; ranking only consults it within one relevance tier.
"""
from __future__ import annotations

import math
import threading
import time
from collections import OrderedDict, defaultdict
from datetime import datetime, timedelta, timezone
from typing import Any, Mapping

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import UserActionLog

WINDOW_DAYS = 14
REFRESH_SECONDS = 600.0
MAX_POSITION = 500
MAX_QUERY_LENGTH = 100
MAX_QUERIES = 2000
MAX_GROUPS_PER_QUERY = 200
MAX_ROWS = 200_000
_MAX_ENGINES = 4

Popularity = Mapping[tuple[int, str], float]


def click_weight(position: int) -> float:
    return min(3.0, math.sqrt(position))


def popularity_bucket(weighted_clicks: float) -> int:
    if weighted_clicks <= 0:
        return 0
    return int(math.floor(math.log2(1.0 + weighted_clicks)))


def _as_utc(value: datetime) -> datetime:
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)


def aggregate_click_rows(rows: list[tuple[datetime, Any, str]]) -> dict[str, dict[tuple[int, str], float]]:
    """Aggregate ``(created_at, extra_data, ip_address)`` rows, oldest first."""
    seen: set[tuple[str, int, str, str, str]] = set()
    totals: dict[str, dict[tuple[int, str], float]] = defaultdict(lambda: defaultdict(float))
    for created_at, extra, ip_address in rows:
        if not isinstance(extra, dict):
            continue
        query = extra.get("q")
        position = extra.get("position")
        product_id = extra.get("product_id")
        fingerprint = extra.get("fingerprint")
        if (
            not isinstance(query, str) or not query or len(query) > MAX_QUERY_LENGTH
            or type(position) is not int or not 1 <= position <= MAX_POSITION
            or type(product_id) is not int or not isinstance(fingerprint, str) or not fingerprint
        ):
            continue
        visitor = extra.get("ip_hash") if isinstance(extra.get("ip_hash"), str) else ""
        visitor = visitor or ip_address or ""
        day = _as_utc(created_at).date().isoformat()
        key = (query, product_id, fingerprint, visitor, day)
        if key in seen:
            continue
        seen.add(key)
        totals[query][(product_id, fingerprint)] += click_weight(position)

    ranked_queries = sorted(totals.items(), key=lambda item: (-sum(item[1].values()), item[0]))[:MAX_QUERIES]
    return {
        query: dict(sorted(groups.items(), key=lambda item: (-item[1], item[0]))[:MAX_GROUPS_PER_QUERY])
        for query, groups in ranked_queries
    }


def load_click_popularity(db: Session, *, now: datetime | None = None) -> dict[str, dict[tuple[int, str], float]]:
    since = _as_utc(now or datetime.now(timezone.utc)) - timedelta(days=WINDOW_DAYS)
    rows = list(db.execute(
        select(UserActionLog.created_at, UserActionLog.extra_data, UserActionLog.ip_address)
        .where(
            UserActionLog.action_type == "offer_click",
            UserActionLog.created_at >= since,
            UserActionLog.extra_data["q"].as_string().is_not(None),
        )
        .order_by(UserActionLog.created_at.desc(), UserActionLog.id.desc())
        .limit(MAX_ROWS)
    ))
    rows.reverse()
    return aggregate_click_rows([(row[0], row[1], row[2]) for row in rows])


class _PopularityCache:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._refresh_lock = threading.Lock()
        self._entries: OrderedDict[int, tuple[float, dict[str, dict[tuple[int, str], float]]]] = OrderedDict()

    @staticmethod
    def _engine_key(db: Session) -> int:
        bind = db.get_bind()
        return id(getattr(bind, "engine", bind))

    def _fresh(self, key: int, moment: float):
        entry = self._entries.get(key)
        if entry is not None and moment - entry[0] < REFRESH_SECONDS:
            return entry[1]
        return None

    def get(self, db: Session, *, now: datetime | None = None) -> dict[str, dict[tuple[int, str], float]]:
        key = self._engine_key(db)
        moment = time.monotonic()
        with self._lock:
            data = self._fresh(key, moment)
            stale = self._entries.get(key)
        if data is not None:
            return data
        # One refresh at a time; other requests keep using the previous data.
        if stale is not None and not self._refresh_lock.acquire(blocking=False):
            return stale[1]
        if stale is None:
            self._refresh_lock.acquire()
        try:
            with self._lock:
                data = self._fresh(key, time.monotonic())
            if data is not None:
                return data
            data = load_click_popularity(db, now=now)
            with self._lock:
                self._entries[key] = (time.monotonic(), data)
                self._entries.move_to_end(key)
                while len(self._entries) > _MAX_ENGINES:
                    self._entries.popitem(last=False)
            return data
        finally:
            self._refresh_lock.release()

    def clear(self) -> None:
        with self._lock:
            self._entries.clear()


_cache = _PopularityCache()


def query_popularity(db: Session, normalized_query: str, *, now: datetime | None = None) -> dict[tuple[int, str], float]:
    """Weighted clicks per (product_id, fingerprint) for one normalized query."""
    if not normalized_query:
        return {}
    from ..core.config import get_settings
    if get_settings().catalog_snapshot_dir:
        from .catalog_snapshot import read_query_popularity
        return read_query_popularity(normalized_query)
    return _cache.get(db, now=now).get(normalized_query, {})


def clear_search_popularity_cache() -> None:
    _cache.clear()
