#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

MODE="${1:-scan}"
DATA_DIR="$ROOT/data/crawler"
CRAWLER_DB="$DATA_DIR/ldxp_crawler.db"
MERCHANT_SOURCES="$DATA_DIR/merchant_sources.json"
COMPOSE=(docker compose -f docker-compose.yml -f docker-compose.pricememo.yml)
CRAWLER_CONTAINER_NAME="ai-price-radar-crawler-run-${MODE}"
KEYWORD_TEXT=$(PYTHONIOENCODING=utf-8 python3 -c 'import json,sys; words=json.load(open(sys.argv[1], encoding="utf-8")); valid=isinstance(words,list) and words and all(isinstance(w,str) and w.strip() and "\n" not in w for w in words); valid or sys.exit("invalid collection keywords"); print("\n".join(words))' config/collection-keywords.json)
mapfile -t KEYWORDS <<< "$KEYWORD_TEXT"

cleanup_crawler_container() {
  docker rm -f "$CRAWLER_CONTAINER_NAME" >/dev/null 2>&1 || true
}

cleanup_browser_profile_singletons() {
  local profile="$DATA_DIR/browser_profile"
  local name path
  for name in SingletonLock SingletonSocket SingletonCookie; do
    path="$profile/$name"
    if [[ -L "$path" ]]; then
      unlink "$path"
    elif [[ -e "$path" ]]; then
      echo "refusing to remove non-symlink browser profile singleton: $path" >&2
      return 6
    fi
  done
}

trap 'cleanup_crawler_container' EXIT
trap 'exit 143' TERM INT HUP

mkdir -p "$DATA_DIR/output" "$DATA_DIR/backups"
if [ "$(id -u)" = "0" ]; then
  chown 10001:10001 "$DATA_DIR" "$DATA_DIR/output"
fi
chmod 700 "$DATA_DIR" "$DATA_DIR/output" "$DATA_DIR/backups"
exec 9>"$DATA_DIR/.refresh.lock"
if [[ "$MODE" == "inventory" ]]; then
  if ! flock -n 9; then
    echo "another crawler refresh is already running; this schedule was skipped"
    exit 0
  fi
else
  # Scheduled scan/ldxp-only/discover jobs wait for the active inventory batch
  # so a tight inventory cadence cannot starve newly submitted shops.
  if ! flock -w "${REFRESH_LOCK_WAIT_SECONDS:-3600}" 9; then
    echo "crawler refresh lock busy after wait; this schedule was skipped"
    exit 0
  fi
fi

check_background_memory() {
  local status
  python3 scripts/check_memory_budget.py --required-mib "$1" && return 0
  status=$?
  if [[ "$status" -eq 75 ]]; then
    exit 0
  fi
  return "$status"
}

# Keep headroom for foreground requests before allocating a browser container.
check_background_memory 1100

run_crawler() {
  cleanup_crawler_container
  "${COMPOSE[@]}" run --rm --name "$CRAWLER_CONTAINER_NAME" crawler "$@"
}

run_browser_crawler() {
  cleanup_crawler_container
  cleanup_browser_profile_singletons
  "${COMPOSE[@]}" run --rm --name "$CRAWLER_CONTAINER_NAME" --entrypoint xvfb-run crawler \
    -a python ldxp_gpt_crawler.py "$@"
}

run_dujiao_discovery() {
  run_crawler discover-dujiao \
    --db /data/ldxp_crawler.db \
    --seed-file /config/dujiao_seeds.txt \
    --sources "${DISCOVERY_DUJIAO_SOURCES:-seed,bing,github}" \
    --bing-pages "${DISCOVERY_BING_PAGES:-5}" \
    --bing-count "${DISCOVERY_BING_COUNT:-30}" \
    --github-pages "${DISCOVERY_GITHUB_PAGES:-3}" \
    --github-count "${DISCOVERY_GITHUB_COUNT:-100}" \
    --github-max-candidates "${DISCOVERY_GITHUB_MAX_CANDIDATES:-300}" \
    --max-new-candidates "${DISCOVERY_MAX_NEW_CANDIDATES:-1000}" \
    --max-processed-candidates "${DISCOVERY_MAX_PROCESSED_CANDIDATES:-3000}" \
    --reverify-stale-hours "${DISCOVERY_REVERIFY_STALE_HOURS:-24}" \
    --request-interval "${DISCOVERY_REQUEST_INTERVAL_SECONDS:-2}" \
    --keywords "${KEYWORDS[@]}"
}

