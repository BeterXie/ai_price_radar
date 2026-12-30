"""Durable collection worker: only private task API access, never a database URL."""
from __future__ import annotations

import concurrent.futures
import gzip
import json
import logging
import errno
import os
import signal
import sqlite3
from pathlib import Path
import subprocess
import shutil
import tempfile
import sys
import threading
import time
from datetime import datetime, timezone
from uuid import UUID

import httpx
import psutil
from price_radar_http import PinnedHTTPSClient
from price_radar_http.pacing import PacingStorageError
from collector_protocol import CONNECTORS, MAX_COMPRESSED, MAX_EXPANDED, MAX_LINE, MAX_RECORDS, SCHEMA, validate_collected_record
from connectors import get_connector
from connectors.base import SourceUnavailableError
from connectors.platform_16688 import CategoryCache
import source_cache

def _secret(file_env: str, *value_envs: str) -> str:
    path = os.getenv(file_env, "").strip()
    if path:
        value = Path(path).read_text(encoding="utf-8").strip()
        if not value:
            raise RuntimeError(f"{file_env} is empty")
        return value
    for env_name in value_envs:
        value = os.getenv(env_name, "").strip()
        if value:
            return value
    raise RuntimeError(f"one of {file_env} or {'/'.join(value_envs)} is required")


def _release() -> str:
    value = os.getenv("COLLECTOR_RELEASE", "").strip()
    if value:
        return value
    version_file = Path(__file__).parent / "VERSION"
    if version_file.is_file():
        value = version_file.read_text(encoding="utf-8").strip()
        if value:
            return value
    raise RuntimeError("COLLECTOR_RELEASE or VERSION file is required")


logger = logging.getLogger("collector")
CATEGORIES = CategoryCache()
DATA = Path(os.getenv("COLLECTOR_DATA_DIR", "/data"))
API = os.environ["COLLECTOR_API_URL"].rstrip("/")
RELEASE = _release()
WORKER = os.getenv("COLLECTOR_WORKER_ID", "oracle-1")
# Optional lane filter so the LDXP browser worker and the HTTP catalog worker run concurrently.
LANES = [lane.strip() for lane in os.getenv("COLLECTOR_LANES", "").split(",") if lane.strip()]
KEY = _secret("COLLECTOR_KEY_FILE", "COLLECTOR_WORKER_KEY", "COLLECTOR_KEY")
HEADERS = {"X-Collector-Worker-Key": KEY}
KEYWORDS = json.loads((Path(__file__).parent / "collection-keywords.json").read_text(encoding="utf-8"))


class CollectionCapacityError(RuntimeError):
    pass


class TaskPolicyError(ValueError):
    pass


def terminate_tree(process):
    try:
        children = psutil.Process(process.pid).children(recursive=True)
    except psutil.NoSuchProcess:
        children = []
    for child in children:
        try:
            child.terminate()
        except psutil.NoSuchProcess:
            pass
    process.terminate()
    _, alive = psutil.wait_procs(children, timeout=5)
    for child in alive:
        try:
            child.kill()
        except psutil.NoSuchProcess:
            pass
    try:
        process.wait(timeout=5)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait(timeout=5)


def request(path, body):
    with httpx.Client(timeout=20, follow_redirects=False, trust_env=False) as client:
        response = client.post(API + path, json=body, headers=HEADERS)
        response.raise_for_status()
        return response.json()


