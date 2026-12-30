"""One definition of public stock availability.

Both positive and negative observations expire to 库存待确认. Keep the
original observation for audit and ordering. A last-known zero never gains
visibility in price sorts just because it aged out.

This module has no database or settings imports so the publisher pipeline can
reuse it; callers pass the cutoff they computed from their own configuration.
"""
from __future__ import annotations

import math
import os
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import and_, case

STOCK_CONFIRM_HOURS_ENV = "STOCK_CONFIRM_HOURS"
DEFAULT_STOCK_CONFIRM_HOURS = 3.0
MAX_STOCK_CONFIRM_HOURS = 24 * 30

IN_STOCK = "in_stock"
OUT_OF_STOCK = "out_of_stock"
UNCONFIRMED = "unconfirmed"


def stock_confirm_hours_from_env() -> float:
    """Parse ``STOCK_CONFIRM_HOURS`` the same way for every process."""
    raw = os.getenv(STOCK_CONFIRM_HOURS_ENV, "").strip()
    try:
        hours = float(raw) if raw else DEFAULT_STOCK_CONFIRM_HOURS
    except ValueError:
        return DEFAULT_STOCK_CONFIRM_HOURS
    if not math.isfinite(hours) or not 0 < hours <= MAX_STOCK_CONFIRM_HOURS:
        return DEFAULT_STOCK_CONFIRM_HOURS
    return hours


def as_utc(value: datetime) -> datetime:
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)


def stock_confirm_cutoff(hours: float, reference: datetime | None = None) -> datetime:
    return as_utc(reference or datetime.now(timezone.utc)) - timedelta(hours=hours)


def stock_state(stock_status: str | None, observed_at: datetime | None, cutoff: datetime) -> str:
    """Only explicit inventory observations expire. Delistings stay delisted."""
    if stock_status not in (IN_STOCK, OUT_OF_STOCK):
        return stock_status or "unknown"
    if observed_at is None or as_utc(observed_at) < cutoff:
        return UNCONFIRMED
    return stock_status


def is_stock_available(stock_status: str | None, observed_at: datetime | None, cutoff: datetime) -> bool:
    return stock_state(stock_status, observed_at, cutoff) == IN_STOCK


def stock_rank(stock_status: str | None, observed_at: datetime | None, cutoff: datetime) -> int:
    """0 = confirmed in stock, 1 = 库存待确认, 2 = sold out or unknown."""
    if stock_status != IN_STOCK:
        return 2
    return 0 if is_stock_available(stock_status, observed_at, cutoff) else 1


def available_clause(status_column: Any, observed_column: Any, cutoff: datetime):
    """SQL counterpart of :func:`is_stock_available`."""
    return and_(status_column == IN_STOCK, observed_column >= cutoff)


def stock_rank_clause(status_column: Any, observed_column: Any, cutoff: datetime):
    """SQL counterpart of :func:`stock_rank`."""
    return case(
        (available_clause(status_column, observed_column, cutoff), 0),
        (status_column == IN_STOCK, 1),
        else_=2,
    )
