from __future__ import annotations

import argparse
import json
import logging
import os
import re
import sqlite3
import tempfile
import urllib.parse
from collections.abc import Iterable, Iterator
from contextlib import closing
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from decimal import Decimal
from pathlib import Path

logger = logging.getLogger(__name__)
from typing import Any, Mapping, Sequence

from sqlalchemy import DateTime, bindparam, func, inspect, or_, select, text, update
from sqlalchemy.orm import Session

from common import (
    CatalogSnapshot,
    ImportLockUnavailable,
    Offer,
    OfferBatch,
    RawProduct,
    Shop,
    begin_snapshot,
    ensure_products,
    import_lock,
    publication_lock,
    session_for,
    upsert_offer,
    utcnow,
)
from connectors import acg_faka, dujiao_next, get_connector, kmdian, ldxp, platform_16688, schema_org
from connectors.base import SourceFetchError, SourceUnavailableError
from connectors.ldxp import load_records as load_ldxp_records
from intake_bridge import IntakeBridge
from ldxp_intake import collect_intake_metadata, onboard_published_intakes, published_offer_counts
from offer_staging import prepare_offer_staging


UNREVIEWED_DUJIAO_ENV = "AI_PRICE_RADAR_ALLOW_UNREVIEWED_DUJIAO"
PUBLISHABLE_DUJIAO_STATUSES = ("pending_review", "verified")
STALE_OFFER_HOURS_ENV = "STALE_OFFER_HOURS"
DEFAULT_STALE_OFFER_HOURS = 72
MAX_STALE_OFFER_HOURS = 24 * 30
NO_PRODUCTS_RETRY_INTERVAL = timedelta(hours=1)
# Share the same gate with the legacy Dujiao approval override and result update.
# A temporary empty catalog must not revoke approval, or bypass a later review decision.
PUBLISHABLE_INTAKE_SQL = (
    "detected_platform=source_type AND (status IN ('approved', 'published') OR "
    "(status='no_products' AND approved_at IS NOT NULL "
    "AND COALESCE(finished_at, updated_at, approved_at) <= :retry_before))"
)


@dataclass(frozen=True, slots=True)
class SourceSpec:
    connector: str
    source: str
    intake_ids: tuple[int, ...] = ()


@dataclass(slots=True)
class ImportResult:
    connector: str
    source: str
    total: int = 0
    raw_record_count: int = 0
    classified_offer_count: int = 0
    public_offer_count: int = 0
    created: int = 0
    changed: int = 0
    pruned: int = 0
    offer_ids: set[int] = field(default_factory=set)
    shop_tokens: set[str] = field(default_factory=set)
    new_shop_tokens: set[str] = field(default_factory=set)
    status: str = "imported"
    reason: str | None = None
    retained: int = 0

    def to_dict(self) -> dict[str, int | str]:
        result: dict[str, int | str] = {
            "connector": self.connector,
            "source": self.source,
            "total": self.total,
            "raw_record_count": self.raw_record_count,
            "classified_offer_count": self.classified_offer_count,
            "public_offer_count": self.public_offer_count,
            "created": self.created,
            "changed": self.changed,
            "pruned": self.pruned,
            "status": self.status,
            "retained": self.retained,
        }
        if self.reason is not None:
            result["reason"] = self.reason
        return result


@dataclass(slots=True)
class PublishResult:
    snapshot_id: int
    offer_count: int
    imports: list[ImportResult]


class SourceImportError(RuntimeError):
    pass


MAX_PREPARED_CATALOG_BYTES = 512 * 1024 * 1024


@dataclass(slots=True)
class PreparedSource:
    spec: SourceSpec
    path: Path
    error: SourceUnavailableError | SourceFetchError | None = None
    shop_tokens: set[str] = field(default_factory=set)
    scanned_shop_tokens: set[str] = field(default_factory=set)
    scanned_shop_tokens_authoritative: bool = False
    closed_shop_tokens: set[str] = field(default_factory=set)
    previous_shop_token: str | None = None

    def records(self) -> Iterator[dict[str, Any]]:
        if self.error is not None:
            raise self.error
        with self.path.open(encoding="utf-8") as stream:
            for line in stream:
                yield json.loads(line)


def _prepared_json_value(value: Any) -> str:
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, Decimal):
        return str(value)
    raise TypeError(f"unsupported connector record value: {type(value).__name__}")


def _prepare_sources(sources: Sequence[SourceSpec], directory: Path) -> list[PreparedSource]:
    """Exhaust every connector before the first publishing write; bound memory and disk use."""
    prepared: list[PreparedSource] = []
    total_bytes = 0
    for index, spec in enumerate(sources):
        item = PreparedSource(spec, directory / f"{index}.jsonl")
        current_record: dict[str, Any] | None = None
        try:
            loader = get_connector(spec.connector)
            with item.path.open("w", encoding="utf-8", newline="\n") as stream:
                for record in loader(spec.source):
                    current_record = record
                    line = json.dumps(record, ensure_ascii=False, default=_prepared_json_value) + "\n"
                    total_bytes += len(line.encode("utf-8"))
                    if total_bytes > MAX_PREPARED_CATALOG_BYTES:
                        raise ValueError("prepared catalog exceeds the 512 MiB collection limit")
                    stream.write(line)
                    if isinstance(record, dict) and (token := str(record.get("token") or "").strip()):
                        item.shop_tokens.add(token)
                    current_record = None
        except (SourceUnavailableError, SourceFetchError) as exc:
            # Discard partial records for this source, just as a rolled-back SAVEPOINT did.
            item.error = exc.with_traceback(None)
        except Exception as exc:
            label = current_record.get("product_name") if isinstance(current_record, dict) else None
            detail = f" at record {label!r}" if label else ""
            raise SourceImportError(
                f"{spec.connector} import failed for {spec.source}{detail}: {exc}"
            ) from exc
        prepared.append(item)
    return prepared


class SnapshotExportError(RuntimeError):
    def __init__(self, snapshot_id: int, cause: Exception):
        super().__init__(f"snapshot {snapshot_id} was published but public feed export failed: {cause}")
        self.snapshot_id = snapshot_id


def _validate_prepared_shop_identity(db: Session, prepared: Sequence[PreparedSource]) -> None:
    """Reject a source batch that would reuse a shop token owned by another platform."""
    owners: dict[str, str] = {}
    for source in prepared:
        if source.error is not None:
            continue
        for record in source.records():
            token = str(record.get("token") or "").strip()
            platform = str(record.get("source_platform") or "").strip()
            if not token or not platform:
                continue
            previous = owners.setdefault(token, platform)
            if previous != platform:
                raise SourceImportError(
                    f"source token {token!r} is claimed by both {previous!r} and {platform!r}"
                )
    if not owners:
        return
    tokens = list(owners)
    for start in range(0, len(tokens), 500):
        existing = db.scalars(select(Shop).where(Shop.token.in_(tokens[start:start + 500]))).all()
        for shop in existing:
            expected = owners.get(shop.token)
            if expected is not None and shop.platform != expected:
                raise SourceImportError(
                    f"source token {shop.token!r} belongs to platform {shop.platform!r}, "
                    f"cannot import it as {expected!r}"
                )


