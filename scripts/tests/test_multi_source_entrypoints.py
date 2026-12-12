from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]


def test_refresh_entrypoints_use_atomic_multi_source_publisher():
    for relative_path in ("scripts/crawl_and_publish.sh", "scripts/refresh_remote.sh"):
        script = (ROOT / relative_path).read_text(encoding="utf-8")
        assert "publish_catalog.py" in script
        assert "--ldxp-db" in script
        assert "--dujiao-db" in script
        assert "sync_ldxp.py" not in script


def test_remote_refresh_uses_dedicated_importer_image():
    refresh = (ROOT / "scripts" / "refresh_remote.sh").read_text(encoding="utf-8")
    publish_block = refresh.split("PUBLISH_ARGS=(", 1)[1]
    assert "ai-price-radar-importer" in publish_block
    assert "ai-price-radar-api" not in publish_block
    # 只挂载 importer 需要的路径（pipeline 代码只读 + 发布库只读 + 可写快照目录），
    # 整个仓库（含 .env）不得进入容器；importer 以非 root uid 10001 运行。
    assert '-v "$ROOT/pipeline:/workspace/pipeline:ro"' in publish_block
    assert '-v "$ROOT:/workspace' not in publish_block
    assert "--user 10001:10001" in publish_block
    assert "build_crawler_publish_db.py" in refresh
    assert "PRAGMA quick_check" not in refresh
    assert 'sqlite3 "$CRAWLER_DB" ".backup' not in refresh
    assert '-v "$PUBLISH_DB:/tmp/ldxp_publish.db:ro"' in publish_block
    assert "-w /workspace/pipeline" in publish_block

    compose = (ROOT / "docker-compose.yml").read_text(encoding="utf-8")
    importer = compose.split("  importer:\n", 1)[1].split("\nvolumes:\n", 1)[0]
    assert "image: ai-price-radar-importer" in importer

    quick_deploy = (ROOT / "docs" / "QUICK_DEPLOY.md").read_text(encoding="utf-8")
    assert "$COMPOSE build importer" in quick_deploy


def test_inventory_refresh_carries_other_sources_forward():
    refresh = (ROOT / "scripts" / "refresh_remote.sh").read_text(encoding="utf-8")
    inventory_publish = refresh.split('if [[ "$MODE" == "inventory" || "$MODE" == "ldxp-only" ]]', 1)[1]
    inventory_publish = inventory_publish.split("else", 1)[0]
    assert "python sync_source.py" in inventory_publish
    assert "--connector ldxp" in inventory_publish
    assert "--source /tmp/ldxp_publish.db" in inventory_publish


def test_inventory_batch_and_systemd_schedule_avoid_lock_starvation():
    refresh = (ROOT / "scripts" / "refresh_remote.sh").read_text(encoding="utf-8")
    inventory_block = refresh.split("  inventory)", 1)[1].split("  scan|ldxp-only)", 1)[0]
    assert '--limit "${INVENTORY_SCAN_LIMIT:-150}"' in inventory_block
    assert "--limit 25" not in inventory_block

    inv_service = (ROOT / "deploy" / "systemd" / "ai-price-radar-inventory.service").read_text(encoding="utf-8")
    assert "EnvironmentFile=-/opt/ai-price-radar-v3/.env" in inv_service
    assert "TimeoutStartSec=90m" in inv_service

    inv_timer = (ROOT / "deploy" / "systemd" / "ai-price-radar-inventory.timer").read_text(encoding="utf-8")
    assert "OnUnitInactiveSec=2m" in inv_timer

    refresh_timer = (ROOT / "deploy" / "systemd" / "ai-price-radar-refresh.timer").read_text(encoding="utf-8")
    assert "OnCalendar=*-*-* 00/6:15:00" in refresh_timer


def test_remote_browser_scans_have_a_per_shop_hard_timeout():
    refresh = (ROOT / "scripts" / "refresh_remote.sh").read_text(encoding="utf-8")
    assert refresh.count("--shop-timeout 120") == 3


def test_remote_crawler_mounts_and_runs_dujiao_discovery_seeds():
    compose = (ROOT / "docker-compose.pricememo.yml").read_text(encoding="utf-8")
    refresh = (ROOT / "scripts/refresh_remote.sh").read_text(encoding="utf-8")
    assert "dujiao_seeds.txt:/config/dujiao_seeds.txt:ro" in compose
    assert "discover-dujiao" in refresh
    assert "--max-new-candidates" in refresh
    assert "--max-processed-candidates" in refresh


def test_remote_discovery_prioritizes_unified_16688_source_discovery():
    refresh = (ROOT / "scripts/refresh_remote.sh").read_text(encoding="utf-8")
    discover_block = refresh.split("  discover|ldxp-discover)", 1)[1].split("  full)", 1)[0]
    assert discover_block.index("run_source_discovery") < discover_block.index("run_dujiao_discovery")
    assert "--16688-source-pages" in refresh


def test_full_refresh_keeps_dujiao_discovery_disabled_by_default():
    refresh = (ROOT / "scripts/refresh_remote.sh").read_text(encoding="utf-8")
    full_block = refresh.split("  full)", 1)[1].split("  inventory)", 1)[0]
    assert 'if [[ "${ENABLE_DUJIAO_DISCOVERY:-false}" == "true" ]]' in full_block
    assert "dujiao_next discovery is currently disabled" in full_block


def test_source_detector_has_no_database_network_or_credentials():
    compose = (ROOT / "docker-compose.yml").read_text(encoding="utf-8")
    detector = compose.split("  source-detector:\n", 1)[1].split("\n  web:\n", 1)[0]
    assert "DATABASE_URL" not in detector
    assert "detector_control:" in detector
    assert "detector_egress:" in detector
    assert "default:" not in detector
    assert 'cap_drop: ["ALL"]' in detector
    assert 'security_opt: ["no-new-privileges:true"]' in detector
    assert "docker.sock" not in detector
    assert "detector_control:\n    internal: true" in compose

    dockerfile = (ROOT / "detector" / "Dockerfile").read_text(encoding="utf-8")
    assert "USER detector" in dockerfile


def test_local_http_collector_overlay_preserves_isolation_and_shared_pacing():
    overlay = (ROOT / "docker-compose.collector-local.yml").read_text(encoding="utf-8")
    detector_block = overlay.split("  source-detector:\n", 1)[1].split("\n  collector-http:\n", 1)[0]
    assert "COLLECTOR_RATE_DIR: /rates" in detector_block
    assert "./data/collector-rates:/rates" in detector_block

    collector_block = overlay.split("  collector-http:\n", 1)[1]
    assert "DATABASE_URL" not in collector_block
    assert "ADMIN_API_KEY" not in collector_block
    assert "KMDIAN_API_KEY" not in collector_block
    assert "docker.sock" not in collector_block
    assert "default:" not in collector_block
    assert "detector_control:" in collector_block
    assert "detector_egress:" in collector_block
    assert 'user: "10002:10002"' in collector_block
    assert "read_only: true" in collector_block
    assert 'cap_drop: ["ALL"]' in collector_block
    assert 'security_opt: ["no-new-privileges:true"]' in collector_block
    assert 'COLLECTOR_LDXP_ENABLED: "false"' in collector_block
    assert "COLLECTOR_RATE_DIR: /rates" in collector_block

    http_dockerfile = (ROOT / "collector" / "Dockerfile.http").read_text(encoding="utf-8")
    assert "USER collector" in http_dockerfile
    assert "playwright" not in http_dockerfile.lower()
    assert "COPY VERSION ./VERSION" in http_dockerfile