def send_inventory(job, cursor):
    """Read committed shop results in insertion order while the browser continues scanning."""
    path = DATA / "ldxp_crawler.db"
    if not path.is_file():
        return cursor
    start = datetime.fromisoformat(job["created_at"]).astimezone(timezone.utc).replace(microsecond=0)
    conn = sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True, timeout=2)
    try:
        rows = conn.execute("""
            SELECT m.id, m.token, m.product_key, m.product_url, m.collected_at,
                   m.stock_count, m.product_status, m.listed_price
            FROM matches m JOIN candidates c ON c.token=m.token
            WHERE m.id > ? AND m.collected_at >= ? AND c.status='success'
            ORDER BY m.id LIMIT 400
        """, (cursor, start.isoformat())).fetchall()
    finally:
        conn.close()
    if not rows:
        return cursor
    permitted = set(job["sources"][0].get("hot_tokens") or []) if job["kind"] == "hot_ldxp" else None
    observations = []
    for _, shop, key, url, observed_at, count, status, price in rows:
        if permitted is not None and shop not in permitted:
            continue
        if any(not isinstance(value, str) or not 1 <= len(value) <= limit
               for value, limit in ((shop, 128), (key, 300), (url, 2048))):
            continue
        if count is not None and (type(count) is not int or not 0 <= count <= 2147483647):
            continue
        try:
            if datetime.fromisoformat(observed_at).tzinfo is None:
                continue
        except (TypeError, ValueError):
            continue
        observations.append({
            "shop": shop, "key": key, "url": url, "observed_at": observed_at, "count": count,
            "status": str(status or "")[:80],
            "price": f"{price:.2f}" if isinstance(price, (int, float)) and 0.01 <= price <= 9999999999.99 else None,
        })
    if observations:
        result = request(f"/api/v1/internal/collectors/{job['id']}/inventory",
                         {"token": job["token"], "observations": observations})
        if not result.get("ok"):
            raise RuntimeError("inventory checkpoint was not acknowledged")
    return rows[-1][0]


def checkpoint_inventory(job, cursor):
    try:
        return send_inventory(job, cursor)
    except Exception as exc:
        # Losing an optional checkpoint must never revoke a healthy lease.
        logger.warning("inventory checkpoint deferred job=%s error=%s", job["id"], type(exc).__name__)
        return cursor


def drain_inventory(job, lost, *, deadline=None):
    # A burst from a large shop can span several 400-row requests. Catch up
    # between renewals, but always yield to lease maintenance.
    cursor = job.get("inventory_cursor", 0)
    while not lost.is_set():
        if deadline is not None and (time.monotonic() >= deadline or job.get("draining_inventory")):
            return
        next_cursor = checkpoint_inventory(job, cursor)
        if next_cursor <= cursor:
            return
        cursor = next_cursor
        job["inventory_cursor"] = max(job.get("inventory_cursor", 0), cursor)


def heartbeat(job, stopped, lost):
    failures = 0
    while not stopped.wait(30):
        try:
            reply = request(f"/api/v1/internal/collectors/{job['id']}/heartbeat", {"token": job["token"]})
            failures = 0
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code in (401, 403, 409):
                lost.set()
                return
            failures += 1
        except Exception:
            failures += 1
        if failures >= 3:
            lost.set()
            return
        if not failures and job["kind"] in ("inventory", "hot_ldxp") and not stopped.is_set():
            if job["kind"] == "inventory" and "priority_shops" in reply:
                try:
                    atomic_json(DATA / "jobs" / str(UUID(job["id"])) / "priority.json", reply["priority_shops"])
                except OSError as exc:
                    logger.warning("priority list deferred job=%s error=%s", job["id"], type(exc).__name__)
            drain_inventory(job, lost, deadline=time.monotonic() + 8)


def run_command(args, lost, *, capture=False):
    output = tempfile.TemporaryFile(mode="w+t") if capture else None
    process = subprocess.Popen(args, stdout=output if capture else sys.stderr, stderr=sys.stderr)
    try:
        while process.poll() is None:
            if lost.wait(1):
                raise SystemExit("collector lease lost; restarting isolated worker")
        if process.returncode:
            raise RuntimeError(f"collector subprocess failed ({process.returncode})")
        if output:
            output.seek(0)
            result = output.read(1024 * 1024)
            return json.loads(result)
    finally:
        if process.poll() is None:
            terminate_tree(process)
        if output:
            output.close()


def _env_int(name, default, low, high):
    return max(low, min(high, int(os.getenv(name, str(default)) or default)))


