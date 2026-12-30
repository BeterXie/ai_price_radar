"""Main-host scheduler/publisher. No remote worker receives DB credentials."""
from __future__ import annotations

import argparse
import json
import os
import shutil
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from uuid import uuid4

from sqlalchemy import case, func, inspect, or_, select, update
from sqlalchemy.exc import IntegrityError

from common import ImportLockUnavailable, parse_dt, session_for, utcnow
from offer_staging import StagedCatalogConflict
from app.models import CollectorJob, SourceIntake, SourceCandidate
from common import Shop
from app.services.collector_protocol import parse_bundle
from connectors.base import SourceFetchError, SourceUnavailableError
from connectors import kmdian
from publish_catalog import (
    PreparedSource, SourceSpec, _current_snapshot_id, _eligible_publish_sources, _prepare_sources,
    _publish_prepared_sources, approved_dujiao_sources, approved_intake_sources, merge_sources,
    publish_sources, resolve_intake_shop,
    load_merchant_sources,
)

MAX_PUBLICATION_CONFLICT_RETRIES = 2


def import_legacy_approvals(db, crawler_db: Path, merchant_sources: Path | None = None):
    """One-time cutover: all future approval changes use the main database."""
    from price_radar_http import PinnedHTTPSClient
    if not crawler_db.is_file():
        raise ValueError('authoritative crawler approval database is missing')
    sources = [('dujiao_next', url) for url in approved_dujiao_sources(crawler_db)]
    if merchant_sources and merchant_sources.is_file():
        sources += [('merchant_json', url) for url in load_merchant_sources(merchant_sources)]
    added = skipped = 0
    for platform, url in sources:
        canonical = PinnedHTTPSClient.normalize_url(url)
        if platform == 'dujiao_next':
            canonical = canonical.rstrip('/')
        existing = db.scalar(select(SourceIntake).where(
            or_(SourceIntake.source_key == canonical, func.rtrim(SourceIntake.source_url, '/') == canonical.rstrip('/'))))
        hidden = db.scalar(select(Shop.id).where(Shop.platform == platform, Shop.is_visible.is_(False),
            func.rtrim(Shop.source_url, '/') == canonical.rstrip('/')).limit(1))
        disabled = db.scalar(select(SourceCandidate.id).where(SourceCandidate.status.in_(('disabled','rejected')),
            or_(func.rtrim(SourceCandidate.canonical_url, '/') == canonical.rstrip('/'),
                func.rtrim(SourceCandidate.detected_source_url, '/') == canonical.rstrip('/'))).limit(1))
        if existing or hidden or disabled:
            skipped += 1
            continue
        db.add(SourceIntake(source_type=platform, detected_platform=platform, source_key=canonical,
            source_url=canonical, contact_email='', status='approved', approved_at=utcnow(),
            decision_note='Migrated existing local approval to authoritative main database'))
        db.flush()
        added += 1
    db.commit()
    return {'imported_approvals': added, 'preserved_existing_or_hidden': skipped}