def _dujiao_origin(value: str) -> str:
    parsed = urllib.parse.urlsplit(value)
    host = (parsed.hostname or "").casefold().rstrip(".")
    if parsed.scheme.casefold() != "https" or not host or parsed.username or parsed.password:
        raise ValueError("Dujiao-Next source must be an HTTPS shop root URL")
    if parsed.path not in ("", "/") or parsed.query or parsed.fragment:
        raise ValueError("Dujiao-Next source must be the shop root URL")
    port = f":{parsed.port}" if parsed.port and parsed.port != 443 else ""
    return f"https://{host}{port}"


def approved_dujiao_sources(review_db: str | Path) -> list[str]:
    path = Path(review_db)
    source_uri = f"{path.resolve().as_uri()}?mode=ro"
    try:
        conn = sqlite3.connect(source_uri, uri=True)
    except sqlite3.Error as exc:
        raise ValueError(f"could not open Dujiao review database: {path}") from exc
    try:
        rows = conn.execute(
            """
            SELECT origin
            FROM dujiao_candidates
            WHERE review_status = 'approved'
              AND api_verified = 1
              AND status IN (?, ?)
            ORDER BY origin
            """,
            PUBLISHABLE_DUJIAO_STATUSES,
        ).fetchall()
    except sqlite3.Error as exc:
        raise ValueError("Dujiao review database is missing a compatible dujiao_candidates table") from exc
    finally:
        conn.close()
    return [_dujiao_origin(str(row[0])) for row in rows]


def dujiao_source_is_approved(source: str, review_db: str | Path) -> bool:
    origin = _dujiao_origin(source)
    return origin in set(approved_dujiao_sources(review_db))


def validate_dujiao_source_access(
    source: str,
    *,
    review_db: str | Path | None,
    allow_unreviewed: bool,
    environ: Mapping[str, str] | None = None,
) -> None:
    if review_db is not None and dujiao_source_is_approved(source, review_db):
        return
    env = environ if environ is not None else os.environ
    gate_enabled = env.get(UNREVIEWED_DUJIAO_ENV, "").strip().casefold() in {"1", "true", "yes"}
    if allow_unreviewed and gate_enabled:
        return
    if allow_unreviewed:
        raise ValueError(f"--allow-unreviewed-source also requires {UNREVIEWED_DUJIAO_ENV}=1")
    raise ValueError("Dujiao-Next source is not approved and API-verified in the review database")


def load_merchant_sources(path: str | Path) -> list[str]:
    document = json.loads(Path(path).read_text(encoding="utf-8"))
    values: Any = document.get("sources") if isinstance(document, dict) else document
    if not isinstance(values, list) or any(not isinstance(value, str) or not value.strip() for value in values):
        raise ValueError("merchant sources must be a JSON string array or an object containing a sources array")
    return [value.strip() for value in values]


def approved_intake_sources(db: Session, *, now: datetime | None = None) -> list[SourceSpec]:
    if not inspect(db.connection()).has_table("source_intakes"):
        return []
    # Match the hourly full refresh while also bounding repeated/manual runs.
    retry_before = (now or utcnow()) - NO_PRODUCTS_RETRY_INTERVAL
    rows = list(db.execute(text(
        "SELECT id, source_type, source_url FROM source_intakes "
        f"WHERE {PUBLISHABLE_INTAKE_SQL} "
        "AND source_type IN ('dujiao_next', 'merchant_json', 'woocommerce', '16688', 'schema_org', 'acg_faka') "
        "ORDER BY id"
    ).bindparams(bindparam("retry_before", type_=DateTime(timezone=True))), {
        "retry_before": retry_before,
    }).mappings())
    connector_by_type = {
        "dujiao_next": "dujiao-next",
        "merchant_json": "merchant-json",
        "woocommerce": "woocommerce-store",
        "16688": "16688",
        "schema_org": "schema-org",
        "acg_faka": "acg-faka",
    }
    # Goods URLs import their whole shop. If that shop is independently approved,
    # reuse its verified identity rather than depending on one goods item staying
    # on sale. merge_sources then keeps both intake IDs in the single shop import.
    approved_shops = {
        row["source_url"] for row in rows
        if row["source_type"] == "16688"
        and re.fullmatch(r"https://(?:www\.)?16688\.(?:store|com\.cn)/shop/[A-Za-z0-9._~-]+", row["source_url"])
    }
    goods_urls = {
        row["source_url"] for row in rows
        if row["source_type"] == "16688"
        and re.fullmatch(r"https://(?:www\.)?16688\.(?:store|com\.cn)/goods/[A-Za-z0-9._~-]+", row["source_url"])
    }
    known_shops: dict[str, set[tuple[int, str, bool]]] = {}
    if approved_shops and goods_urls:
        for goods_url, shop_id, shop_url, is_visible in db.execute(
            select(RawProduct.source_url, Shop.id, Shop.source_url, Shop.is_visible)
            .join(Shop, Shop.id == RawProduct.shop_id)
            .where(
                Shop.platform == "16688", RawProduct.source_url.in_(goods_urls),
            )
        ):
            known_shops.setdefault(goods_url, set()).add((shop_id, shop_url, is_visible))
    sources = []
    for row in rows:
        matches = known_shops.get(row["source_url"], set()) if row["source_type"] == "16688" else set()
        source = row["source_url"]
        if len(matches) == 1:
            _, shop_url, is_visible = next(iter(matches))
            if is_visible and shop_url in approved_shops:
                source = shop_url
        sources.append(SourceSpec(connector_by_type[row["source_type"]], source, (int(row["id"]),)))
    return sources


def merge_sources(sources: Sequence[SourceSpec]) -> list[SourceSpec]:
    merged: dict[tuple[str, str], SourceSpec] = {}
    for spec in sources:
        key = (spec.connector, spec.source)
        previous = merged.get(key)
        intake_ids = tuple(dict.fromkeys([*(previous.intake_ids if previous else ()), *spec.intake_ids]))
        merged[key] = SourceSpec(spec.connector, spec.source, intake_ids)
    return list(merged.values())


def _inactive_dujiao_origins(db: Session, *, now: datetime | None = None) -> set[str]:
    """Current intake decisions and retry cooldown override legacy approvals."""
    if not inspect(db.connection()).has_table("source_intakes"):
        return set()
    return {
        str(source_url).rstrip("/")
        for source_url in db.scalars(text(
            "SELECT source_url FROM source_intakes "
            "WHERE (source_type='dujiao_next' OR detected_platform='dujiao_next') "
            f"AND NOT ({PUBLISHABLE_INTAKE_SQL})"
        ).bindparams(bindparam("retry_before", type_=DateTime(timezone=True))), {
            "retry_before": (now or utcnow()) - NO_PRODUCTS_RETRY_INTERVAL,
        })
    }


def public_offer_count(
    db: Session,
    *,
    snapshot_id: int,
    offer_ids: set[int],
    now: datetime | None = None,
) -> int:
    """Count imported offers using the same visibility and freshness rules as the public catalog."""
    if not offer_ids:
        return 0
    try:
        stale_offer_hours = int(os.environ.get(STALE_OFFER_HOURS_ENV, DEFAULT_STALE_OFFER_HOURS))
    except ValueError as exc:
        raise ValueError(f"{STALE_OFFER_HOURS_ENV} must be an integer") from exc
    if not 1 <= stale_offer_hours <= MAX_STALE_OFFER_HOURS:
        raise ValueError(
            f"{STALE_OFFER_HOURS_ENV} must be between 1 and {MAX_STALE_OFFER_HOURS}"
        )
    cutoff = (now or utcnow()) - timedelta(hours=stale_offer_hours)
    return int(db.scalar(
        select(func.count(Offer.id))
        .join(Shop, Shop.id == Offer.shop_id)
        .where(
            Offer.snapshot_id == snapshot_id,
            Offer.id.in_(offer_ids),
            Offer.active.is_(True),
            Offer.approved.is_(True),
            Offer.product_id.is_not(None),
            Shop.is_visible.is_(True),
            Offer.observed_at >= cutoff,
        )
    ) or 0)


