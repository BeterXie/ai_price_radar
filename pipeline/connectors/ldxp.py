from __future__ import annotations

import sqlite3
from collections.abc import Iterable
from pathlib import Path
from typing import Any

from .base import validate_record


name = "ldxp"


def load_records(source: str | Path) -> Iterable[dict[str, Any]]:
    path = Path(source)
    source_uri = f"{path.resolve().as_uri()}?mode=ro"
    conn = sqlite3.connect(source_uri, uri=True)
    conn.row_factory = sqlite3.Row
    try:
        candidate_columns = {row[1] for row in conn.execute("PRAGMA table_info(candidates)")}
        intake_id = "c.intake_id" if "intake_id" in candidate_columns else "NULL AS intake_id"
        intake_attempt_count = (
            "c.intake_attempt_count" if "intake_attempt_count" in candidate_columns else "NULL AS intake_attempt_count"
        )
        rows = conn.execute(
            f"""
            SELECT m.*, c.status AS shop_status, c.source_score, c.last_success_at,
                   c.consecutive_failures, c.scanned_at, {intake_id}, {intake_attempt_count}
            FROM matches m
            LEFT JOIN candidates c ON c.token = m.token
            ORDER BY m.collected_at
            """
        )
        for row in rows:
            record = dict(row)
            record["source_platform"] = "ldxp"
            yield validate_record(record)
    finally:
        conn.close()


def load_scanned_shop_states(source: str | Path) -> tuple[set[str], set[str]]:
    """Return (authoritative_tokens, closed_tokens) scanned in an LDXP SQLite DB.

    Only shops with definitive scan outcomes (success/empty_shop/no_match/closed)
    are authoritative for 0-match stale offer pruning; pending/challenge/error shops
    are excluded so transient failures never wipe live offers.
    """
    path = Path(source)
    if not path.is_file():
        return set(), set()
    source_uri = f"{path.resolve().as_uri()}?mode=ro"
    conn = sqlite3.connect(source_uri, uri=True)
    try:
        tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if "candidates" not in tables:
            return set(), set()
        authoritative: set[str] = set()
        closed: set[str] = set()
        rows = conn.execute(
            "SELECT token, status FROM candidates WHERE status IN ('success', 'empty_shop', 'no_match', 'closed')"
        )
        for token, status in rows:
            cleaned = str(token or "").strip()
            if not cleaned:
                continue
            authoritative.add(cleaned)
            if str(status or "").strip().casefold() == "closed":
                closed.add(cleaned)
        return authoritative, closed
    finally:
        conn.close()


def has_candidate_states(source: str | Path) -> bool:
    """Return True when the LDXP SQLite DB tracks candidate scan statuses."""
    path = Path(source)
    if not path.is_file():
        return False
    source_uri = f"{path.resolve().as_uri()}?mode=ro"
    conn = sqlite3.connect(source_uri, uri=True)
    try:
        tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if "candidates" not in tables:
            return False
        row = conn.execute("SELECT 1 FROM candidates LIMIT 1").fetchone()
        return row is not None
    finally:
        conn.close()
