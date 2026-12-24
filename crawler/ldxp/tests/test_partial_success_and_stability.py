from __future__ import annotations

import logging
import os
from datetime import datetime, timedelta, timezone

from ldxp_crawler.browser_scanner import BrowserShopScanner
from ldxp_crawler.browser_worker import BrowserScanSupervisor
from ldxp_crawler.db import StateDB
from ldxp_crawler.models import ProductMatch, ShopScanResult


def _make_match(key: str, name: str, price: float = 11.2, stock: int = 10) -> ProductMatch:
    return ProductMatch(
        product_key=key,
        product_name=name,
        matched_keywords=["muse"],
        listed_price=price,
        real_price=price,
        stock_count=stock,
        product_status="有货",
        category_name="Muse",
        product_url=f"https://wzyp.cn/item/{key}",
        auto_delivery="是",
        goods_type="card",
        raw={"goods_key": key, "name": name, "price": price},
    )


def test_partial_success_preserves_existing_matches_and_schedules_retry(tmp_path):
    db = StateDB(tmp_path / "crawler.db")
    try:
        db.upsert_candidate(
            token="EOD0C39V",
            url="https://wzyp.cn/shop/EOD0C39V",
            source="seed",
            source_score=100,
        )
        run_id = db.start_run("scan", ["gpt", "muse"], "browser", {})

        full_result = ShopScanResult(
            token="EOD0C39V",
            status="success",
            shop_name="奶娃超绝源头低价AI",
            shop_url="https://wzyp.cn/shop/EOD0C39V",
            api_host="wzyp.cn",
            scanned_item_count=3,
            matches=[
                _make_match("m1", "Muse AI 绝版310亿成品号", 11.20, 94),
                _make_match("m2", "MUSE 10亿 成品号", 0.24, 298),
                _make_match("p1", "ChatGPT Plus 成品号", 25.0, 5),
            ],
        )
        assert full_result.is_successful_scan is True
        db.save_scan_result(full_result, run_id)

        partial_result = ShopScanResult(
            token="EOD0C39V",
            status="partial_success",
            shop_name="奶娃超绝源头低价AI",
            shop_url="https://wzyp.cn/shop/EOD0C39V",
            api_host="wzyp.cn",
            scanned_item_count=1,
            matches=[_make_match("p1", "ChatGPT Plus 成品号", 25.0, 0)],
            error="/shopApi/Shop/goodsList HTTP network error TypeError: Failed to fetch",
        )
        assert partial_result.is_successful_scan is False
        db.save_scan_result(partial_result, run_id)

        # Existing matches from the last complete scan must remain intact.
        rows = db.conn.execute(
            "SELECT product_key FROM matches WHERE token=? ORDER BY product_key",
            ("EOD0C39V",),
        ).fetchall()
        assert [r["product_key"] for r in rows] == ["m1", "m2", "p1"]

        cand = db.conn.execute("SELECT * FROM candidates WHERE token=?", ("EOD0C39V",)).fetchone()
        assert cand["status"] == "partial_success"
        assert cand["consecutive_failures"] == 1
        assert "Failed to fetch" in (cand["last_error"] or "")
        assert cand["next_retry_at"] is not None

        # Once retry backoff elapses, partial_success must be picked up by retry_failed.
        past = (datetime.now(timezone.utc) - timedelta(minutes=1)).replace(microsecond=0).isoformat()
        db.conn.execute("UPDATE candidates SET next_retry_at=? WHERE token=?", (past, "EOD0C39V"))
        due = db.list_candidates(rescan=False, retry_failed=True)
        assert [c["token"] for c in due] == ["EOD0C39V"]
    finally:
        db.close()


def test_gro_shorthand_captured_with_gro_category_and_rejected_without():
    scanner = object.__new__(BrowserShopScanner)
    matched = scanner._build_matches(
        [
            {
                "goods_key": "2cye09",
                "name": "【自营】gro Premium 4x 30刀正价年卡",
                "category": {"name": "🕳️Gro Plus/Premium 充值"},
                "price": 2532.32,
                "extend": {"stock_count": 5},
            },
            {
                "goods_key": "jk97fo",
                "name": "【自营】gro Premium 4x 30刀正价月卡",
                "category": {"name": "🕳️Gro Plus/Premium 充值"},
                "price": 268.80,
                "extend": {"stock_count": 3},
            },
            {
                "goods_key": "gro_cat_1",
                "name": "gro Premium 4x 月卡",
                "category": {"name": "Gro"},
                "price": 260.00,
                "extend": {"stock_count": 2},
            },
            {
                "goods_key": "gro_cat_2",
                "name": "gro Plus 充值月卡",
                "category": {"name": "Gro 充值"},
                "price": 99.00,
                "extend": {"stock_count": 2},
            },
            {
                "goods_key": "bad1",
                "name": "gro Premium 套餐",
                "category": {"name": "游戏点卡"},
                "price": 20.0,
                "extend": {"stock_count": 1},
            },
        ],
        ["gpt", "claude", "grok"],
        "https://wzyp.cn/shop/EOD0C39V",
        False,
    )
    assert [m.product_key for m in matched] == ["2cye09", "jk97fo", "gro_cat_1", "gro_cat_2"]
    assert all(m.matched_keywords == ["Grok"] for m in matched)