def onboard_validated_ldxp_intakes(
    db: Session,
    *,
    snapshot_id: int,
    intake_tokens: dict[int, set[str]],
    intake_attempts: dict[int, int],
    api_url: str,
    worker_key: str,
    bridge_factory=IntakeBridge,
) -> list[dict[str, object]]:
    inspector = inspect(db.get_bind())
    if (
        not intake_tokens
        or not inspector.has_table("source_intakes")
        or "attempt_count" not in {column["name"] for column in inspector.get_columns("source_intakes")}
    ):
        return []
    public_counts = published_offer_counts(db, snapshot_id, intake_tokens)
    if not public_counts:
        return []
    current_attempts = {
        int(row["id"]): int(row["attempt_count"])
        for row in db.execute(text(
            "SELECT id, attempt_count FROM source_intakes "
            "WHERE source_type='ldxp' AND status='validated'"
        )).mappings()
    }
    eligible_counts = {
        intake_id: product_count
        for intake_id, product_count in public_counts.items()
        if intake_attempts.get(intake_id) == current_attempts.get(intake_id)
    }
    return onboard_published_intakes(
        eligible_counts,
        intake_attempts,
        api_url=api_url,
        worker_key=worker_key,
        bridge_factory=bridge_factory,
    )


def _offer_batches(
    db: Session,
    records: Iterable[dict[str, Any]],
    *,
    decisions: dict[str, Any] | None = None,
    min_llm_confidence: int = 85,
):
    # Keep payloads and ORM references bounded, and let SQLAlchemy batch
    # updates between flushes instead of autoflushing on three reads per row.
    stream = iter(records)
    while True:
        chunk = []
        size = 0
        for item in stream:
            chunk.append(item)
            size += len(json.dumps(item, default=_prepared_json_value))
            if len(chunk) >= 32 or size >= 2 * 1024 * 1024:
                break
        if not chunk:
            return
        batch = OfferBatch(db, chunk, decisions=decisions, min_llm_confidence=min_llm_confidence)
        for record in chunk:
            yield record, batch
        db.flush()
        # The consuming loop still references the last batch during next().
        batch.products.clear()
        batch.shops.clear()


def _classification_baseline(db: Session) -> tuple[dict[str, Any] | None, int]:
    try:
        from app.services.classification_ai_settings import get_min_auto_approve_confidence
        from app.services.classification_arbiter import load_decision_index
        decisions = load_decision_index(db)
        return decisions, get_min_auto_approve_confidence(db) if decisions else 85
    except ImportError:
        return None, 85
    except Exception:
        logger.warning("Failed to preload classification decision index", exc_info=True)
        return None, 85


def import_source_into_snapshot(
    db: Session,
    *,
    connector: str,
    source: str | Path,
    snapshot_id: int,
    products: dict[str, Any] | None = None,
    collected_price_changes: list[Any] | None = None,
    records: Iterable[dict[str, Any]] | None = None,
    classification_baseline: tuple[dict[str, Any] | None, int] | None = None,
) -> ImportResult:
    """Import one source without committing or publishing the target snapshot."""
    loader = get_connector(connector) if records is None else None
    products = products or ensure_products(db)
    result = ImportResult(connector=connector, source=str(source))
    offer_ids: set[int] = set()
    shop_tokens: set[str] = set()
    new_shop_tokens: set[str] = set()
    current_record: dict[str, Any] | None = None
    decisions, min_llm_confidence = classification_baseline or _classification_baseline(db)
    # Entries enqueued during this source belong to its SAVEPOINT only.
    decision_index = decisions.copy() if decisions is not None else None
    try:
        stream = loader(source) if loader is not None else records
        for record, batch in _offer_batches(
            db, stream, decisions=decision_index, min_llm_confidence=min_llm_confidence,
        ):
            current_record = record
            result.total += 1
            result.raw_record_count += 1
            was_created, was_changed = upsert_offer(
                db,
                record,
                products,
                snapshot_id,
                collected_offer_ids=offer_ids,
                collected_new_shop_tokens=new_shop_tokens,
                collected_price_changes=collected_price_changes,
                batch=batch,
            )
            if token := str(record.get("token") or "").strip():
                shop_tokens.add(token)
            result.created += int(was_created)
            result.changed += int(was_changed)
            current_record = None
    except Exception as exc:
        label = current_record.get("product_name") if current_record else None
        detail = f" at record {label!r}" if label else ""
        raise SourceImportError(f"{connector} import failed for {source}{detail}: {exc}") from exc
    db.flush()
    if offer_ids:
        source_offers = (
            Offer.snapshot_id == snapshot_id,
            Offer.id.in_(offer_ids),
        )
        result.classified_offer_count = int(db.scalar(
            select(func.count(Offer.id))
            .join(Shop, Shop.id == Offer.shop_id)
            .where(*source_offers, Offer.product_id.is_not(None))
        ) or 0)
        result.public_offer_count = public_offer_count(
            db,
            snapshot_id=snapshot_id,
            offer_ids=offer_ids,
        )
    result.offer_ids = offer_ids
    result.shop_tokens = shop_tokens
    result.new_shop_tokens = new_shop_tokens
    return result


def _move_source_offers(
    db: Session, spec: SourceSpec, from_snapshot_id: int | None, to_snapshot_id: int | None,
) -> int:
    """Move only this source's snapshot membership, preserving every observation field."""
    if from_snapshot_id is None or to_snapshot_id is None:
        return 0
    if spec.connector == "kmdian":
        source_shop_ids = select(Shop.id).where(Shop.platform == "kmdian")
        result = db.execute(update(Offer).where(
            Offer.snapshot_id == from_snapshot_id, Offer.shop_id.in_(source_shop_ids),
        ).values(snapshot_id=to_snapshot_id))
        return result.rowcount
    if spec.connector == "16688":
        parsed, _shop, _goods = platform_16688._validate_store_url(spec.source)
        source_url, platform = urllib.parse.urlunsplit(parsed), "16688"
    elif spec.connector == "acg-faka":
        source_url, platform = acg_faka._origin(acg_faka._validate_store_url(spec.source)), "acg_faka"
    elif spec.connector == "schema-org":
        _entry, source_url = schema_org._entry(spec.source)
        platform = "schema_org"
    elif spec.connector == "dujiao-next":
        source_url = dujiao_next._origin(dujiao_next._validate_store_url(spec.source))
        platform = "dujiao_next"
    elif spec.connector == "ldxp":
        result = db.execute(update(Offer).where(Offer.snapshot_id == from_snapshot_id,
            Offer.shop_id.in_(select(Shop.id).where(Shop.platform == "ldxp"))).values(snapshot_id=to_snapshot_id))
        return result.rowcount
    elif spec.connector == "merchant-json":
        from connectors.merchant_json import _internal_shop_token
        from price_radar_http import PinnedHTTPSClient
        token = _internal_shop_token(PinnedHTTPSClient.normalize_url(spec.source))
        result = db.execute(update(Offer).where(Offer.snapshot_id == from_snapshot_id,
            Offer.shop_id.in_(select(Shop.id).where(Shop.token == token, Shop.platform == "merchant_json"))).values(snapshot_id=to_snapshot_id))
        return result.rowcount
    elif spec.connector == "woocommerce-store":
        from connectors.woocommerce_store import _origin, _validate_store_url, _shop_token
        token = _shop_token(_origin(_validate_store_url(spec.source)))
        result = db.execute(update(Offer).where(Offer.snapshot_id == from_snapshot_id,
            Offer.shop_id.in_(select(Shop.id).where(Shop.token == token, Shop.platform == 'woocommerce'))).values(snapshot_id=to_snapshot_id))
        return result.rowcount
    else:
        raise ValueError(f"unsupported source failure isolation: {spec.connector}")
    source_url = source_url.rstrip("/")
    source_shop_ids = select(RawProduct.shop_id).where(func.rtrim(RawProduct.source_url, "/") == source_url)
    matching_offers = (
        select(Offer.id)
        .join(Shop, Shop.id == Offer.shop_id)
        .where(
            Offer.snapshot_id == from_snapshot_id,
            Shop.platform == platform,
            or_(
                func.rtrim(Shop.source_url, "/") == source_url,
                Shop.id.in_(source_shop_ids),
            ),
        )
    )
    result = db.execute(update(Offer).where(Offer.id.in_(matching_offers)).values(snapshot_id=to_snapshot_id))
    return result.rowcount