def ldxp_scan_passes(kind, *, hot_tokens: list[str] | None = None):
    """Browser passes for one job.

    The dedicated LDXP inventory lane refreshes every matched shop, then a bounded pass
    over intakes, new and least-recently-scanned candidates (catalog scans no longer
    carry LDXP). Parallel egress lanes are opt-in per host via a proxy file.
    """
    lanes = []
    proxy_file = os.getenv("COLLECTOR_LDXP_PROXY_FILE", "").strip()
    workers = _env_int("COLLECTOR_LDXP_WORKERS", 1, 1, 8)
    if proxy_file and workers > 1:
        lanes = ["--workers", str(workers), "--proxy-file", proxy_file]
    if kind == "hot_ldxp":
        cleaned = [str(t).strip() for t in (hot_tokens or []) if str(t or "").strip()]
        if not cleaned:
            return []
        return [["--tokens", ",".join(cleaned), "--limit", str(len(cleaned)), *lanes]]
    if kind != "inventory":
        return [["--limit", "100", *lanes]]
    passes = [["--matched-only", "--limit", str(_env_int("COLLECTOR_LDXP_INVENTORY_LIMIT", 0, 0, 5000)), *lanes]]
    extra = _env_int("COLLECTOR_LDXP_EXTRA_SCAN", 60, 0, 1000)
    if extra:
        passes.append(["--limit", str(extra), *lanes])
    return passes


def scan(kind, lost, *, hot_tokens: list[str] | None = None, priority_file: Path | None = None):
    for index, pass_args in enumerate(ldxp_scan_passes(kind, hot_tokens=hot_tokens)):
        args = ["xvfb-run", "-a", sys.executable, "/app/ldxp_gpt_crawler.py", "scan",
                "--db", str(DATA / "ldxp_crawler.db"), "--rescan", "--browser-profile", str(DATA / "browser_profile"),
                "--storage-state", str(DATA / "browser_state.json"), *pass_args,
                "--shop-timeout", "120", "--page-wait", "2", "--request-interval", "2",
                "--manual-challenge-seconds", "0", "--circuit-breaker", "3",
                "--keywords", *KEYWORDS]
        if priority_file and kind == "inventory" and index == 0:
            args.extend(["--priority-file", str(priority_file)])
        run_command(args, lost)
        with sqlite3.connect(str(DATA / "ldxp_crawler.db")) as db:
            row = db.execute("SELECT attempted,successful,circuit_broken FROM scan_runs ORDER BY id DESC LIMIT 1").fetchone()
        # The first pass must succeed; a later bounded pass may legitimately find nothing to scan.
        if not row or row[2] or (row[1] == 0 and (index == 0 or row[0] > 0) and kind != "hot_ldxp"):
            raise RuntimeError("browser scan did not produce a successful collection")


def discover(lost):
    args = [sys.executable, "/app/ldxp_gpt_crawler.py", "discover-sources", "--db", str(DATA / "ldxp_crawler.db"),
            "--seed-file", "/config/general_seeds.txt", "--api-url", API,
            "--sources", "seed,16688,commoncrawl,bing,github", "--request-interval", "2",
            "--max-raw-urls", "2000", "--max-unique-candidates", "1000", "--keywords", *KEYWORDS]
    result = run_command(args, lost, capture=True)
    if os.getenv('COLLECTOR_LDXP_ENABLED','true').casefold() in {'true','1','yes','on'}:
        run_command([sys.executable, "/app/ldxp_gpt_crawler.py", "discover", "--db", str(DATA / "ldxp_crawler.db"),
                     "--seed-file", "/config/seeds.txt", "--sources", "seed,bing,commoncrawl", "--max-discovered", "500",
                     "--keywords", *KEYWORDS], lost)
    if any(result.get("failures", {}).get(key) for key in ("run_create", "batch_upsert", "run_finish")):
        raise RuntimeError("source discovery did not completely report its run")