run_source_discovery() {
  run_crawler discover-sources \
    --db /data/ldxp_crawler.db \
    --seed-file /config/general_seeds.txt \
    --api-url "${DISCOVERY_API_URL:-http://api:8000}" \
    --sources "${DISCOVERY_SOURCES:-seed,16688,commoncrawl,bing,github}" \
    --max-raw-urls "${DISCOVERY_MAX_RAW_URLS:-2000}" \
    --max-unique-candidates "${DISCOVERY_MAX_NEW_CANDIDATES:-1000}" \
    --request-interval "${DISCOVERY_REQUEST_INTERVAL_SECONDS:-2}" \
    --bing-pages "${DISCOVERY_BING_PAGES:-5}" \
    --bing-count "${DISCOVERY_BING_COUNT:-30}" \
    --bing-delay "${DISCOVERY_BING_DELAY_SECONDS:-2}" \
    --github-pages "${DISCOVERY_GITHUB_PAGES:-3}" \
    --github-count "${DISCOVERY_GITHUB_COUNT:-100}" \
    --github-max-candidates "${DISCOVERY_GITHUB_MAX_CANDIDATES:-300}" \
    --cc-indexes "${DISCOVERY_COMMONCRAWL_INDEXES:-2}" \
    --cc-max-urls "${DISCOVERY_COMMONCRAWL_MAX_URLS:-500}" \
    --16688-source-pages "${DISCOVERY_16688_SOURCE_PAGES:-10}" \
    --keywords "${KEYWORDS[@]}"
}

case "$MODE" in
  discover|ldxp-discover)
    # Run unified public-source discovery first so 16688 is not delayed by legacy Dujiao revalidation.
    if [[ "$MODE" == "discover" ]]; then run_source_discovery; fi
    run_crawler discover \
      --db /data/ldxp_crawler.db \
      --keywords "${KEYWORDS[@]}" \
      --seed-file /config/seeds.txt \
      --sources seed,bing,commoncrawl \
      --bing-pages 5 \
      --cc-indexes 3 \
      --max-discovered 500
    # Dujiao-Next discovery is suspended by default
    if [[ "$MODE" == "discover" && "${ENABLE_DUJIAO_DISCOVERY:-false}" == "true" ]]; then
      run_dujiao_discovery
    else
      echo "dujiao_next discovery is currently disabled (ENABLE_DUJIAO_DISCOVERY=false)"
    fi
    exit 0
    ;;
  full)
    run_browser_crawler all \
      --db /data/ldxp_crawler.db \
      --rescan \
      --keywords "${KEYWORDS[@]}" \
      --seed-file /config/seeds.txt \
      --sources seed,bing,commoncrawl \
      --max-discovered 500 \
      --browser-profile /data/browser_profile \
      --storage-state /data/browser_state.json \
      --output-dir /data/output \
      --limit 100 \
      --shop-timeout 120 \
      --request-interval 2.0 \
      --manual-challenge-seconds 0 \
      --circuit-breaker 3
    if [[ "${ENABLE_DUJIAO_DISCOVERY:-false}" == "true" ]]; then
      run_dujiao_discovery
    else
      echo "dujiao_next discovery is currently disabled (ENABLE_DUJIAO_DISCOVERY=false)"
    fi
    ;;
  inventory)
    if [[ ! -f "$CRAWLER_DB" ]]; then
      echo "crawler database is missing; inventory scan skipped"
      exit 0
    fi
    run_browser_crawler scan \
      --db /data/ldxp_crawler.db \
      --rescan \
      --matched-only \
      --keywords "${KEYWORDS[@]}" \
      --browser-profile /data/browser_profile \
      --storage-state /data/browser_state.json \
      --limit "${INVENTORY_SCAN_LIMIT:-150}" \
      --shop-timeout 120 \
      --request-interval 2.0 \
      --manual-challenge-seconds 0 \
      --circuit-breaker 3
    ;;
  scan|ldxp-only)
    if [[ ! -f "$CRAWLER_DB" ]]; then
      if [[ "$MODE" == "ldxp-only" ]]; then
        echo "crawler database is missing; run '$0 ldxp-discover', then retry '$0 ldxp-only'" >&2
      else
        echo "crawler database is missing; run '$0 full' once first" >&2
      fi
      exit 2
    fi
    run_browser_crawler scan \
      --db /data/ldxp_crawler.db \
      --rescan \
      --keywords "${KEYWORDS[@]}" \
      --browser-profile /data/browser_profile \
      --storage-state /data/browser_state.json \
      --limit 100 \
      --shop-timeout 120 \
      --request-interval 2.0 \
      --manual-challenge-seconds 0 \
      --circuit-breaker 3
    ;;
  *)
    echo "usage: $0 {full|scan|inventory|ldxp-only|discover|ldxp-discover}" >&2
    exit 2
    ;;