def _prune_stale_offers(
    db: Session,
    *,
    snapshot_id: int,
    valid_offer_ids: set[int],
    source_platform: str | None = None,
    scanned_shop_tokens: set[str] | None = None,
    authoritative_shop_tokens_only: bool = False,
    authoritative_platform: str | None = None,
) -> int:
    """Prune missing offers in touched shops, or across an authoritative platform feed."""
    if authoritative_shop_tokens_only:
        if not scanned_shop_tokens:
            return 0
    elif not valid_offer_ids and source_platform is None and not scanned_shop_tokens:
        return 0

    if source_platform:
        touched_shop_ids = set(db.scalars(select(Shop.id).where(Shop.platform == source_platform)))
    elif authoritative_shop_tokens_only:
        shop_query = select(Shop.id).where(Shop.token.in_(scanned_shop_tokens))
        if authoritative_platform:
            shop_query = shop_query.where(Shop.platform == authoritative_platform)
        touched_shop_ids = set(db.scalars(shop_query).all())
    else:
        touched_shop_ids = set(
            db.scalars(
                select(Offer.shop_id)
                .where(Offer.id.in_(valid_offer_ids))
                .distinct()
            ).all()
        ) if valid_offer_ids else set()
        if scanned_shop_tokens:
            touched_shop_ids.update(
                db.scalars(select(Shop.id).where(Shop.token.in_(scanned_shop_tokens))).all()
            )
    if not touched_shop_ids:
        return 0

    current_ids = set(
        db.scalars(
            select(Offer.id)
            .where(
                Offer.snapshot_id == snapshot_id,
                Offer.shop_id.in_(touched_shop_ids),
            )
        ).all()
    )
    stale_ids = current_ids - valid_offer_ids
    if not stale_ids:
        return 0

    db.execute(
        update(Offer)
        .where(Offer.id.in_(stale_ids), Offer.snapshot_id == snapshot_id)
        .values(snapshot_id=None, stock_status="unavailable")
    )
    return len(stale_ids)


def _looks_like_url(value: str) -> bool:
    """Detect applicant input that is really a host or URL, not a shop name."""
    text = str(value or "").strip()
    if not text or any(character.isspace() for character in text):
        return False
    if "://" in text:
        return True
    host = text.split("/", 1)[0]
    return re.fullmatch(r"[A-Za-z0-9.-]+\.[A-Za-z]{2,}(?::\d+)?", host) is not None


def _shop_row(db: Session, clause: str, params: Mapping[str, Any], *, unique: bool = False) -> dict[str, Any] | None:
    rows = db.execute(text(
        f"SELECT token, name, source_url FROM shops WHERE {clause} ORDER BY id LIMIT 2"
    ), dict(params)).mappings().all()
    if not rows or (unique and len(rows) > 1):
        return None
    return dict(rows[0])


def resolve_intake_shop(
    db: Session,
    *,
    source_url: str,
    source_key: str,
    source_type: str = "",
    preferred_token: str | None = None,
) -> dict[str, Any] | None:
    """Find the shop a source intake actually produced.

    An intake keeps the address the applicant submitted, which may be a goods page
    or a feed URL rather than the shop's own page. Every lookup must therefore prove
    the identity instead of assuming ``source_key`` is a shop token; callers use the
    returned token for public links and otherwise omit them.
    """
    # Reflect through the session's own connection: asking a separately checked-out
    # pooled connection for schema metadata can roll back the open transaction.
    inspector = inspect(db.connection())
    if not inspector.has_table("shops"):
        return None
    if preferred_token:
        if row := _shop_row(db, "token = :token", {"token": preferred_token}):
            return row
    for value in (source_url, source_key):
        if value:
            if row := _shop_row(db, "source_url = :value", {"value": value}):
                return row
    if source_key:
        if row := _shop_row(db, "lower(token) = lower(:token)", {"token": source_key}):
            return row
    goods_key = _goods_product_key(source_url or source_key, source_type)
    if goods_key and inspector.has_table("raw_products"):
        rows = db.execute(text(
            "SELECT s.token, s.name, s.source_url FROM raw_products rp "
            "JOIN shops s ON s.id = rp.shop_id "
            "WHERE rp.source_product_key = :key ORDER BY rp.id LIMIT 2"
        ), {"key": goods_key}).mappings().all()
        if len(rows) == 1:
            return dict(rows[0])
    # Last resort for single-origin sources (merchant feeds, WooCommerce, Schema.org):
    # the shop page is the origin of the submitted address, never a bare host shared
    # by unrelated shops.
    origin = _source_origin(source_url or source_key)
    if origin:
        return _shop_row(db, "source_url = :origin", {"origin": origin}, unique=True)
    return None


def _source_origin(value: str) -> str:
    parsed = urllib.parse.urlsplit(str(value or "").strip())
    if not parsed.scheme or not parsed.hostname:
        return ""
    return urllib.parse.urlunsplit((parsed.scheme, parsed.netloc, "", "", ""))


def _normalize_url(value: str) -> str:
    text = str(value or "").strip().rstrip("/")
    return text.casefold()


def _shop_has_product_url(db: Session, shop_token: str, url: str) -> bool:
    """True when ``url`` is a product page already imported for the given shop."""
    if not url or not inspect(db.connection()).has_table("raw_products"):
        return False
    from app.services.source_platform import kmdian_identity
    if (identity := kmdian_identity(url)) and '/item/' in identity.source_url:
        return db.execute(text("SELECT 1 FROM raw_products rp JOIN shops s ON s.id=rp.shop_id WHERE s.token=:token AND s.platform='kmdian' AND rp.source_product_key=:key LIMIT 1"),
            {'token':shop_token,'key':'kmdian:'+identity.source_url.rsplit('/',1)[-1]}).scalar_one_or_none() is not None
    return db.execute(text(
        "SELECT 1 FROM raw_products rp JOIN shops s ON s.id = rp.shop_id "
        "WHERE s.token = :token AND lower(rp.source_url) = lower(:url) LIMIT 1"
    ), {"token": shop_token, "url": url}).scalar_one_or_none() is not None


