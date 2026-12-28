"""Publish public relay data independently of visitor requests.

One lifespan worker owns publication in the API's single-process deployment.
Committed edits/probes wake it; a periodic rebuild covers expiry, schedules and
out-of-process edits. Atomic replacement preserves the last complete file.
"""
from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from html.parser import HTMLParser
import json
import logging
import os
from pathlib import Path
from tempfile import NamedTemporaryFile
from threading import Event, Lock
import time
from urllib.request import Request, urlopen
from uuid import uuid4

from ..core.config import get_settings
from ..schemas import AdSlotListOut, RelayPageSnapshot, RelayStationListOut
from .promo import AD_SLOTS_ENABLED_KEY, RELAY_HUB_ENABLED_KEY, list_enabled_relay_stations, list_live_ad_slots, setting_enabled

logger = logging.getLogger(__name__)
_changed = Event()
_publishing = Lock()
REBUILD_SECONDS = 60
MAX_SNAPSHOT_BYTES = 4 * 1024 * 1024


def request_relay_snapshot() -> None:
    """Call after commit; failed/rolled-back edits must not become visible."""
    _changed.set()


def build_relay_snapshot(db) -> dict:
    enabled = setting_enabled(db, RELAY_HUB_ENABLED_KEY)
    items = list_enabled_relay_stations(db, summary=True) if enabled else []
    for item in items:
        # Group names/ratios belong in the first view. Long model-ID lists are
        # already available from the visibility-checked, on-demand model route.
        for group in item.model_catalog.group_catalog.groups:
            group.models = None
    ads_enabled = setting_enabled(db, AD_SLOTS_ENABLED_KEY)
    return {
        "relays": RelayStationListOut(items=items, total=len(items), enabled=enabled).model_dump(mode="json"),
        "sponsors": AdSlotListOut(
            items=list_live_ad_slots(db, placement="relay_hub", limit=6) if ads_enabled else [], enabled=ads_enabled,
        ).model_dump(mode="json"),
        "advertise_enabled": setting_enabled(db, "advertise_enabled", default=False),
    }


def publish_relay_snapshot(session_factory) -> RelayPageSnapshot | None:
    directory = get_settings().relay_snapshot_dir
    if not directory:
        return None
    with _publishing:
        destination = Path(directory) / "directory.json"
        previous = None
        try:
            if destination.stat().st_size <= MAX_SNAPSHOT_BYTES:
                previous = RelayPageSnapshot.model_validate_json(destination.read_bytes())
        except (OSError, ValueError):
            pass
        with session_factory() as db:
            payload = build_relay_snapshot(db)
        unchanged = previous is not None and previous.model_dump(
            mode="json", exclude={"schema_version", "revision", "generated_at"},
        ) == payload
        snapshot = RelayPageSnapshot(
            revision=previous.revision if unchanged else uuid4().hex,
            generated_at=datetime.now(timezone.utc), **payload,
        )
        body = snapshot.model_dump_json().encode("utf-8")
        if len(body) > MAX_SNAPSHOT_BYTES:
            raise ValueError("Relay snapshot exceeds size limit")
        destination.parent.mkdir(parents=True, exist_ok=True)
        temporary = None
        try:
            with NamedTemporaryFile(dir=destination.parent, prefix=".relays-", suffix=".tmp", delete=False) as stream:
                temporary = Path(stream.name)
                stream.write(body)
                stream.flush()
                os.fsync(stream.fileno())
            temporary.chmod(0o644)
            os.replace(temporary, destination)
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)
        return snapshot


class SnapshotMetadata(HTMLParser):
    revision = ""

    def handle_starttag(self, tag, attrs):
        values = dict(attrs)
        if tag == "meta" and values.get("name") == "relay-snapshot-revision":
            self.revision = values.get("content", "")


def warm_relay_page(revision: str, *, opener=urlopen) -> None:
    settings = get_settings()
    if not settings.content_revalidate_key:
        raise ValueError("Relay page invalidation key is missing")
    base = settings.content_web_url.rstrip("/")
    request = Request(base + "/api/content/relays", data=b"{}", method="POST", headers={
        "Content-Type": "application/json", "X-Content-Key": settings.content_revalidate_key,
    })
    with opener(request, timeout=5) as response:
        if response.status != 200 or json.load(response).get("ok") is not True:
            raise ValueError("Relay page invalidation failed")
    # Next invalidates lazily. Generate before the next visitor arrives.
    with opener(Request(base + "/relays", headers={"User-Agent": "PriceMemo-Relay-Publisher/1"}), timeout=15) as response:
        html = response.read(8 * 1024 * 1024 + 1)
        if response.status != 200 or len(html) > 8 * 1024 * 1024:
            raise ValueError("Relay page generation failed")
    metadata = SnapshotMetadata()
    metadata.feed(html.decode("utf-8"))
    if metadata.revision != revision:
        raise ValueError("Relay page returned an older snapshot")


async def relay_snapshot_loop(session_factory) -> None:
    snapshot = None
    notified_revision = None
    next_build = next_notify = 0.0
    while True:
        if not get_settings().relay_snapshot_dir:
            await asyncio.sleep(60)
            continue
        if _changed.is_set() or time.monotonic() >= next_build:
            # Clear before building: an edit committed during publication stays queued.
            _changed.clear()
            try:
                snapshot = await asyncio.to_thread(publish_relay_snapshot, session_factory)
                next_build = time.monotonic() + REBUILD_SECONDS
            except Exception as exc:
                logger.warning("Relay snapshot publication pending (%s)", type(exc).__name__)
                next_build = time.monotonic() + 10
        if snapshot and snapshot.revision != notified_revision and time.monotonic() >= next_notify:
            try:
                await asyncio.to_thread(warm_relay_page, snapshot.revision)
                notified_revision = snapshot.revision
            except Exception as exc:
                logger.warning("Relay page warmup pending (%s)", type(exc).__name__)
                next_notify = time.monotonic() + 10
        await asyncio.sleep(2)
