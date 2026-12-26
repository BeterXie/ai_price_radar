"""Publish only the latest alert report before its notifications are sent."""
from __future__ import annotations

import json
import os
from pathlib import Path

from sqlalchemy import select

from common import CatalogSnapshot, publication_lock
from app.services.snapshot_catalog import read_public_snapshot
from app.services.alert_reports import build_alert_report, public_offer_prices


def load_alert_baseline(events: list, *, output_dir: Path, previous_snapshot_id: int | None) -> tuple[dict, bool]:
    """Reduce the frozen previous catalog to prices before building the next one."""
    previous_prices = {}
    pointer_path = output_dir / "latest.json"
    public_id = previous_snapshot_id
    if pointer_path.is_file():
        public_id = int(json.loads(pointer_path.read_text(encoding="utf-8"))["snapshot_id"])
    recovering = public_id != previous_snapshot_id
    if (events or recovering) and public_id is not None:
        previous_path = output_dir / "v1" / "snapshots" / f"{public_id}.json"
        if previous_path.is_file():
            previous_prices = public_offer_prices(read_public_snapshot(previous_path))
        elif events:
            raise ValueError("Previous public snapshot is unavailable; cannot verify price changes")
    return previous_prices, recovering


def prepare_snapshot_alerts(snapshot: dict, events: list, *, baseline: tuple[dict, bool]) -> dict:
    previous_prices, recovering = baseline
    report = build_alert_report(snapshot, events, previous_prices=previous_prices, compare_all=recovering)
    _encoded_report(report)
    return report


def export_snapshot_alerts(db, snapshot_id: int, events: list, *, output_dir: Path,
                           previous_snapshot_id: int | None = None, prepared_report: dict | None = None) -> dict | None:
    output_dir = Path(output_dir)
    with publication_lock(db):
        current_id = db.scalar(select(CatalogSnapshot.id).where(CatalogSnapshot.published_at.is_not(None))
                               .order_by(CatalogSnapshot.id.desc()).limit(1))
        if current_id != snapshot_id:
            return None
        report = prepared_report
        if report is None:
            baseline = load_alert_baseline(events, output_dir=output_dir, previous_snapshot_id=previous_snapshot_id)
            snapshot = read_public_snapshot(output_dir / "v1" / "snapshots" / f"{snapshot_id}.json")
            report = prepare_snapshot_alerts(snapshot, events, baseline=baseline)
        _write_json(output_dir / "alerts-latest.json", report)
    return report


def _encoded_report(value: dict) -> str:
    content = json.dumps(value, ensure_ascii=False, indent=2)
    if len(content.encode("utf-8")) > 8 * 1024 * 1024:
        raise ValueError("Alert report exceeds the public 8 MiB limit")
    return content


def _write_json(path: Path, value: dict) -> None:
    content = _encoded_report(value)
    temporary = path.with_name(f".tmp_{path.name}_{os.getpid()}")
    try:
        temporary.write_text(content, encoding="utf-8")
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)