def _goods_product_key(value: str, source_type: str) -> str:
    """Map a single goods page (``/goods/{code}``) back to the imported product key."""
    platform = str(source_type or "").strip().casefold().replace("-", "_")
    if not platform:
        return ""
    parsed = urllib.parse.urlsplit(str(value or "").strip())
    match = re.fullmatch(r"/goods/([A-Za-z0-9._~-]+)/?", parsed.path)
    if match is None:
        return ""
    return f"{platform}:{urllib.parse.unquote(match.group(1)).strip()}"


def _insert_outbox_row(db: Session, values: Mapping[str, Any], *, dedupe_key: str) -> None:
    columns = (
        "(event_type, recipient, subject, text_body, status, attempt_count, "
        "next_attempt_at, last_error, dedupe_key, created_at)"
    )
    placeholders = "(:event_type, :recipient, :subject, :text_body, 'pending', 0, :now, '', :dedupe_key, :now)"
    conflict = " ON CONFLICT (dedupe_key) DO NOTHING" if db.get_bind().dialect.name == "postgresql" else ""
    db.execute(text(
        f"INSERT INTO notification_outbox {columns} VALUES {placeholders}{conflict}"
    ), dict(values, dedupe_key=dedupe_key))


def enqueue_published_intake_notifications(
    db: Session,
    *,
    intake_id: int,
    intake_status: str,
    product_count: int,
    published_at: datetime,
    preferred_shop_token: str | None = None,
    new_shop_tokens: set[str] | None = None,
    transition_snapshot_id: int | None = None,
) -> None:
    conn = db.connection()
    inspector = inspect(conn)
    if not inspector.has_table("notification_outbox") or not inspector.has_table("source_intakes"):
        return

    intake_columns = {col["name"] for col in inspector.get_columns("source_intakes")}
    if "contact_email" not in intake_columns:
        return

    select_extra = ", shop_description" if "shop_description" in intake_columns else ""
    row = db.execute(text(
        f"SELECT id, shop_name, source_url, source_key, source_type, contact_email{select_extra} "
        "FROM source_intakes WHERE id = :intake_id"
    ), {"intake_id": intake_id}).mappings().one_or_none()

    if not row:
        return
    contact_email = str(row.get("contact_email") or "").strip()
    if not contact_email:
        return

    shop_name = str(row.get("shop_name") or "").strip()
    shop_description = str(row.get("shop_description") or "").strip()
    source_url = str(row.get("source_url") or "").strip()
    source_key = str(row.get("source_key") or "").strip()
    source_type = str(row.get("source_type") or "").strip()
    shop = resolve_intake_shop(
        db,
        source_url=source_url,
        source_key=source_key,
        source_type=source_type,
        preferred_token=preferred_shop_token,
    )
    shop_token = str(shop.get("token") or "").strip() if shop else ""
    display_name = shop_name
    if shop and (not display_name or _looks_like_url(display_name)):
        display_name = str(shop.get("name") or "").strip()
    display_url = str(shop.get("source_url") or "").strip() if shop else ""
    display_url = display_url or source_url
    # An applicant may submit one product page of a shop the catalog already carries.
    # Only an existing product of that shop proves the intent, so a merchant feed or a
    # refreshed shop page still receives the onboarding mail instead of a rule notice.
    shop_is_new = bool(shop_token) and shop_token in (new_shop_tokens or set())
    submitted_url = source_url or source_key
    is_product_request = (
        not shop_is_new
        and bool(shop_token)
        and _normalize_url(submitted_url) != _normalize_url(display_url)
        and _shop_has_product_url(db, shop_token, submitted_url)
    )
    if intake_status == "published" and shop_token and shop_description and not is_product_request:
        shop_cols = {col["name"] for col in inspector.get_columns("shops")} if inspector.has_table("shops") else set()
        if "description" in shop_cols:
            db.execute(
                text("UPDATE shops SET description = :desc WHERE token = :token AND (description IS NULL OR description = '')"),
                {"desc": shop_description, "token": shop_token},
            )
    site_base = os.getenv("PUBLIC_SITE_URL", "https://ai.pricememo.cn").rstrip("/")
    shop_page = (
        f"{site_base}/shops/{urllib.parse.quote(shop_token, safe='')}" if shop_token else ""
    )

    if intake_status == "published":
        if transition_snapshot_id is None and db.execute(text(
            "SELECT 1 FROM notification_outbox WHERE dedupe_key LIKE :onboarded OR dedupe_key LIKE :goods LIMIT 1"
        ), {'onboarded':f'source-intake:{intake_id}:shop_intake.onboarded:snapshot-%',
            'goods':f'source-intake:{intake_id}:shop_intake.goods_added:snapshot-%'}).scalar_one_or_none():
            return
        if is_product_request:
            event_type = "shop_intake.goods_added"
        else:
            event_type = "shop_intake.onboarded"
        dedupe_key = f"source-intake:{intake_id}:{event_type}"
        if transition_snapshot_id is not None:dedupe_key += f":snapshot-{transition_snapshot_id}"
        already = db.execute(text(
            "SELECT 1 FROM notification_outbox WHERE dedupe_key = :key"
        ), {"key": dedupe_key}).scalar_one_or_none()
        if already:
            return

        if is_product_request:
            subject = "店铺已收录，新增商品无需重新申请"
            lines = [
                f"你提交的收录申请（#{intake_id}）已完成处理。",
                f"所属店铺：{display_name or '未填写'}",
                f"店铺地址：{display_url}",
                f"本次提交地址：{submitted_url}",
                "",
                "该地址所属店铺已在收录列表中，无需重复申请收录：",
                "1. 店铺收录后，系统会自动扫描并同步该店铺后续新增的商品；",
                "2. 已在收录列表中的店铺，新增商品无需再次提交收录申请；",
                "3. 商品价格与库存会随自动扫描持续更新，无需人工干预。",
            ]
            if shop_page:
                lines.append(f"店铺收录页面：{shop_page}")
        else:
            subject = "店铺已正式收录"
            lines = [
                f"你的店铺收录申请（#{intake_id}）已完成验证并发布。",
                f"店铺名称：{display_name or '未填写'}",
                f"店铺地址：{display_url}",
                f"已发布商品数：{product_count}。",
            ]
            if shop_page:
                lines.append(f"本站收录页面：{shop_page}")
            if not shop_is_new:
                lines.append("系统会持续自动扫描并更新该店铺商品，无需重复提交收录申请。")
        body = "\n".join(lines)
    elif intake_status == "no_products":
        event_type = "shop_intake.no_products"
        dedupe_key = f"source-intake:{intake_id}:shop_intake.no_products"
        if transition_snapshot_id is not None:dedupe_key += f":snapshot-{transition_snapshot_id}"

        already = db.execute(text(
            "SELECT 1 FROM notification_outbox WHERE dedupe_key = :key"
        ), {"key": dedupe_key}).scalar_one_or_none()
        if already:
            return

        subject = "店铺验证完成，但暂未发现目标商品"
        body = (
            f"你的店铺收录申请（#{intake_id}）已完成读取，但暂未发现目录范围内商品。\n"
            f"店铺名称：{display_name or '未填写'}\n"
            f"店铺地址：{display_url}\n"
            "已审批来源会在后续定时同步中重新检查，无需重复提交；也可由管理员重新排队。"
        )
    else:
        return

    _insert_outbox_row(db, {
        "event_type": event_type,
        "recipient": contact_email,
        "subject": subject,
        "text_body": body,
        "now": published_at,
    }, dedupe_key=dedupe_key)