def collect(job, lost):
    identity = str(UUID(job["id"]))
    if job["release"] != RELEASE or job["kind"] not in {"scan", "inventory", "hot_ldxp", "discover"}:
        raise ValueError("unexpected collector task")
    sources = job["sources"]
    if not isinstance(sources, list) or len(sources) > 5000:
        raise ValueError("invalid source manifest")
    for spec in sources:
        if spec["connector"] not in CONNECTORS:
            raise ValueError("unsupported connector")
        if spec['connector']=='ldxp' and os.getenv('COLLECTOR_LDXP_ENABLED','true').casefold() not in {'true','1','yes','on'}:
            raise TaskPolicyError('LDXP collection is disabled on this worker')
        if spec["connector"] != "ldxp":
            PinnedHTTPSClient.normalize_url(spec["source"])
        elif spec["source"] != "/data/ldxp_crawler.db":
            raise ValueError("invalid browser collection source")
    directory = DATA / "jobs" / identity
    directory.mkdir(parents=True, exist_ok=True)
    manifest = directory / "manifest.json"
    if manifest.exists() and json.loads(manifest.read_text()) != sources:
        raise ValueError("job manifest changed across attempts")
    if not manifest.exists():
        atomic_json(manifest, sources)
    bundle = directory / "result.jsonl.gz"
    if bundle.exists() and time.time() - bundle.stat().st_mtime < 3600:
        deliver_bundle(job, bundle, lost)
        return
    scan_done = directory / "scan.done"
    needs_browser = any(spec["connector"] == "ldxp" for spec in sources)
    if job["kind"] == "discover":
        if not scan_done.exists():
            discover(lost)
            scan_done.touch()
    elif needs_browser and (not scan_done.exists() or time.time() - scan_done.stat().st_mtime > 3600):
        # Never let a new scan marker make an old first-source checkpoint valid.
        (directory / "0.status.json").unlink(missing_ok=True)
        hot_tokens = []
        if job["kind"] == "hot_ldxp":
            for spec in sources:
                if spec["connector"] == "ldxp":
                    hot_tokens.extend(str(t).strip() for t in (spec.get("hot_tokens") or []) if str(t or "").strip())
        scan(job["kind"], lost, hot_tokens=hot_tokens or None, priority_file=directory / "priority.json")
        if job["kind"] in ("inventory", "hot_ldxp") and job.get("created_at"):
            job["draining_inventory"] = True
            drain_inventory(job, lost)
        scan_done.touch()
    totals = {"bytes": 0, "count": 0}
    budget_lock = threading.Lock()
    abort = threading.Event()
    total_sources = len(sources)
    use_pool = bool(os.getenv("COLLECTOR_16688_PROXY_POOL_FILE", "").strip())

    def collect_one(index, spec):
        if lost.is_set():
            raise RuntimeError("collector lease lost")
        if abort.is_set():
            return
        status_path = directory / f"{index}.status.json"
        target = directory / f"{index}.jsonl"
        if status_path.exists() and target.exists() and time.time() - status_path.stat().st_mtime < 3600:
            try:
                checkpoint = json.loads(status_path.read_text())
                if checkpoint.get("status") in ("ok", "fetch_failed", "unavailable") and type(checkpoint.get("count")) is int and checkpoint.get('bytes') == target.stat().st_size:
                    with budget_lock:
                        totals["bytes"] += target.stat().st_size
                        totals["count"] += checkpoint['count']
                        if totals["bytes"] > MAX_EXPANDED or totals["count"] > MAX_RECORDS:
                            raise CollectionCapacityError("collection exceeds size limit")
                    return
            except (ValueError, OSError):
                status_path.unlink(missing_ok=True)
        count, status, error = 0, "ok", ""
        scanned_tokens_meta: list[str] = []
        closed_tokens_meta: list[str] = []
        hot_token_filter = (
            {str(t).strip() for t in (spec.get("hot_tokens") or []) if str(t or "").strip()}
            if job["kind"] == "hot_ldxp" and spec["connector"] == "ldxp"
            else set()
        )
        cached_records = source_cache.load(DATA, spec) if os.getenv('COLLECTOR_16688_CACHE', '') == 'true' else None
        temporary = target.with_suffix(".tmp")
        writing = True
        try:
            with temporary.open("w", encoding="utf-8") as out:
                writing = False
                local_source = DATA / "ldxp_crawler.db" if spec["connector"] == "ldxp" else spec["source"]
                source_bytes = 0
                if cached_records is not None:
                    records = cached_records
                elif not use_pool and spec["connector"] == "16688" and spec.get("shop_token"):
                    records = get_connector("16688")(
                        local_source, category_cache=CATEGORIES, verified_token=spec["shop_token"],
                    )
                else:
                    records = get_connector(spec["connector"])(local_source)
                for record in records:
                    if lost.is_set():
                        raise RuntimeError("collector lease lost")
                    if abort.is_set():
                        return
                    if hot_token_filter and str(record.get("token") or "").strip() not in hot_token_filter:
                        continue
                    record.setdefault("observed_at", record.get("collected_at") or datetime.now(timezone.utc).isoformat())
                    validate_collected_record(record, spec)
                    line = json.dumps(record, ensure_ascii=False, default=json_default) + "\n"
                    if len(line.encode()) > MAX_LINE - 64:
                        raise CollectionCapacityError("source record exceeds size limit")
                    source_bytes += len(line.encode()) + 32
                    with budget_lock:
                        if totals["bytes"] + source_bytes > MAX_EXPANDED or totals["count"] + count >= MAX_RECORDS:
                            raise CollectionCapacityError("collection exceeds size limit")
                    writing = True
                    out.write(line)
                    writing = False
                    count += 1
                if spec["connector"] == "ldxp":
                    from connectors.ldxp import load_scanned_shop_states
                    all_scanned, all_closed = load_scanned_shop_states(local_source)
                    if hot_token_filter:
                        all_scanned = all_scanned & hot_token_filter
                        all_closed = all_closed & hot_token_filter
                    scanned_tokens_meta = sorted(all_scanned)[:5000]
                    closed_tokens_meta = sorted(all_closed)[:5000]
                writing = True
                out.flush()
                os.fsync(out.fileno())
            temporary.replace(target)
        except Exception as exc:
            if lost.is_set() or isinstance(exc, (CollectionCapacityError, PacingStorageError)) or (writing and isinstance(exc, OSError)) or (
                isinstance(exc, OSError) and exc.errno in {errno.ENOSPC, errno.EDQUOT, errno.EACCES, errno.EROFS}
            ):
                abort.set()
                raise
            status = "unavailable" if isinstance(exc, SourceUnavailableError) else "fetch_failed"
            error = type(exc).__name__ + ": " + str(exc)[:350]
            count = 0
            target.write_text("")
            temporary.unlink(missing_ok=True)
        size = target.stat().st_size
        with budget_lock:
            totals["bytes"] += size
            totals["count"] += count
            if totals["bytes"] > MAX_EXPANDED or totals["count"] > MAX_RECORDS:
                abort.set()
                raise CollectionCapacityError("collection exceeds size limit")
        if status == 'ok' and cached_records is None and os.getenv('COLLECTOR_16688_CACHE', '') == 'true':
            try:
                source_cache.store(DATA, spec, target, count)
            except OSError:
                logger.warning('16688 source cache unavailable; complete source result remains valid')
        status_doc = {"status": status, "count": count, "error": error, 'bytes': size}
        if spec["connector"] == "ldxp":
            status_doc["scanned_tokens"] = scanned_tokens_meta
            if closed_tokens_meta:
                status_doc["closed_tokens"] = closed_tokens_meta
        else:
            if scanned_tokens_meta:
                status_doc["scanned_tokens"] = scanned_tokens_meta
            if closed_tokens_meta:
                status_doc["closed_tokens"] = closed_tokens_meta
        atomic_json(status_path, status_doc)
        logger.info("source %d/%d connector=%s status=%s records=%d cached=%s", index + 1, total_sources, spec["connector"], status, count, cached_records is not None)

    http_workers = _env_int("COLLECTOR_HTTP_WORKERS", 1, 1, 16)
    if http_workers <= 1 or total_sources <= 1 or needs_browser:
        for index, spec in enumerate(sources):
            collect_one(index, spec)
    else:
        with concurrent.futures.ThreadPoolExecutor(max_workers=http_workers, thread_name_prefix="collector-http") as pool:
            # One direct origin has one shared pacing lock. Competing for it
            # wastes the lock deadline and starves unrelated sites. Keep its
            # requests serial while other origins use the remaining slots.
            def direct_shops():
                for index, spec in enumerate(sources):
                    if spec["connector"] == "16688":
                        collect_one(index, spec)

            futures = [] if use_pool else [pool.submit(direct_shops)]
            futures.extend(
                pool.submit(collect_one, index, spec)
                for index, spec in enumerate(sources)
                if use_pool or spec["connector"] != "16688"
            )
            first_error = None
            for future in concurrent.futures.as_completed(futures):
                try:
                    future.result()
                except Exception as exc:
                    if first_error is None:
                        first_error = exc
                        abort.set()
            if first_error is not None:
                raise first_error
    temporary_bundle = directory / "result.jsonl.gz.part"
    with gzip.open(temporary_bundle, "wt", encoding="utf-8") as out:
        expanded = records_total = 0
        def emit(value):
            nonlocal expanded, records_total
            line=json.dumps(value, ensure_ascii=False, default=json_default) + "\n"
            expanded += len(line.encode())
            records_total += value["type"] == "record"
            if expanded > MAX_EXPANDED or records_total > MAX_RECORDS:
                raise CollectionCapacityError("collection protocol limit exceeded")
            out.write(line)
        emit({"type": "header", "schema": SCHEMA, "job_id": identity})
        for index, spec in enumerate(sources):
            emit({"type": "source", "index": index, "connector": spec["connector"], "source": spec["source"]})
            with (directory / f"{index}.jsonl").open(encoding="utf-8") as records:
                for line in records:
                    emit({"type": "record", "record": json.loads(line)})
            emit({"type": "end", **json.loads((directory / f"{index}.status.json").read_text())})
        emit({"type": "complete", "sources": len(sources)})
    temporary_bundle.replace(bundle)
    deliver_bundle(job, bundle, lost)