esac

SUMMARY="$(python3 - "$CRAWLER_DB" <<'PY'
import json
import sqlite3
import sys

db = sqlite3.connect(sys.argv[1])
db.row_factory = sqlite3.Row
row = db.execute("SELECT * FROM scan_runs ORDER BY id DESC LIMIT 1").fetchone()
if row is None:
    raise SystemExit("crawler database validation failed")
print(json.dumps({
    "run_id": row["id"],
    "attempted": row["attempted"],
    "successful": row["successful"],
    "failed": row["failed"],
    "blocked": row["blocked"],
    "matches": row["matches"],
    "circuit_broken": bool(row["circuit_broken"]),
}, ensure_ascii=False))
db.close()
PY
)"
echo "scan summary: $SUMMARY"

SUCCESSFUL="$(python3 -c 'import json,sys; print(json.loads(sys.argv[1])["successful"])' "$SUMMARY")"
if [[ "$SUCCESSFUL" -eq 0 ]]; then
  echo "scan had no successful shops; production import skipped" >&2
  exit 4
fi

STAMP="$(date +%Y%m%d_%H%M%S)"
PUBLISH_DB="$DATA_DIR/backups/ldxp_publish_${STAMP}.db"
python3 scripts/build_crawler_publish_db.py "$CRAWLER_DB" "$PUBLISH_DB"
find "$DATA_DIR/backups" -maxdepth 1 -type f -name 'ldxp_publish_*.db' \
  ! -path "$PUBLISH_DB" -delete

if [[ "$MODE" == "inventory" || "$MODE" == "ldxp-only" ]]; then
  PUBLISH_ARGS=(
    python sync_source.py
    --connector ldxp
    --source /tmp/ldxp_publish.db
  )
else
  PUBLISH_ARGS=(
    python publish_catalog.py
    --ldxp-db /tmp/ldxp_publish.db
    --dujiao-db /tmp/ldxp_publish.db
  )
  if [[ -f "$MERCHANT_SOURCES" ]]; then
    PUBLISH_ARGS+=(--merchant-sources /workspace/data/crawler/merchant_sources.json)
  fi
fi

# The importer runs as uid 10001 (non-root) and only receives the paths it
# needs: pipeline code (read-only), the publish database (read-only), the
# optional merchant sources file, and the writable public snapshot directory
# the API and Web serve. The repo (including .env) is never mounted into the
# container; configuration enters via --env-file only.
PUBLIC_DATA_DIR="$ROOT/apps/web/public/data"
mkdir -p "$PUBLIC_DATA_DIR"
mkdir -p "$ROOT/data/kmdian-details"
if [[ "$(id -u)" -eq 0 ]]; then
  chown 10001:10001 "$ROOT/data/kmdian-details"
  chmod 0700 "$ROOT/data/kmdian-details"
fi

IMPORTER_MOUNTS=(
  -v "$ROOT/pipeline:/workspace/pipeline:ro"
  -v "$PUBLIC_DATA_DIR:/workspace/apps/web/public/data"
  -v "$PUBLISH_DB:/tmp/ldxp_publish.db:ro"
  -v "$ROOT/data/kmdian-details:/data/kmdian-details"
)
if [[ -f "$MERCHANT_SOURCES" ]]; then
  IMPORTER_MOUNTS+=(-v "$MERCHANT_SOURCES:/workspace/data/crawler/merchant_sources.json:ro")
fi

check_background_memory 900

docker run --rm \
  --cpu-shares 128 \
  --oom-score-adj 500 \
  --user 10001:10001 \
  --cpus 1.0 \
  --memory 600m \
  --network ai-price-radar_default \
  --env-file "$ROOT/.env" \
  -e PUBLIC_DATA_DIR=/workspace/apps/web/public/data \
  -e KMDIAN_DETAIL_CACHE_DIR=/data/kmdian-details \
  "${IMPORTER_MOUNTS[@]}" \
  -w /workspace/pipeline \
  ai-price-radar-importer \
  "${PUBLISH_ARGS[@]}"