def _eligible_publish_sources(
    db: Session, sources: Sequence[SourceSpec], *, now: datetime,
    expected_intakes: Mapping[int, SourceSpec] | None = None,
) -> tuple[list[SourceSpec], list[ImportResult], set[str], dict[int, SourceSpec]]:
    inactive_dujiao_origins = _inactive_dujiao_origins(db, now=now)
    current_intakes = {
        intake_id: spec
        for spec in approved_intake_sources(db, now=now)
        for intake_id in spec.intake_ids
    } if any(spec.intake_ids for spec in sources) else {}
    eligible: list[SourceSpec] = []
    skipped: list[ImportResult] = []
    for spec in sources:
        blocked = bool(inactive_dujiao_origins) and (
            spec.connector == "dujiao-next"
            and _dujiao_origin(spec.source) in inactive_dujiao_origins
        )
        if spec.intake_ids:
            ids = tuple(
                intake_id for intake_id in spec.intake_ids
                if (current := current_intakes.get(intake_id)) is not None
                and current.source == spec.source
                and (expected_intakes is None or (
                    intake_id in expected_intakes
                    and current.connector == expected_intakes[intake_id].connector
                    and current.source == expected_intakes[intake_id].source
                ))
            )
            blocked = blocked or not ids
            spec = SourceSpec(spec.connector, spec.source, ids)
        if blocked:
            skipped.append(ImportResult(
                connector=spec.connector, source=spec.source, status="skipped_inactive",
                reason="current intake is not eligible for publication",
            ))
        else:
            eligible.append(spec)
    return eligible, skipped, inactive_dujiao_origins, current_intakes


def _current_snapshot_id(db: Session) -> int | None:
    return db.scalar(
        select(CatalogSnapshot.id)
        .where(CatalogSnapshot.published_at.is_not(None))
        .order_by(CatalogSnapshot.id.desc())
        .limit(1)
    )


def publish_sources(
    db: Session,
    sources: Sequence[SourceSpec],
    *,
    source_label: str = "multi-source",
    carry_forward_current: bool = False,
    dry_run: bool = False,
    now: datetime | None = None,
) -> PublishResult:
    """Collect without a checked-out connection, then publish all local records atomically.

    This operation owns its transaction; callers may have performed source-selection
    reads, but must commit their own writes before calling it.
    """
    if not sources:
        raise ValueError("at least one catalog source is required")
    if db.new or db.dirty or db.deleted:
        raise ValueError("commit pending changes before publishing a catalog")
    started_at = now or utcnow()
    try:
        eligible, skipped, _inactive, selected_intakes = _eligible_publish_sources(db, sources, now=started_at)
        expected_snapshot_id = _current_snapshot_id(db)
        previous_tokens: dict[tuple[str, str], str] = {}
        if carry_forward_current and expected_snapshot_id is not None:
            for spec in eligible:
                source_type = {"woocommerce-store": "woocommerce"}.get(spec.connector, spec.connector.replace("-", "_"))
                shop = resolve_intake_shop(
                    db, source_url=spec.source, source_key=spec.source, source_type=source_type,
                )
                if shop:
                    previous_tokens[(spec.connector, spec.source)] = str(shop["token"])
        # Selection queries can autobegin a transaction. Release that connection before
        # exhausting any network loader, including every later source in the catalog.
        db.rollback()
        with tempfile.TemporaryDirectory(prefix="ai-price-publish-") as directory:
            prepared = _prepare_sources(eligible, Path(directory))
            for item in prepared:
                item.previous_shop_token = previous_tokens.get((item.spec.connector, item.spec.source))
                if item.previous_shop_token:
                    item.shop_tokens.add(item.previous_shop_token)
            return _publish_prepared_sources(
                db, prepared, skipped, expected_snapshot_id=expected_snapshot_id,
                expected_intakes=selected_intakes,
                source_label=source_label, carry_forward_current=carry_forward_current,
                dry_run=dry_run, started_at=started_at,
            )
    except Exception:
        db.rollback()
        raise


def _lock_publish_intakes(db: Session, sources: Sequence[SourceSpec]) -> None:
    """Serialize approval decisions only during the local-record write transaction."""
    if db.get_bind().dialect.name != "postgresql":
        return
    if not inspect(db.connection()).has_table("source_intakes"):
        return
    intake_ids = sorted({intake_id for spec in sources for intake_id in spec.intake_ids})
    legacy_origins = sorted({spec.source.rstrip("/") for spec in sources if spec.connector == "dujiao-next"})
    clauses = []
    params: dict[str, Any] = {}
    bindings = []
    if intake_ids:
        clauses.append("id IN :intake_ids")
        params["intake_ids"] = intake_ids
        bindings.append(bindparam("intake_ids", expanding=True))
    if legacy_origins:
        clauses.append("((source_type='dujiao_next' OR detected_platform='dujiao_next') AND rtrim(source_url, '/') IN :origins)")
        params["origins"] = legacy_origins
        bindings.append(bindparam("origins", expanding=True))
    if clauses:
        query = text("SELECT id FROM source_intakes WHERE " + " OR ".join(clauses) + " ORDER BY id FOR UPDATE")
        list(db.scalars(query.bindparams(*bindings), params))