def test_browser_request_blocking_and_profile_cleanup(tmp_path):
    # Decorative shop scripts and heavy images/media/fonts are aborted.
    assert BrowserShopScanner._should_abort_request("script", "https://wzyp.cn/plugin/LdShopFx/snow.js") is True
    assert BrowserShopScanner._should_abort_request("script", "https://wzyp.cn/plugin/LdMusicPlayer/index.js") is True
    assert BrowserShopScanner._should_abort_request("image", "https://qn.ldxp.cn/28/big.gif") is True
    assert BrowserShopScanner._should_abort_request("font", "https://wzyp.cn/static/font.woff2") is True

    # API requests, HTML/JS, and challenge assets must remain allowed.
    assert BrowserShopScanner._should_abort_request("xhr", "https://wzyp.cn/shopApi/Shop/goodsList") is False
    assert BrowserShopScanner._should_abort_request("fetch", "https://wzyp.cn/shopApi/Shop/info") is False
    assert BrowserShopScanner._should_abort_request("script", "https://wzyp.cn/assets/app.js") is False
    assert BrowserShopScanner._should_abort_request("image", "https://turing.captcha.qcloud.com/cap.png") is False
    assert BrowserShopScanner._should_abort_request("image", "https://challenges.cloudflare.com/turnstile/img.png") is False

    # Profile cleanup removes Crashpad and caches while preserving cookies.
    profile = tmp_path / "profile"
    (profile / "Crashpad" / "pending").mkdir(parents=True)
    (profile / "Crashpad" / "pending" / "dump.dmp").write_bytes(b"dump")
    (profile / "Default" / "Cache").mkdir(parents=True)
    (profile / "Default" / "Cache" / "entry").write_bytes(b"cache")
    (profile / "Default" / "Cookies").write_bytes(b"cookie-db")

    BrowserShopScanner._cleanup_volatile_profile_dirs(profile)
    assert not (profile / "Crashpad").exists()
    assert not (profile / "Default" / "Cache").exists()
    assert (profile / "Default" / "Cookies").read_bytes() == b"cookie-db"


def _pid_reporting_worker(_config, connection, _verbose):
    pid = str(os.getpid())
    connection.send(("ready", 0, ""))
    while True:
        message = connection.recv()
        if not message or message[0] == "stop":
            return
        _, job_id, candidate, _keywords = message
        token = candidate["token"]
        if token == "CRASH":
            connection.send((
                "result",
                job_id,
                ShopScanResult(
                    token=token,
                    status="partial_success",
                    shop_name=pid,
                    error="/shopApi/Shop/goodsList HTTP network error TypeError: Failed to fetch",
                ),
            ))
        else:
            connection.send((
                "result",
                job_id,
                ShopScanResult(token=token, status="success", shop_name=pid),
            ))


def test_supervisor_recycles_worker_on_crash_and_periodic_limit(tmp_path):
    supervisor = BrowserScanSupervisor(
        profile_dir=tmp_path / "profile",
        storage_state_path=tmp_path / "state.json",
        executable_path=None,
        headless=True,
        timeout=5,
        page_wait=0,
        manual_challenge_seconds=0,
        max_pages=1,
        page_size=10,
        fetch_mode="all",
        request_interval=0,
        shop_timeout=5.0,
        startup_timeout=5.0,
        shutdown_timeout=1.0,
        max_shops_per_worker=2,
        logger=logging.getLogger("recycle-test"),
        _worker_target=_pid_reporting_worker,
    )

    with supervisor:
        r1 = supervisor.scan_shop({"token": "S1", "url": "https://wzyp.cn/shop/S1"}, ["gpt"])
        r2 = supervisor.scan_shop({"token": "S2", "url": "https://wzyp.cn/shop/S2"}, ["gpt"])
        # Third scan exceeds max_shops_per_worker=2 -> fresh worker PID.
        r3 = supervisor.scan_shop({"token": "S3", "url": "https://wzyp.cn/shop/S3"}, ["gpt"])
        # Crash signature on partial_success -> immediate recycle for next shop.
        r4 = supervisor.scan_shop({"token": "CRASH", "url": "https://wzyp.cn/shop/CRASH"}, ["gpt"])
        r5 = supervisor.scan_shop({"token": "S5", "url": "https://wzyp.cn/shop/S5"}, ["gpt"])

    assert r1.shop_name == r2.shop_name
    assert r3.shop_name != r2.shop_name
    assert r4.shop_name == r3.shop_name
    assert r4.status == "partial_success"
    assert r5.shop_name != r4.shop_name
