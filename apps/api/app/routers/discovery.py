from __future__ import annotations

from fastapi import APIRouter, Depends, FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..database import get_db
from ..models import SourceCandidate, SourceDiscoveryRun
from ..schemas import (
    DiscoveryCandidateBatch,
    DiscoveryCandidateClaimOut,
    DiscoveryCandidateClaimRequest,
    DiscoveryCandidateResult,
    DiscoveryCandidateUpsert,
    DiscoveryRunCreate,
    DiscoveryRunFinish,
)
from ..security import require_discovery_worker
from ..services.source_discovery import (
    candidate_identity,
    claim_candidates,
    report_candidate_result,
    upsert_candidate,
)
from ..services.source_intake import utcnow


router = APIRouter(
    prefix="/api/v1/internal/source-candidates",
    tags=["internal-source-candidates"],
    dependencies=[Depends(require_discovery_worker)],
)

runs_router = APIRouter(
    prefix="/api/v1/internal/source-discovery",
    tags=["internal-source-discovery"],
    dependencies=[Depends(require_discovery_worker)],
)

KNOWN_ADAPTERS = frozenset({"seed", "16688", "bing", "github", "commoncrawl", "manual"})
MAX_PAYLOAD_BYTES = 1024 * 1024
RUNNER_FINISH_FIELDS = (
    "discovered_raw_count",
    "normalized_count",
    "duplicate_count",
    "new_candidate_count",
    "reverified_count",
    "adapter_stats",
    "note",
)