def _publish_prepared_sources(
    db: Session,
    prepared: Sequence[PreparedSource],
    skipped_sources: list[ImportResult],
    *,
    expected_snapshot_id: int | None,
    expected_intakes: Mapping[int, SourceSpec],
    source_label: str,
    carry_forward_current: bool,
    dry_run: bool,
    started_at: datetime,
    collector_job_id: str | None = None,
    preserve_local_ldxp: bool = False,
    before_import=None,
) -> PublishResult:
    retry_before = started_at - NO_PRODUCTS_RETRY_INTERVAL
    try:
        with publication_lock(db, wait=False) as release_publication:
            # Approval can change while collecting. Lock before rechecking so an
            # administrator's decision cannot race the remaining local replay.
            _lock_publish_intakes(db, [item.spec for item in prepared])
            sources, newly_skipped, inactive_dujiao_origins, _current_intakes = _eligible_publish_sources(
                db, [item.spec for item in prepared], now=started_at,
                expected_intakes=expected_intakes,
            )
            previous_snapshot_id = _current_snapshot_id(db)
            if previous_snapshot_id != expected_snapshot_id:
                # During partial/local-collector scans, independent LDXP and
                # main-host KMDian carry-forward publications may advance while
                # HTTP collection runs (KMDian is freshly re-fetched inside
                # collector publication whenever included in `sources`). Never
                # rebase over another external-source publication or an unknown
                # manual mutation.
                intervening = list(db.scalars(select(CatalogSnapshot.source).where(
                    CatalogSnapshot.published_at.is_not(None), CatalogSnapshot.id > (expected_snapshot_id or 0))))
                allowed_intervening = {'ldxp', 'ldxp_hot'}
                if any(spec.connector == 'kmdian' for spec in sources):
                    allowed_intervening.add('kmdian')
                if not preserve_local_ldxp or previous_snapshot_id is None or previous_snapshot_id <= (expected_snapshot_id or 0) or any(source not in allowed_intervening for source in intervening):
                    raise SourceImportError("catalog changed during source collection; retry publication")
            if not carry_forward_current and not any(spec.connector == "kmdian" for spec in sources):
                existing_kmdian = db.scalar(select(Offer.id).join(Shop).where(
                    Offer.snapshot_id == previous_snapshot_id,
                    Shop.platform == "kmdian",
                ).limit(1))
                if existing_kmdian is not None:
                    raise SourceImportError(
                        "KMDian source is not included in this full publication while the current catalog contains KMDian offers"
                    )
            prepared_by_source = {(item.spec.connector, item.spec.source): item for item in prepared}
            eligible_keys = {(spec.connector, spec.source) for spec in sources}
            active_prepared = [
                item for item in prepared
                if (item.spec.connector, item.spec.source) in eligible_keys
            ]
            if before_import is not None:
                before_import(active_prepared)
            else:
                _validate_prepared_shop_identity(db, active_prepared)
            if carry_forward_current and previous_snapshot_id is not None and any(
                item.spec.intake_ids and not item.previous_shop_token
                and (item.spec.connector, item.spec.source) not in eligible_keys
                for item in prepared
            ):
                raise SourceImportError("intake approval changed and its previous shop is unresolved; retry publication")
            offer_staging = prepare_offer_staging(db)
            products = ensure_products(db)
            snapshot = begin_snapshot(db, source_label)
            if preserve_local_ldxp and previous_snapshot_id is not None:
                db.execute(update(Offer).where(Offer.snapshot_id == previous_snapshot_id,
                    Offer.shop_id.in_(select(Shop.id).where(Shop.platform == 'ldxp'))).values(snapshot_id=snapshot.id))
            if carry_forward_current and previous_snapshot_id is not None:
                inherited = update(Offer).where(Offer.snapshot_id == previous_snapshot_id)
                if inactive_dujiao_origins:
                    inactive_shops = select(Shop.id).where(
                        Shop.platform == "dujiao_next",
                        func.rtrim(Shop.source_url, "/").in_(inactive_dujiao_origins),
                    )
                    inherited = inherited.where(Offer.shop_id.not_in(inactive_shops))
                db.execute(inherited.values(snapshot_id=snapshot.id))
                eligible_keys = {(spec.connector, spec.source) for spec in sources}
                eligible_tokens = set().union(*(
                    item.shop_tokens for item in prepared
                    if (item.spec.connector, item.spec.source) in eligible_keys
                ))
                revoked_tokens = set().union(*(
                    item.shop_tokens for item in prepared
                    if (item.spec.connector, item.spec.source) not in eligible_keys
                )) - eligible_tokens
                if revoked_tokens:
                    revoked_shops = select(Shop.id).where(Shop.token.in_(revoked_tokens))
                    db.execute(update(Offer).where(
                        Offer.snapshot_id == snapshot.id, Offer.shop_id.in_(revoked_shops),
                    ).values(snapshot_id=previous_snapshot_id))
            imports = [*skipped_sources, *newly_skipped]
            published_at = utcnow()
            from kmdian_intake import lock_intakes as lock_kmdian_intakes, allowed_records, finish_intakes, remove_denied_offers
            kmdian_intakes = lock_kmdian_intakes(db)
            all_price_changes: list[Any] = []
            classification_baseline = _classification_baseline(db)
            for spec in sources:
                source_price_changes: list[Any] = []
                try:
                    with db.begin_nested(), closing(
                        prepared_by_source[(spec.connector, spec.source)].records()
                    ) as records:
                        imported = import_source_into_snapshot(
                            db,
                            connector=spec.connector,
                            source=spec.source,
                            snapshot_id=snapshot.id,
                            products=products,
                            collected_price_changes=source_price_changes,
                            classification_baseline=classification_baseline,
                            records=allowed_records(records, kmdian_intakes) if spec.connector == "kmdian" else records,
                        )
                except SourceImportError as exc:
                    if not isinstance(exc.__cause__, (SourceUnavailableError, SourceFetchError)):
                        raise
                    reason = str(exc.__cause__)
                    fetch_failed = isinstance(exc.__cause__, SourceFetchError)
                    retained = (
                        _move_source_offers(db, spec, previous_snapshot_id, snapshot.id)
                        if fetch_failed and not carry_forward_current else 0
                    )
                    if not fetch_failed and carry_forward_current:
                        _move_source_offers(db, spec, snapshot.id, previous_snapshot_id)
                    status = "fetch_failed" if fetch_failed else "skipped_unavailable"
                    logger.warning("%s %s source %s: %s", status, spec.connector, spec.source, reason)
                    imports.append(ImportResult(
                        connector=spec.connector, source=spec.source, status=status, reason=reason,
                        retained=retained,
                    ))
                    continue
                all_price_changes.extend(source_price_changes)
                prepared_item = prepared_by_source[(spec.connector, spec.source)]
                ldxp_scanned_tokens: set[str] = set(prepared_item.scanned_shop_tokens)
                ldxp_closed_tokens: set[str] = set(prepared_item.closed_shop_tokens)
                ldxp_authoritative_prune = bool(
                    spec.connector == "ldxp" and prepared_item.scanned_shop_tokens_authoritative
                )
                if spec.connector == "ldxp" and not ldxp_authoritative_prune and not ldxp_scanned_tokens and not ldxp_closed_tokens:
                    if ldxp.has_candidate_states(spec.source):
                        ldxp_authoritative_prune = True
                        local_scanned, local_closed = ldxp.load_scanned_shop_states(spec.source)
                        ldxp_scanned_tokens.update(local_scanned)
                        ldxp_closed_tokens.update(local_closed)
                elif spec.connector == "ldxp" and ldxp_scanned_tokens:
                    ldxp_authoritative_prune = True
                if spec.connector == "ldxp" and ldxp_closed_tokens:
                    db.execute(
                        update(Shop)
                        .where(Shop.platform == "ldxp", Shop.token.in_(ldxp_closed_tokens))
                        .values(status="closed")
                    )
                if carry_forward_current and (imported.offer_ids or spec.connector == "kmdian" or ldxp_scanned_tokens):
                    imported.pruned = _prune_stale_offers(
                        db,
                        snapshot_id=snapshot.id,
                        valid_offer_ids=imported.offer_ids,
                        source_platform="kmdian" if spec.connector == "kmdian" else None,
                        scanned_shop_tokens=ldxp_scanned_tokens or None,
                        authoritative_shop_tokens_only=ldxp_authoritative_prune,
                        authoritative_platform="ldxp" if ldxp_authoritative_prune else None,
                    )
                imports.append(imported)
                intake_finished_at = utcnow()
                if spec.connector == "kmdian":
                    finish_intakes(db, kmdian_intakes, imported, snapshot.id, intake_finished_at)
                for intake_id in spec.intake_ids:
                    intake_status = "published" if imported.public_offer_count > 0 else "no_products"
                    updated = db.execute(text(
                        "UPDATE source_intakes "
                        "SET status=:status, product_count=:product_count, "
                        "finished_at=:finished_at, updated_at=:finished_at "
                        f"WHERE id=:intake_id AND ({PUBLISHABLE_INTAKE_SQL})"
                    ).bindparams(
                        bindparam("finished_at", type_=DateTime(timezone=True)),
                        bindparam("retry_before", type_=DateTime(timezone=True)),
                    ), {
                        "intake_id": intake_id,
                        "status": intake_status,
                        "product_count": imported.public_offer_count,
                        "finished_at": intake_finished_at,
                        "retry_before": retry_before,
                    })
                    if not updated.rowcount:
                        continue
                    enqueue_published_intake_notifications(
                        db,
                        intake_id=intake_id,
                        intake_status=intake_status,
                        product_count=imported.public_offer_count,
                        published_at=intake_finished_at,
                        preferred_shop_token=(
                            next(iter(imported.shop_tokens))
                            if len(imported.shop_tokens) == 1
                            else None
                        ),
                        new_shop_tokens=imported.new_shop_tokens,
                    )
            if sources and all(item.status != "imported" for item in imports):
                raise SourceImportError("all catalog sources are unavailable; keeping the previous snapshot")
            remove_denied_offers(db, kmdian_intakes, snapshot.id)
            snapshot.offer_count = int(
                db.scalar(select(func.count(Offer.id)).where(Offer.snapshot_id == snapshot.id)) or 0
            )
            result = PublishResult(snapshot_id=snapshot.id, offer_count=snapshot.offer_count, imports=imports)
            if dry_run:
                db.rollback()
            else:
                if offer_staging is not None:
                    offer_staging.apply(db)
                snapshot.published_at = published_at
                if collector_job_id is not None:
                    from app.models import CollectorJob
                    job = db.get(CollectorJob, collector_job_id)
                    if job is None or job.status != "publishing":
                        raise SourceImportError("collector job is not authorized to publish")
                    job.published_snapshot_id = snapshot.id
                    import export_snapshot
                    pointer = export_snapshot.DEFAULT_OUTPUT_DIR / 'latest.json'
                    public_baseline = int(json.loads(pointer.read_text(encoding='utf-8'))['snapshot_id']) if pointer.is_file() else None
                    job.result_summary = {**job.result_summary, 'public_baseline_snapshot_id':public_baseline}
                db.commit()
                db.expire_all()
                try:
                    import export_snapshot
                    from export_alerts import export_snapshot_alerts, load_alert_baseline, prepare_snapshot_alerts
                    from export_snapshot import export_public_snapshot
                    with import_lock(db, wait=True):
                        if _current_snapshot_id(db) != snapshot.id:
                            db.rollback()
                            return result
                        prepared_reports = []
                        baseline = load_alert_baseline(
                            all_price_changes, output_dir=export_snapshot.DEFAULT_OUTPUT_DIR,
                            previous_snapshot_id=previous_snapshot_id,
                        )
                        def prepare_alerts(public_snapshot):
                            prepared_reports.append(prepare_snapshot_alerts(
                                public_snapshot, all_price_changes, baseline=baseline,
                            ))
                        export_public_snapshot(db, snapshot.id, before_publish=prepare_alerts)
                        alert_report = export_snapshot_alerts(
                            db, snapshot.id, all_price_changes, output_dir=export_snapshot.DEFAULT_OUTPUT_DIR,
                            previous_snapshot_id=previous_snapshot_id,
                            prepared_report=prepared_reports[0] if prepared_reports else None,
                        )
                        db.commit()
                except Exception as export_err:
                    logger.exception("Failed to export public snapshot %d", snapshot.id)
                    raise SnapshotExportError(snapshot.id, export_err) from export_err
                release_publication()
                try:
                    from app.services.notification_hub import dispatch_price_changes
                    if alert_report is not None:
                        dispatch_price_changes(all_price_changes, db_session=db, snapshot_id=snapshot.id, alert_report=alert_report)
                except Exception as notify_err:
                    logger.warning("Failed to dispatch snapshot notifications: %s", notify_err)
            return result
    except Exception:
        db.rollback()
        raise