def deliver_bundle(job, bundle, lost):
    """Retry complete results without refreshing source timestamps or refetching."""
    identity = job['id']
    if lost.is_set():
        raise RuntimeError('collector lease lost')
    if bundle.stat().st_size > MAX_COMPRESSED:
        raise CollectionCapacityError("result exceeds transport limit")
    with bundle.open("rb") as content, httpx.Client(timeout=900, trust_env=False, follow_redirects=False) as client:
        response = client.put(API + f"/api/v1/internal/collectors/{identity}/result", content=content,
                              headers={**HEADERS, "X-Collector-Lease": job["token"], "Content-Type": "application/gzip",
                                       "Content-Length": str(bundle.stat().st_size)})
        response.raise_for_status()
    logger.info("collection delivered job=%s sources=%d", identity, len(job['sources']))
    (bundle.parent / "delivered").touch()


def cleanup_jobs(active=None):
    if os.getenv('COLLECTOR_16688_CACHE', '') == 'true':
        try:source_cache.cleanup(DATA)
        except OSError:logger.warning('16688 cache cleanup unavailable')
    for old in (DATA / "jobs").glob("*"):
        marker = old / "delivered"
        age_marker=marker if marker.exists() else old / "manifest.json"
        retention=2 if marker.exists() else 7
        if old.name != active and old.is_dir() and not old.is_symlink() and age_marker.exists() and time.time()-age_marker.stat().st_mtime > retention*86400:
            shutil.rmtree(old, ignore_errors=True)