class _DiscoveryPayloadGuardMiddleware:
    """Pure ASGI payload-size guard scoped strictly to internal discovery paths."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        path = scope.get("path", "")
        if path.startswith("/api/v1/internal/source-candidates") or path.startswith(
            "/api/v1/internal/source-discovery"
        ):
            content_length_raw = None
            for name, value in scope.get("headers") or ():
                if name.lower() == b"content-length":
                    content_length_raw = value.decode("latin-1")
                    break
            try:
                content_length = int(content_length_raw or 0)
            except (TypeError, ValueError):
                response = JSONResponse(status_code=411, content={"detail": "Content-Length is required"})
                await response(scope, receive, send)
                return
            if content_length <= 0 or content_length > MAX_PAYLOAD_BYTES:
                response = JSONResponse(
                    status_code=413,
                    content={"detail": "discovery payload exceeds size limit"},
                )
                await response(scope, receive, send)
                return
        await self.app(scope, receive, send)


def register_discovery_payload_guard(app: FastAPI) -> None:
    app.add_middleware(_DiscoveryPayloadGuardMiddleware)


def _candidate_summary(candidate: SourceCandidate) -> dict[str, object]:
    return {
        "candidate_id": candidate.id,
        "status": candidate.status,
        "detected_platform": candidate.detected_platform,
        "detected_source_url": candidate.detected_source_url,
        "detected_source_key": candidate.detected_source_key,
        "ai_product_count": candidate.ai_product_count,
        "promoted_intake_id": candidate.promoted_intake_id,
        "next_verify_at": candidate.next_verify_at,
    }


def _lock_running_runs(db: Session, run_ids: set[int]) -> dict[int, SourceDiscoveryRun]:
    if not run_ids:
        return {}
    rows = list(
        db.scalars(
            select(SourceDiscoveryRun)
            .where(SourceDiscoveryRun.id.in_(sorted(run_ids)))
            .order_by(SourceDiscoveryRun.id)
            .with_for_update()
        )
    )
    runs = {row.id: row for row in rows}
    missing = sorted(run_ids - runs.keys())
    if missing:
        raise HTTPException(status_code=404, detail=f"discovery run {missing[0]} not found")
    stopped = next((row for row in rows if row.status != "running"), None)
    if stopped is not None:
        raise HTTPException(status_code=409, detail=f"discovery run {stopped.id} is not running")
    return runs


@router.post("/upsert")
def upsert_source_candidate(
    payload: DiscoveryCandidateUpsert,
    db: Session = Depends(get_db),
) -> dict[str, object]:
    if payload.run_id is not None:
        _lock_running_runs(db, {payload.run_id})
    try:
        result = upsert_candidate(
            db,
            discovered_url=payload.discovered_url,
            platform_hint=payload.platform_hint,
            discovered_by=payload.discovered_by,
            matched_query=payload.matched_query,
            run_id=payload.run_id,
        )
        db.commit()
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=409, detail="concurrent candidate upsert conflict") from None
    return result


@router.post("/batch")
def batch_upsert_source_candidates(
    payload: DiscoveryCandidateBatch,
    db: Session = Depends(get_db),
) -> dict[str, object]:
    # Reject before taking locks or writing. The worker may submit the valid
    # subset once. Never echo candidate URLs or treat a generic 422 as skippable.
    rejected = []
    for index, item in enumerate(payload.items):
        try:
            candidate_identity(item.discovered_url, item.platform_hint)
        except ValueError:
            rejected.append(index)
    if rejected:
        raise HTTPException(status_code=422, detail={"invalid_candidate_indices": rejected})
    items: list[dict[str, object]] = []
    try:
        _lock_running_runs(db, {item.run_id for item in payload.items if item.run_id is not None})
        for item in payload.items:
            result = upsert_candidate(
                db,
                discovered_url=item.discovered_url,
                platform_hint=item.platform_hint,
                discovered_by=item.discovered_by,
                matched_query=item.matched_query,
                run_id=item.run_id,
            )
            items.append(result)
        db.commit()
    except ValueError as exc:
        db.rollback()
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=409, detail="concurrent candidate upsert conflict") from None
    return {"items": items}


@router.post("/claim", response_model=list[DiscoveryCandidateClaimOut])
def claim_source_candidates(
    payload: DiscoveryCandidateClaimRequest,
    db: Session = Depends(get_db),
) -> list[DiscoveryCandidateClaimOut]:
    rows = claim_candidates(db, limit=payload.limit, lease_seconds=payload.lease_seconds, scope=payload.scope)
    return [
        DiscoveryCandidateClaimOut(
            candidate_id=row.id,
            candidate_key=row.candidate_key,
            canonical_url=row.canonical_url,
            platform_hint=row.platform_hint,
            attempt_count=row.attempt_count,
            lease_expires_at=row.lease_expires_at,
        )
        for row in rows
    ]


@router.post("/{candidate_id}/result")
def report_source_candidate_result(
    candidate_id: int,
    payload: DiscoveryCandidateResult,
    db: Session = Depends(get_db),
) -> dict[str, object]:
    try:
        candidate = report_candidate_result(
            db,
            candidate_id=candidate_id,
            attempt_count=payload.attempt_count,
            status=payload.status,
            detected_platform=payload.detected_platform,
            detected_source_key=payload.detected_source_key,
            detected_source_url=payload.detected_source_url,
            total_product_count=payload.total_product_count,
            ai_product_count=payload.ai_product_count,
            sample_products=payload.sample_products,
            fingerprints=payload.fingerprints,
            confidence_score=payload.confidence_score,
            failure_reason=payload.failure_reason,
        )
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return _candidate_summary(candidate)


@runs_router.post("/runs")
def create_discovery_run(
    payload: DiscoveryRunCreate,
    db: Session = Depends(get_db),
) -> dict[str, object]:
    adapters = list(dict.fromkeys(value.strip() for value in payload.adapters if value.strip()))
    unknown = sorted(set(adapters) - KNOWN_ADAPTERS)
    if unknown:
        raise HTTPException(status_code=422, detail=f"unknown discovery adapters: {', '.join(unknown)}")
    run = SourceDiscoveryRun(
        trigger=payload.trigger,
        adapters=adapters,
        status="running",
        started_at=utcnow(),
    )
    db.add(run)
    db.commit()
    return {"run_id": run.id, "status": run.status}


@runs_router.post("/runs/{run_id}/finish")
def finish_discovery_run(
    run_id: int,
    payload: DiscoveryRunFinish,
    db: Session = Depends(get_db),
) -> dict[str, object]:
    run = db.scalar(
        select(SourceDiscoveryRun)
        .where(SourceDiscoveryRun.id == run_id)
        .with_for_update()
    )
    if run is None:
        raise HTTPException(status_code=404, detail="discovery run not found")
    if run.status != "running":
        raise HTTPException(status_code=409, detail=f"discovery run is already {run.status}")
    finish_values = payload.model_dump()
    for field in RUNNER_FINISH_FIELDS:
        setattr(run, field, finish_values[field])
    run.status = payload.status
    run.finished_at = utcnow()
    db.commit()
    return {"run_id": run_id, "status": payload.status}