def enqueue(db, kind: str, release: str):
    now = utcnow()
    # A repeatedly crashing worker must not keep the lane occupied forever.
    db.execute(update(CollectorJob).where(CollectorJob.status.in_(("running", "receiving", "retry")), CollectorJob.attempts >= 5,
        CollectorJob.lease_expires_at < now).values(status="failed", active_lane=None, error="collector retry limit reached"))
    db.execute(update(CollectorJob).where(CollectorJob.release != release,
        CollectorJob.status.in_(("queued", "collected", "running", "receiving", "retry")),
        CollectorJob.published_snapshot_id.is_(None)).values(status="failed", active_lane=None, lease_token="", error="collector release retired"))
    lane = "discovery" if kind == "discover" else "catalog"
    ldxp_enabled = os.getenv('COLLECTOR_LDXP_ENABLED', 'true').casefold() in {'1','true','yes','on'}
    if kind in ("inventory", "hot_ldxp"):
        # LDXP browser refreshes run on their own lane beside the slow HTTP catalog
        # scan; catalog scans then leave LDXP to this lane (never an older export).
        if not ldxp_enabled:
            db.commit()
            return {'created': False, 'status': 'empty', 'reason': 'LDXP collection is disabled'}
        lane = "ldxp"
    if kind in ('scan', 'inventory'):
        db.execute(update(CollectorJob).where(CollectorJob.status.in_(("published", "failed")),
            CollectorJob.followup_kind == kind).values(followup_kind='', updated_at=CollectorJob.updated_at))
    active = db.scalar(select(CollectorJob).where(CollectorJob.active_lane == lane))
    if active:
        if kind == "scan" and active.kind == "inventory":
            active.followup_kind = "scan"
        elif kind == "inventory" and active.kind == "hot_ldxp" and active.release == release:
            # A targeted refresh never satisfies the hourly full inventory slot.
            active.followup_kind = "inventory"
        elif kind in ("scan", "inventory") and active.kind == kind and active.release == release:
            # Match the two systemd calendars, including when a long publication
            # delayed acquiring the refresh lock. Coalesce missed hours into one
            # follow-up, and never start a second job in the same lane.
            offset = 1800 if kind == "inventory" else 0
            slot_start = ((_utc_ts(now) - offset) // 3600) * 3600 + offset
            if _utc_ts(active.created_at) < slot_start:
                active.followup_kind = kind
        db.commit()
        return {"job_id": active.id, "created": False, "status": active.status}
    specs = []
    hot_tokens: list[str] = []
    if kind == "hot_ldxp":
        from app.services.offer_probe import select_hot_ldxp_shop_tokens
        max_shops = max(1, min(50, int(os.getenv("HOT_LDXP_SHOP_LIMIT", "20"))))
        stale_minutes = max(3, min(60, int(os.getenv("HOT_LDXP_STALE_MINUTES", "8"))))
        hot_tokens = select_hot_ldxp_shop_tokens(db, max_shops=max_shops, stale_minutes=stale_minutes)
        if not hot_tokens:
            db.commit()
            return {"created": False, "status": "empty", "reason": "no hot LDXP shops due"}
        specs = _eligible_publish_sources(db, [SourceSpec("ldxp", "/data/ldxp_crawler.db")], now=now)[0]
        if not specs:
            db.commit()
            return {"created": False, "status": "empty", "reason": "no approved sources"}
    elif kind == "inventory":
        specs = _eligible_publish_sources(db, [SourceSpec("ldxp", "/data/ldxp_crawler.db")], now=now)[0]
        if not specs:
            db.commit()
            return {'created':False, 'status':'empty', 'reason':'no approved sources'}
    elif kind == "scan":
        specs = merge_sources(approved_intake_sources(db, now=now))
        specs = _eligible_publish_sources(db, specs, now=now)[0]
    manifest = []
    for spec in specs:
        row = {"connector": spec.connector, "source": spec.source, "intake_ids": list(spec.intake_ids)}
        if kind == "hot_ldxp" and spec.connector == "ldxp" and hot_tokens:
            row["hot_tokens"] = hot_tokens
        if spec.connector == "16688":
            shop = resolve_intake_shop(db, source_url=spec.source, source_key=spec.source,
                source_type={"woocommerce-store": "woocommerce"}.get(spec.connector, spec.connector.replace("-", "_")))
            if shop:
                row["shop_token"] = shop["token"]
        manifest.append(row)
    job = CollectorJob(id=str(uuid4()), kind=kind, release=release, active_lane=lane, sources=manifest,
                       baseline_snapshot_id=_current_snapshot_id(db))
    db.add(job)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        active = db.scalar(select(CollectorJob).where(CollectorJob.active_lane == lane))
        if active is None:
            raise
        return {"job_id": active.id, "created": False, "status": active.status}
    return {"job_id": job.id, "created": True, "status": job.status, "sources": len(specs)}


def _utc_ts(value) -> float:
    if value is None:
        return 0.0
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.timestamp()


def _maybe_publish_standalone_kmdian(db, result_dir: Path) -> dict | None:
    """Keep main-host KMDian sync and intake reconciliation moving even when Oracle is offline."""
    if not os.getenv(kmdian.API_KEY_ENV, "").strip():
        return None
    now = utcnow()
    now_ts = _utc_ts(now)
    marker = result_dir / ".kmdian_standalone_at"
    marker_ts = 0.0
    if marker.is_file():
        try:
            marker_ts = float(marker.read_text(encoding="utf-8").strip())
        except (ValueError, OSError):
            marker_ts = 0.0

    last_scan_at = db.scalar(
        select(func.max(CollectorJob.updated_at)).where(
            CollectorJob.kind == "scan",
            CollectorJob.status == "published",
        )
    )
    last_sync_ts = max(marker_ts, _utc_ts(last_scan_at))

    pending_intake_ts = 0.0
    if inspect(db.connection()).has_table("source_intakes"):
        latest_pending = db.scalar(
            select(func.max(SourceIntake.updated_at)).where(
                SourceIntake.source_type == "kmdian",
                SourceIntake.status.in_(("submitted", "approved")),
            )
        )
        pending_intake_ts = _utc_ts(latest_pending)
    db.rollback()

    interval_seconds = max(60, int(os.getenv("KMDIAN_STANDALONE_INTERVAL_SECONDS", "3600")))
    cooldown_seconds = max(30, int(os.getenv("KMDIAN_STANDALONE_COOLDOWN_SECONDS", "120")))
    due_by_intake = pending_intake_ts > last_sync_ts and (now_ts - marker_ts) >= cooldown_seconds
    due_by_age = last_sync_ts > 0 and (now_ts - last_sync_ts) >= interval_seconds
    if not (due_by_intake or due_by_age):
        return None

    from common import ImportLockUnavailable
    record_attempt = True
    try:
        result = publish_sources(
            db,
            [SourceSpec("kmdian", kmdian.API_URL)],
            source_label="kmdian",
            carry_forward_current=True,
            dry_run=False,
        )
        return {
            "published": True,
            "standalone_kmdian": True,
            "snapshot_id": result.snapshot_id,
            "imports": [item.to_dict() for item in result.imports],
        }
    except ImportLockUnavailable:
        record_attempt = False
        raise
    finally:
        if record_attempt:
            try:
                result_dir.mkdir(parents=True, exist_ok=True)
                marker.write_text(f"{_utc_ts(utcnow()):.3f}\n", encoding="utf-8")
            except OSError:
                pass


def publish_ready(db, result_dir: Path, *, release: str | None = None):
    if not release:
        raise ValueError("collector release is required for publication")
    now = utcnow()
    # Finish files for committed snapshots first. Uncommitted, independent
    # inventory can pass a catalog retry, but don't starve an old ready scan.
    priority = case(
        (CollectorJob.published_snapshot_id.is_not(None), 0),
        (CollectorJob.status == "publishing", 1),
        (CollectorJob.updated_at < now - timedelta(hours=2), 2),
        (CollectorJob.kind.in_(("hot_ldxp", "inventory")), 3),
        else_=4,
    )
    job = db.scalar(select(CollectorJob).where(
        CollectorJob.status.in_(("collected", "publishing")),
        or_(CollectorJob.status == "publishing", CollectorJob.lease_expires_at.is_(None),
            CollectorJob.lease_expires_at <= now),
    ).order_by(priority, CollectorJob.created_at, CollectorJob.id).with_for_update(skip_locked=True).limit(1))
    if job is None:
        db.rollback()
        if db.scalar(select(CollectorJob.id).where(CollectorJob.status == "collected").limit(1)):
            db.rollback()
            return {"published": False, "deferred": True, "reason": "publication retry cooling down"}
        standalone = _maybe_publish_standalone_kmdian(db, result_dir)
        if standalone is not None:
            return standalone
        return {"published": False, "reason": "no collected job"}
    identity = job.id
    if release and job.release != release and job.published_snapshot_id is None:
        job.status, job.active_lane, job.error = "failed", None, "collector release retired before publication"
        db.commit()
        return {"job_id": identity, "retired": True}
    if job.kind == "discover":
        job.status, job.active_lane = "published", None
        db.commit()
        return {"job_id": identity, "discovery_complete": True}
    if job.published_snapshot_id is not None:
        snapshot_id = job.published_snapshot_id
        db.rollback()
        from common import publication_lock
        from export_snapshot import DEFAULT_OUTPUT_DIR, export_public_snapshot
        from app.services.snapshot_catalog import read_public_snapshot
        from export_alerts import export_snapshot_alerts, _encoded_report
        with publication_lock(db):
            if _current_snapshot_id(db) == snapshot_id:
                existing = DEFAULT_OUTPUT_DIR / "alerts-latest.json"
                report = json.loads(existing.read_text()) if existing.is_file() else None
                reports = []
                baseline = job.result_summary.get('public_baseline_snapshot_id')
                reuse_report = report and report.get('snapshot_id') == snapshot_id
                if not reuse_report:
                    from app.services.alert_reports import build_alert_report, public_offer_prices
                    previous_prices = public_offer_prices(read_public_snapshot(
                        DEFAULT_OUTPUT_DIR / 'v1' / 'snapshots' / f'{baseline}.json'
                    )) if baseline is not None else {}
                def before_publish(snapshot):
                    if reuse_report:
                        reports.append(report)
                        return
                    reports.append(build_alert_report(snapshot, [], previous_prices=previous_prices, compare_all=True))
                    _encoded_report(reports[-1])
                export_public_snapshot(db, snapshot_id, before_publish=before_publish)
                export_snapshot_alerts(db, snapshot_id, [], output_dir=DEFAULT_OUTPUT_DIR, prepared_report=reports[0])
                db.commit()
        # Recover files, never import or resend an already committed batch.
        job = db.get(CollectorJob, identity, populate_existing=True)
        errors = finish_onboarding(db, job, result_dir)
        job.status, job.active_lane = "published", None
        job.error = "onboarding_pending" if errors else "Recovered committed snapshot; notifications not replayed"
        job.updated_at = utcnow()
        db.commit()
        return {"job_id": identity, "recovered_snapshot": snapshot_id}
    specs = [SourceSpec(s["connector"], s["source"], tuple(s["intake_ids"])) for s in job.sources]
    selected = {i: spec for spec in specs for i in spec.intake_ids}
    filename = result_dir / job.result_file
    if filename.parent.resolve() != result_dir.resolve() or not filename.name.startswith(identity + "-"):
        raise ValueError("invalid stored collector result path")
    kind, raw_sources, queued_at = job.kind, job.sources, job.created_at
    preserve_local_ldxp = kind == 'scan' and not any(spec.connector == 'ldxp' for spec in specs)
    expected_snapshot = job.baseline_snapshot_id
    ldxp_refresh = kind in ("inventory", "hot_ldxp") and bool(specs) and all(spec.connector == "ldxp" for spec in specs)
    if ldxp_refresh:
        # The LDXP lane is serial and catalog scans carry LDXP forward unchanged, so
        # this export is newer than any LDXP data in the current snapshot: rebase on it
        # and label it like the independent LDXP publication catalog scans may cross.
        expected_snapshot = _current_snapshot_id(db)
    if any(spec.connector != 'ldxp' and not spec.intake_ids for spec in specs):
        job.status, job.active_lane, job.error = "failed", None, "source has no authoritative intake approval"
        db.commit()
        return {"job_id": identity, "approval_changed": True}
    job.status, job.lease_expires_at = "publishing", None
    job.result_summary = {**(job.result_summary or {}), "publish_started_at": now.isoformat()}
    job.error = ""
    db.commit()
    try:
        with tempfile.TemporaryDirectory(prefix="collector-publish-") as directory:
            results = parse_bundle(filename, identity, raw_sources, Path(directory))
            prepared = []
            probe_observations: dict[str, datetime] = {}
            for spec, item, manifest in zip(specs, results, raw_sources, strict=True):
                error = None
                if item["status"] == "fetch_failed":
                    error = SourceFetchError(item["error"])
                elif item["status"] == "unavailable":
                    error = SourceUnavailableError(item["error"])
                rows = PreparedSource(
                    spec,
                    Path(item["path"]),
                    error=error,
                    scanned_shop_tokens=set(item.get("scanned_tokens") or []),
                    scanned_shop_tokens_authoritative=bool(item.get("scanned_tokens_authoritative")),
                    closed_shop_tokens=set(item.get("closed_tokens") or []),
                )
                if error is None:
                    for row in rows.records():
                        token = row["token"]
                        rows.shop_tokens.add(token)
                        if not ldxp_refresh or (rows.scanned_shop_tokens_authoritative
                                                and token not in rows.scanned_shop_tokens):
                            continue
                        # A full SQLite export can also contain cached matches.
                        # Only settle probes covered by the entire shop observation.
                        observed = parse_dt(row.get("observed_at") or row["collected_at"])
                        probe_observations[token] = min(observed, probe_observations.get(token, observed))
                    if kind == "hot_ldxp":
                        # Empty/closed shops have no product timestamps. Only the
                        # explicitly requested scan has a reliable lower bound.
                        for token in rows.scanned_shop_tokens.intersection(manifest.get("hot_tokens", [])):
                            probe_observations.setdefault(token, queued_at)
                prepared.append(rows)
            validate_batch_identity(db, prepared)
            db.rollback()
            # This credentialed platform feed runs only on the whitelisted main
            # host. Worker manifests and uploaded records never receive its key.
            # Finish collection before acquiring publication locks/connections.
            if kind == "scan":
                kmdian_key = os.getenv(kmdian.API_KEY_ENV, "").strip()
                if kmdian_key:
                    platform_directory = Path(directory) / "platform-api"
                    platform_directory.mkdir()
                    prepared.extend(_prepare_sources(
                        [SourceSpec("kmdian", kmdian.API_URL)], platform_directory,
                    ))
            result = _publish_prepared_sources(db, prepared, [], expected_snapshot_id=expected_snapshot,
                expected_intakes=selected, source_label="ldxp_hot" if kind == "hot_ldxp" else ("ldxp" if ldxp_refresh else "collector:" + identity),
                carry_forward_current=kind in ("inventory", "hot_ldxp"), dry_run=False, started_at=utcnow(), collector_job_id=identity,
                preserve_local_ldxp=preserve_local_ldxp,
                before_import=lambda active_prepared: validate_batch_identity(db, active_prepared))
        if probe_observations:
            from app.services.offer_probe import mark_ldxp_probes_done
            mark_ldxp_probes_done(db, probe_observations)
        job = db.get(CollectorJob, identity, populate_existing=True)
        onboarding_errors = finish_onboarding(db, job, result_dir)
        job.status, job.active_lane = "published", None
        job.updated_at = utcnow()
        job.error = "onboarding_pending" if onboarding_errors else ""
        db.commit()
        return {"job_id": identity, "published": True, "snapshot_id": result.snapshot_id,
                "imports": [item.to_dict() for item in result.imports]}
    except ImportLockUnavailable as exc:
        db.rollback()
        job = db.get(CollectorJob, identity, populate_existing=True)
        if job is not None and job.published_snapshot_id is None:
            job.status = "collected"
            job.error = ""
            job.updated_at = utcnow()
            db.commit()
        return {"job_id": identity, "deferred": True, "reason": str(exc)}
    except Exception as exc:
        db.rollback()
        job = db.get(CollectorJob, identity, populate_existing=True)
        job.error = f"{type(exc).__name__}: {exc}"[:500]
        if job.published_snapshot_id is None:
            # Replay the validated artifact against a fresh staging baseline on
            # the next tick. Never consume worker attempts or unlock the lane.
            if isinstance(exc, StagedCatalogConflict):
                retries = job.result_summary.get("publication_conflict_retries", 0)
                if retries < MAX_PUBLICATION_CONFLICT_RETRIES:
                    job.result_summary = {**job.result_summary, "publication_conflict_retries": retries + 1}
                    job.status = "collected"
                    job.lease_expires_at = utcnow() + timedelta(seconds=60 * (2 ** retries))
                    db.commit()
                    return {"job_id": identity, "deferred": True, "reason": str(exc), "retry": retries + 1}
            job.status, job.active_lane = "failed", None
        else:
            job.status = "publishing"
        db.commit()
        raise


def validate_batch_identity(db, prepared):
    owners, intake_tokens = {}, {}
    for source in prepared:
        if source.error is not None:
            continue
        for row in source.records():
            token, platform = row["token"], row["source_platform"]
            if owners.setdefault(token, platform) != platform:
                raise ValueError("collector batch contains conflicting shop ownership")
            if row.get("intake_id") is not None:
                intake_tokens.setdefault(row["intake_id"], set()).add(token.casefold())
    tokens = list(owners)
    for start in range(0, len(tokens), 500):
        for shop in db.scalars(select(Shop).where(Shop.token.in_(tokens[start:start + 500]))):
            if shop.platform != owners[shop.token]:
                raise ValueError("collector result conflicts with existing shop ownership")
    ids = list(intake_tokens)
    for start in range(0, len(ids), 500):
        found = {intake.id: intake for intake in db.scalars(select(SourceIntake).where(SourceIntake.id.in_(ids[start:start + 500])))}
        for identity in ids[start:start + 500]:
            intake = found.get(identity)
            if not intake or intake.source_type != "ldxp" or intake_tokens[identity] != {intake.source_key.casefold()}:
                raise ValueError("collector onboarding identity mismatch")


def finish_onboarding(db, job, directory):
    from ldxp_intake import collect_intake_metadata, published_offer_counts, onboard_published_intakes
    skipped = set()
    plan = job.result_summary.get('onboarding_plan')
    if plan is None:
        plan = []
        with tempfile.TemporaryDirectory(prefix="collector-onboard-") as output:
            summaries = parse_bundle(directory / job.result_file, job.id, job.sources, Path(output))
            for spec, summary in zip(job.sources, summaries, strict=True):
                if spec["connector"] != "ldxp" or summary["status"] != "ok":
                    continue
                with Path(summary["path"]).open(encoding="utf-8") as stream:
                    tokens, attempts = collect_intake_metadata(json.loads(line) for line in stream)
                for identity, count in published_offer_counts(db, job.published_snapshot_id, tokens).items():
                    plan.append({'id':identity, 'count':count, 'attempt':attempts[identity], 'tokens':list(tokens[identity])})
        job.result_summary = {**job.result_summary, 'onboarding_plan': plan}
        db.commit()
    counts, attempts = {}, {}
    for item in plan:
        identity = item['id']
        intake = db.get(SourceIntake, identity, populate_existing=True)
        if not intake or intake.source_type != 'ldxp' or {t.casefold() for t in item['tokens']} != {intake.source_key.casefold()} or intake.attempt_count != item['attempt'] or intake.status != 'validated':
            skipped.add(identity)
            continue
        counts[identity], attempts[identity] = item['count'], item['attempt']
    errors = onboard_published_intakes(counts, attempts, api_url=os.getenv('INTAKE_API_URL',''), worker_key=os.getenv('INTAKE_WORKER_KEY',''))
    if skipped:
        job.result_summary = {**job.result_summary, "onboarding_skipped_stale_intake_ids": sorted(skipped)}
    return errors


def cleanup_results(db, directory):
    cutoff = utcnow() - timedelta(days=2)
    for job in db.scalars(select(CollectorJob).where(CollectorJob.status.in_(("published", "failed")), CollectorJob.error != 'onboarding_pending', CollectorJob.updated_at < cutoff,
                                                  CollectorJob.result_file != "").limit(100)):
        path = directory / job.result_file
        if path.parent.resolve() == directory.resolve() and path.name.startswith(job.id + "-"):
            path.unlink(missing_ok=True)
            job.result_file = ""
    db.commit()
    referenced = set(db.scalars(select(CollectorJob.result_file).where(CollectorJob.result_file != "")))
    for path in directory.glob("*"):
        try:
            if path.name not in referenced and path.stat().st_mtime < cutoff.timestamp():
                if path.name.startswith("validate-") and path.is_dir():
                    shutil.rmtree(path)
                elif path.suffix == ".gz":
                    path.unlink()
        except FileNotFoundError:
            continue


def retry_onboarding(db, directory):
    job = db.scalar(select(CollectorJob).where(CollectorJob.status == 'published', CollectorJob.error == 'onboarding_pending',
        CollectorJob.updated_at < utcnow() - timedelta(minutes=5)).order_by(CollectorJob.updated_at).limit(1))
    if not job:
        return
    try:
        errors = finish_onboarding(db, job, directory)
    except (OSError, ValueError) as exc:
        errors = [{'error': type(exc).__name__ + ': ' + str(exc)[:300]}]
    attempts = job.result_summary.get('onboarding_retries', 0) + 1
    job.result_summary = {**job.result_summary, 'onboarding_retries': attempts, 'onboarding_errors': errors}
    job.error = ('onboarding_pending' if attempts < 5 else 'onboarding needs operator attention') if errors else ''
    job.updated_at = utcnow()
    db.commit()


def enqueue_followups(db, release: str):
    pending = set(db.scalars(select(CollectorJob.followup_kind).where(
        CollectorJob.status.in_(("published", "failed")),
        CollectorJob.followup_kind.in_(("scan", "inventory")),
        CollectorJob.release == release,
    )))
    for kind in sorted(pending):
        enqueue(db, kind, release)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("enqueue", "publish", "status", "import-approvals"))
    parser.add_argument("--kind", choices=("scan", "inventory", "hot_ldxp", "discover"), default="inventory")
    parser.add_argument("--release", default=os.getenv("COLLECTOR_RELEASE", ""))
    parser.add_argument("--crawler-db", type=Path)
    parser.add_argument("--merchant-sources", type=Path)
    parser.add_argument("--results", type=Path, default=Path(os.getenv("COLLECTOR_RESULTS_DIR", "/data/collector-results")))
    args = parser.parse_args()
    with session_for(os.environ["DATABASE_URL"]) as db:
        if args.action == "enqueue":
            if not args.release:
                parser.error("COLLECTOR_RELEASE is required")
            result = enqueue(db, args.kind, args.release)
        elif args.action == 'import-approvals':
            if not args.crawler_db:
                parser.error('--crawler-db is required for one-time approval migration')
            result = import_legacy_approvals(db, args.crawler_db, args.merchant_sources)
        elif args.action == "publish":
            result = publish_ready(db, args.results, release=args.release)
            cleanup_results(db, args.results)
            retry_onboarding(db, args.results)
            enqueue_followups(db, args.release)
        else:
            result = [{"id": j.id, "kind": j.kind, "status": j.status, "worker": j.worker_id,
                       "attempts": j.attempts, "updated_at": j.updated_at.isoformat(), "summary": j.result_summary,
                       "snapshot": j.published_snapshot_id, "error": j.error}
                      for j in db.scalars(select(CollectorJob).order_by(CollectorJob.created_at.desc()).limit(10))]
        print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    main()