def atomic_json(path, value):
    temporary=path.with_suffix(".part")
    with temporary.open('w', encoding='utf-8') as stream:
        stream.write(json.dumps(value))
        stream.flush()
        os.fsync(stream.fileno())
    temporary.replace(path)
    if os.name == 'posix':
        descriptor = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(descriptor)
        finally:
            os.close(descriptor)


def json_default(value):
    if hasattr(value, "as_tuple"):
        return str(value)
    raise TypeError(type(value).__name__)


def main():
    def shutdown(*_):
        raise SystemExit("collector stopping")
    signal.signal(signal.SIGTERM, shutdown)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    for name in ("INTAKE_WORKER_KEY", "DISCOVERY_WORKER_KEY"):
        path = os.getenv(name + "_FILE")
        if path:
            value = Path(path).read_text().strip()
            if not value:
                raise RuntimeError(name + '_FILE is empty')
            os.environ[name] = value
    while True:
        try:
            cleanup_jobs()
            claim = {"worker_id": WORKER, "release": RELEASE}
            if LANES:
                claim["lanes"] = LANES
            job = request("/api/v1/internal/collectors/claim", claim)
            if job is None:
                time.sleep(10)
                continue
            stopped, lost = threading.Event(), threading.Event()
            keepalive = threading.Thread(target=heartbeat, args=(job, stopped, lost), daemon=True)
            keepalive.start()
            try:
                collect(job, lost)
            except Exception as exc:
                logger.warning("collection failed job=%s error=%s", job["id"], type(exc).__name__)
                if not lost.is_set():
                    request(f"/api/v1/internal/collectors/{job['id']}/failure",
                            {"token": job["token"], "error": type(exc).__name__ + ": " + str(exc)[:350],
                             'retryable': not isinstance(exc, (CollectionCapacityError, TaskPolicyError))})
            finally:
                stopped.set()
                keepalive.join(timeout=25)
        except Exception as exc:
            logger.warning("task API unavailable: %s", type(exc).__name__)
            time.sleep(15)


if __name__ == "__main__":
    main()