def _build_sources(args: argparse.Namespace) -> list[SourceSpec]:
    sources: list[SourceSpec] = []
    if args.ldxp_db:
        sources.append(SourceSpec("ldxp", str(args.ldxp_db)))
    if args.dujiao_db:
        sources.extend(SourceSpec("dujiao-next", origin) for origin in approved_dujiao_sources(args.dujiao_db))
    if args.merchant_sources:
        sources.extend(SourceSpec("merchant-json", source) for source in load_merchant_sources(args.merchant_sources))
    if os.getenv(kmdian.API_KEY_ENV, "").strip():
        sources.append(SourceSpec("kmdian", kmdian.API_URL))
    return sources


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Atomically publish one catalog snapshot from all configured and approved sources"
    )
    parser.add_argument("--ldxp-db", type=Path, help="LDXP crawler SQLite database")
    parser.add_argument(
        "--dujiao-db",
        type=Path,
        help="Discovery SQLite database; only approved, currently API-verified candidates are imported",
    )
    parser.add_argument("--merchant-sources", type=Path, help="JSON list of configured merchant feed paths or URLs")
    parser.add_argument("--database-url", default=os.getenv("DATABASE_URL", ""))
    args = parser.parse_args()
    if not args.database_url:
        parser.error("--database-url or DATABASE_URL is required")
    for path, label in (
        (args.ldxp_db, "LDXP database"),
        (args.dujiao_db, "Dujiao review database"),
        (args.merchant_sources, "merchant sources file"),
    ):
        if path and not path.is_file():
            parser.error(f"{label} not found: {path}")
    try:
        sources = _build_sources(args)
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        parser.error(str(exc))
    db = session_for(args.database_url)
    try:
        intake_tokens: dict[int, set[str]] = {}
        intake_attempts: dict[int, int] = {}
        if args.ldxp_db:
            intake_tokens, intake_attempts = collect_intake_metadata(load_ldxp_records(args.ldxp_db))
        # Keep the retry gate identical while merging legacy and intake sources.
        # Crossing a cooldown boundary here must not import a legacy source without its intake IDs.
        selection_time = utcnow()
        sources = merge_sources([*sources, *approved_intake_sources(db, now=selection_time)])
        if not sources:
            parser.error("no importable sources were configured or approved")
        result = publish_sources(db, sources, now=selection_time)
        onboarding_errors = onboard_validated_ldxp_intakes(
            db,
            snapshot_id=result.snapshot_id,
            intake_tokens=intake_tokens,
            intake_attempts=intake_attempts,
            api_url=os.getenv("INTAKE_API_URL", ""),
            worker_key=os.getenv("INTAKE_WORKER_KEY", ""),
        )
    except ImportLockUnavailable as exc:
        print(json.dumps({"error": str(exc)}, ensure_ascii=False))
        return 3
    except SnapshotExportError as exc:
        print(json.dumps({
            "error": str(exc),
            "snapshot_id": exc.snapshot_id,
            "published": True,
            "feed_exported": False,
        }, ensure_ascii=False))
        return 2
    except Exception as exc:
        print(json.dumps({"error": str(exc), "published": False}, ensure_ascii=False))
        return 2
    finally:
        db.close()
    print(json.dumps({
        "snapshot_id": result.snapshot_id,
        "offer_count": result.offer_count,
        "published": True,
        "onboarding_failed": len(onboarding_errors),
        "imports": [item.to_dict() for item in result.imports],
    }, ensure_ascii=False))
    for error in onboarding_errors:
        print(json.dumps({**error, "published_data_remains_validated": True}, ensure_ascii=False))
    return 0 if not onboarding_errors else 2


if __name__ == "__main__":
    raise SystemExit(main())
