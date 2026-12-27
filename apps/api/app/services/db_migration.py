from __future__ import annotations

import logging
from sqlalchemy import text
from sqlalchemy.engine import Engine

logger = logging.getLogger(__name__)


def _ensure_sqlite_offer_click_indexes(conn) -> None:
    statements = [
        "CREATE INDEX IF NOT EXISTS ix_offer_clicks_offer_id ON offer_clicks(offer_id)",
        "CREATE INDEX IF NOT EXISTS ix_offer_clicks_shop_id ON offer_clicks(shop_id)",
        "CREATE INDEX IF NOT EXISTS ix_offer_clicks_user_id ON offer_clicks(user_id)",
        "CREATE INDEX IF NOT EXISTS ix_offer_clicks_product_slug ON offer_clicks(product_slug)",
        "CREATE INDEX IF NOT EXISTS ix_offer_clicks_ip_hash ON offer_clicks(ip_hash)",
        "CREATE INDEX IF NOT EXISTS ix_offer_clicks_created_at ON offer_clicks(created_at)",
        "CREATE INDEX IF NOT EXISTS ix_offer_clicks_shop_created ON offer_clicks(shop_id, created_at)",
        "CREATE INDEX IF NOT EXISTS ix_offer_clicks_offer_created ON offer_clicks(offer_id, created_at)",
        "CREATE INDEX IF NOT EXISTS ix_offer_clicks_ip_dedup ON offer_clicks(offer_id, ip_hash, created_at)",
    ]
    for statement in statements:
        conn.execute(text(statement))


def _rebuild_sqlite_offer_clicks(conn, existing_cols: set[str]) -> None:
    logger.info("Rebuilding offer_clicks to add the user foreign key")
    conn.execute(text("DROP TABLE IF EXISTS offer_clicks_migration"))
    conn.execute(text(
        """
        CREATE TABLE offer_clicks_migration (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            offer_id INTEGER,
            shop_id INTEGER NOT NULL,
            user_id INTEGER,
            product_slug VARCHAR(160),
            ip_hash VARCHAR(64) DEFAULT '',
            user_agent TEXT DEFAULT '',
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY(offer_id) REFERENCES offers(id) ON DELETE CASCADE,
            FOREIGN KEY(shop_id) REFERENCES shops(id) ON DELETE CASCADE,
            FOREIGN KEY(user_id) REFERENCES users(id) ON DELETE SET NULL
        )
        """
    ))
    source_expressions = {
        "id": "id",
        "offer_id": "offer_id" if "offer_id" in existing_cols else "NULL",
        "shop_id": "shop_id",
        "user_id": "user_id" if "user_id" in existing_cols else "NULL",
        "product_slug": "product_slug" if "product_slug" in existing_cols else "NULL",
        "ip_hash": "COALESCE(ip_hash, '')" if "ip_hash" in existing_cols else "''",
        "user_agent": "COALESCE(user_agent, '')" if "user_agent" in existing_cols else "''",
        "created_at": "COALESCE(created_at, CURRENT_TIMESTAMP)" if "created_at" in existing_cols else "CURRENT_TIMESTAMP",
    }
    columns = list(source_expressions)
    conn.execute(text(
        f"INSERT INTO offer_clicks_migration ({', '.join(columns)}) "
        f"SELECT {', '.join(source_expressions[column] for column in columns)} FROM offer_clicks"
    ))
    conn.execute(text("DROP TABLE offer_clicks"))
    conn.execute(text("ALTER TABLE offer_clicks_migration RENAME TO offer_clicks"))
    _ensure_sqlite_offer_click_indexes(conn)


# Standard products retired from the public catalog. Historical rows stay in
# the database for audit, but they must never be listed or classified again.
RETIRED_PRODUCT_SLUGS = ("zhipu-qingyan-vip", "zhipu-api-credit", "zhipu-account")


def _hide_retired_products(conn) -> None:
    from sqlalchemy import inspect

    if "products" not in inspect(conn).get_table_names():
        return
    for slug in RETIRED_PRODUCT_SLUGS:
        conn.execute(
            text("UPDATE products SET is_visible = :hidden WHERE slug = :slug AND is_visible = :visible"),
            {"slug": slug, "hidden": False, "visible": True},
        )


def ensure_db_schema(engine: Engine) -> None:
    """Safely inspects and adds missing columns and tables for SQLite or Postgres."""
    dialect_name = engine.dialect.name
    with engine.begin() as conn:
        if dialect_name == "sqlite":
            _migrate_sqlite(conn)
        elif dialect_name in ("postgresql", "postgres"):
            _migrate_postgres(conn)
        else:
            logger.info("Skipping schema auto-migration for dialect %s", dialect_name)
            return
        ensure_relay_monitoring(conn)
        ensure_relay_probe_metrics(conn)
        ensure_relay_model_catalog(conn)
        ensure_relay_benchmark(conn)
        ensure_qq_group_subscriptions(conn)
        ensure_user_2fa_and_selfservice(conn)
        ensure_search_description(conn)
        ensure_relay_pelican(conn)
        ensure_classification_decisions(conn)
        ensure_offer_probes_and_feedback(conn)
        ensure_coupon_account_rewards(conn)
        ensure_home_banner_columns(conn)
        _hide_retired_products(conn)


def ensure_home_banner_columns(conn) -> None:
    from sqlalchemy import inspect

    inspector = inspect(conn)
    if "ad_slots" not in inspector.get_table_names():
        return
    columns = {column["name"] for column in inspector.get_columns("ad_slots")}
    additions = {
        "content_type": "VARCHAR(24) NOT NULL DEFAULT 'sponsor'",
        "theme": "VARCHAR(24) NOT NULL DEFAULT 'jade'",
        "mobile_image_url": "TEXT NOT NULL DEFAULT ''",
        "logo_url": "TEXT NOT NULL DEFAULT ''",
        "image_alt": "VARCHAR(160) NOT NULL DEFAULT ''",
        "video_url": "TEXT NOT NULL DEFAULT ''",
        "video_autoplay": "BOOLEAN NOT NULL DEFAULT " + ("TRUE" if conn.dialect.name == "postgresql" else "1"),
        "image_only": "BOOLEAN NOT NULL DEFAULT " + ("FALSE" if conn.dialect.name == "postgresql" else "0"),
        "navigation_mode": "VARCHAR(24) NOT NULL DEFAULT 'radial'",
        "content_id": "INTEGER",
        "published_at": "TIMESTAMP WITH TIME ZONE" if conn.dialect.name == "postgresql" else "DATETIME",
    }
    for name, definition in additions.items():
        if name not in columns:
            conn.execute(text(f"ALTER TABLE ad_slots ADD COLUMN {name} {definition}"))


def ensure_coupon_account_rewards(conn) -> None:
    """Widen shop_coupons.code to TEXT and add account-reward columns (v35)."""
    from sqlalchemy import inspect

    inspector = inspect(conn)
    tables = set(inspector.get_table_names())
    is_pg = conn.dialect.name in ("postgresql", "postgres")

    if "shop_coupons" in tables:
        cols = {row["name"]: row for row in inspector.get_columns("shop_coupons")}
        if is_pg:
            code_col = cols.get("code")
            if code_col is not None and getattr(code_col["type"], "length", None) is not None:
                conn.execute(text("ALTER TABLE shop_coupons ALTER COLUMN code TYPE TEXT"))
        if "reward_type" not in cols:
            conn.execute(
                text("ALTER TABLE shop_coupons ADD COLUMN reward_type VARCHAR(20) NOT NULL DEFAULT 'coupon'")
            )
        if "usage_note" not in cols:
            conn.execute(
                text("ALTER TABLE shop_coupons ADD COLUMN usage_note TEXT NOT NULL DEFAULT ''")
            )
        if "allow_lucky_drop" not in cols:
            bool_default = "TRUE" if is_pg else "1"
            conn.execute(
                text(f"ALTER TABLE shop_coupons ADD COLUMN allow_lucky_drop BOOLEAN NOT NULL DEFAULT {bool_default}")
            )
        conn.execute(
            text(
                "CREATE INDEX IF NOT EXISTS ix_shop_coupons_reward_drop "
                "ON shop_coupons (reward_type, allow_lucky_drop, is_assigned, expires_at)"
            )
        )

    if "coupon_campaigns" in tables:
        camp_cols = {row["name"] for row in inspector.get_columns("coupon_campaigns")}
        if "reward_type" not in camp_cols:
            conn.execute(
                text("ALTER TABLE coupon_campaigns ADD COLUMN reward_type VARCHAR(20) NOT NULL DEFAULT 'coupon'")
            )


def ensure_classification_decisions(conn) -> None:
    """Create content-fingerprint cached classification_decisions table if absent."""
    from sqlalchemy import Column, DateTime, Index, Integer, JSON, MetaData, Numeric, String, Table, Text

    metadata = MetaData()
    Table(
        "classification_decisions",
        metadata,
        Column("id", Integer, primary_key=True),
        Column("content_hash", String(64), nullable=False, unique=True, index=True),
        Column("source_kind", String(24), nullable=False, server_default="llm", index=True),
        Column("status", String(24), nullable=False, server_default="pending", index=True),
        Column("product_slug", String(160), nullable=True, index=True),
        Column("delivery_type", String(40), nullable=True),
        Column("confidence", Integer, nullable=False, server_default="0"),
        Column("reason", Text, nullable=False, server_default=""),
        Column("sample_title", Text, nullable=False, server_default=""),
        Column("sample_category", Text, nullable=False, server_default=""),
        Column("sample_description", Text, nullable=False, server_default=""),
        Column("sample_price", Numeric(12, 2), nullable=True),
        Column("source_platform", String(40), nullable=False, server_default=""),
        Column("rule_slug", String(160), nullable=True),
        Column("review_reasons", JSON, nullable=False, server_default="[]"),
        Column("model_version", String(150), nullable=False, server_default=""),
        Column("prompt_version", String(32), nullable=False, server_default=""),
        Column("attempts", Integer, nullable=False, server_default="0"),
        Column("next_attempt_at", DateTime(timezone=True), nullable=True, index=True),
        Column("last_error", Text, nullable=False, server_default=""),
        Column("created_at", DateTime(timezone=True), nullable=False, server_default=text("CURRENT_TIMESTAMP")),
        Column("updated_at", DateTime(timezone=True), nullable=False, server_default=text("CURRENT_TIMESTAMP")),
        Index("ix_classification_decisions_status_next", "status", "next_attempt_at"),
    ).create(conn, checkfirst=True)


def ensure_offer_probes_and_feedback(conn) -> None:
    """Create offer_probe_requests table and reports.reporter_hash column if absent."""
    from sqlalchemy import Column, DateTime, ForeignKey, Index, Integer, MetaData, Numeric, String, Table, Text, inspect

    inspector = inspect(conn)
    tables = set(inspector.get_table_names())
    if "reports" in tables:
        report_cols = {row["name"] for row in inspector.get_columns("reports")}
        if "reporter_hash" not in report_cols:
            conn.execute(text("ALTER TABLE reports ADD COLUMN reporter_hash VARCHAR(64) NOT NULL DEFAULT ''"))

    if "offers" in tables:
        metadata = MetaData()
        Table("offers", metadata, Column("id", Integer, primary_key=True))
        Table(
            "offer_probe_requests",
            metadata,
            Column("id", Integer, primary_key=True),
            Column("offer_id", Integer, ForeignKey("offers.id", ondelete="CASCADE"), nullable=False, index=True),
            Column("platform", String(40), nullable=False, index=True),
            Column("target_key", String(300), nullable=False, server_default=""),
            Column("priority", Integer, nullable=False, server_default="2", index=True),
            Column("status", String(24), nullable=False, server_default="pending", index=True),
            Column("lease_expires_at", DateTime(timezone=True), nullable=True),
            Column("result_stock_status", String(30), nullable=True),
            Column("result_stock_count", Integer, nullable=True),
            Column("result_price", Numeric(12, 2), nullable=True),
            Column("error", Text, nullable=False, server_default=""),
            Column("created_at", DateTime(timezone=True), nullable=False, server_default=text("CURRENT_TIMESTAMP")),
            Column("updated_at", DateTime(timezone=True), nullable=False, server_default=text("CURRENT_TIMESTAMP")),
            Column("finished_at", DateTime(timezone=True), nullable=True),
            Index("ix_offer_probes_claim", "platform", "status", "priority", "created_at"),
            Index("ix_offer_probes_offer_status", "offer_id", "status"),
        ).create(conn, checkfirst=True)


def ensure_qq_group_subscriptions(conn) -> None:
    # Standalone migrations must work without importing app.database/settings.
    from sqlalchemy import Boolean, Column, DateTime, Integer, MetaData, String, Table, UniqueConstraint, false, true

    Table(
        "qq_group_subscriptions", MetaData(),
        Column("id", Integer, primary_key=True),
        Column("app_id", String(40), nullable=False, index=True),
        Column("group_openid", String(128), nullable=False),
        Column("subscribed", Boolean, nullable=False, server_default=false()),
        Column("is_member", Boolean, nullable=False, server_default=true()),
        Column("allow_proactive", Boolean),
        Column("last_event_at", DateTime(timezone=True)),
        Column("last_event_kind", String(32), nullable=False, server_default=""),
        Column("permission_event_at", DateTime(timezone=True)),
        Column("permission_event_kind", String(32), nullable=False, server_default=""),
        Column("permission_version", Integer, nullable=False, server_default="0"),
        Column("state_version", Integer, nullable=False, server_default="0"),
        Column("last_snapshot_id", Integer),
        Column("last_attempt_at", DateTime(timezone=True)),
        Column("last_sent_at", DateTime(timezone=True)),
        Column("last_error_code", Integer),
        Column("created_at", DateTime(timezone=True), nullable=False, server_default=text("CURRENT_TIMESTAMP")),
        Column("updated_at", DateTime(timezone=True), nullable=False, server_default=text("CURRENT_TIMESTAMP")),
        UniqueConstraint("app_id", "group_openid", name="uq_qq_group_bot"),
    ).create(conn, checkfirst=True)


def ensure_user_2fa_and_selfservice(conn) -> None:
    # Standalone migrations must work without importing app.database/settings.
    from sqlalchemy import Column, DateTime, ForeignKey, Integer, MetaData, String, Table, Text, UniqueConstraint, inspect

    inspector = inspect(conn)
    tables = set(inspector.get_table_names())

    if "shops" in tables:
        shop_cols = {row["name"] for row in inspector.get_columns("shops")}
        if "custom_name" not in shop_cols:
            conn.execute(text("ALTER TABLE shops ADD COLUMN custom_name TEXT NOT NULL DEFAULT ''"))
        if "description" not in shop_cols:
            conn.execute(text("ALTER TABLE shops ADD COLUMN description TEXT NOT NULL DEFAULT ''"))

    if "source_intakes" in tables:
        intake_cols = {row["name"] for row in inspector.get_columns("source_intakes")}
        if "shop_description" not in intake_cols:
            conn.execute(text("ALTER TABLE source_intakes ADD COLUMN shop_description TEXT NOT NULL DEFAULT ''"))
        if "submitted_by" not in intake_cols:
            conn.execute(text("ALTER TABLE source_intakes ADD COLUMN submitted_by INTEGER REFERENCES users(id) ON DELETE SET NULL"))
        conn.execute(text("CREATE INDEX IF NOT EXISTS ix_source_intakes_submitted_by ON source_intakes(submitted_by)"))

    if "users" in tables:
        metadata = MetaData()
        Table("users", metadata, Column("id", Integer, primary_key=True))
        Table(
            "user_totp_entries",
            metadata,
            Column("id", Integer, primary_key=True),
            Column("user_id", Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True),
            Column("name", String(120), nullable=False, server_default=""),
            Column("issuer", String(120), nullable=False, server_default=""),
            Column("encrypted_secret", Text, nullable=False),
            Column("secret_fingerprint", String(64), nullable=False, index=True),
            Column("digits", Integer, nullable=False, server_default="6"),
            Column("period", Integer, nullable=False, server_default="30"),
            Column("note", String(240), nullable=False, server_default=""),
            Column("created_at", DateTime(timezone=True), nullable=False, server_default=text("CURRENT_TIMESTAMP")),
            Column("updated_at", DateTime(timezone=True), nullable=False, server_default=text("CURRENT_TIMESTAMP")),
            UniqueConstraint("user_id", "secret_fingerprint", name="uq_user_totp_user_secret"),
        ).create(conn, checkfirst=True)


def ensure_search_description(conn) -> None:
    """Add plain-text description column to raw_products for fast HTML-free search."""
    from sqlalchemy import inspect

    inspector = inspect(conn)
    if "raw_products" not in set(inspector.get_table_names()):
        return
    cols = {row["name"] for row in inspector.get_columns("raw_products")}
    if "description_text" not in cols:
        conn.execute(text("ALTER TABLE raw_products ADD COLUMN description_text TEXT NOT NULL DEFAULT ''"))


def ensure_search_description_indexes(conn) -> bool:
    """Create pg_trgm GIN indexes on PostgreSQL when the extension is available."""
    if conn.dialect.name != "postgresql":
        return False
    from sqlalchemy import inspect

    if "raw_products" not in set(inspect(conn).get_table_names()):
        return False
    try:
        with conn.begin_nested():
            conn.execute(text("CREATE EXTENSION IF NOT EXISTS pg_trgm"))
            conn.execute(text(
                "CREATE INDEX IF NOT EXISTS ix_raw_products_description_trgm "
                "ON raw_products USING gin (description_text gin_trgm_ops)"
            ))
            conn.execute(text(
                "CREATE INDEX IF NOT EXISTS ix_raw_products_original_name_trgm "
                "ON raw_products USING gin (original_name gin_trgm_ops)"
            ))
        return True
    except Exception as exc:
        logger.warning("Skipping pg_trgm GIN indexes on raw_products: %s", exc)
        return False


def ensure_perf_indexes(engine: Engine, *, reindex_offers: bool = False) -> dict[str, bool]:
    """Create covering/composite performance indexes (v32) without blocking writes.

    On PostgreSQL, runs in AUTOCOMMIT mode using ``CREATE INDEX CONCURRENTLY``
    so production reads and writes stay unblocked, automatically cleans up any
    ``indisvalid = false`` remnant from a previously interrupted build, and
    refreshes planner statistics on hot catalog tables.
    """
    from sqlalchemy import inspect

    results = {
        "offer_history_covering": False,
        "offer_clicks_offer_created": False,
        "offers_reindexed": False,
        "analyzed": False,
    }
    dialect = engine.dialect.name
    if dialect == "postgresql":
        with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as conn:
            tables = set(inspect(conn).get_table_names())

            def _drop_if_invalid(index_name: str) -> None:
                invalid = conn.execute(
                    text(
                        "SELECT 1 FROM pg_class c "
                        "JOIN pg_index i ON i.indexrelid = c.oid "
                        "JOIN pg_namespace n ON n.oid = c.relnamespace "
                        "WHERE n.nspname = current_schema() "
                        "  AND c.relname = :name AND i.indisvalid IS FALSE"
                    ),
                    {"name": index_name},
                ).first()
                if invalid is not None:
                    conn.execute(text(f"DROP INDEX CONCURRENTLY IF EXISTS {index_name}"))

            if "offer_history" in tables:
                _drop_if_invalid("ix_offer_history_offer_currency_observed")
                conn.execute(text(
                    "CREATE INDEX CONCURRENTLY IF NOT EXISTS ix_offer_history_offer_currency_observed "
                    "ON offer_history (offer_id, currency, observed_at) INCLUDE (price, stock_status)"
                ))
                results["offer_history_covering"] = True

            if "offer_clicks" in tables:
                _drop_if_invalid("ix_offer_clicks_offer_created")
                conn.execute(text(
                    "CREATE INDEX CONCURRENTLY IF NOT EXISTS ix_offer_clicks_offer_created "
                    "ON offer_clicks (offer_id, created_at)"
                ))
                results["offer_clicks_offer_created"] = True

            if reindex_offers and "offers" in tables:
                conn.execute(text("REINDEX TABLE CONCURRENTLY offers"))
                results["offers_reindexed"] = True

            for tbl in ("offers", "raw_products", "offer_history", "offer_clicks"):
                if tbl in tables:
                    conn.execute(text(f"ANALYZE {tbl}"))
                    results["analyzed"] = True
        return results

    with engine.begin() as conn:
        tables = set(inspect(conn).get_table_names())
        if "offer_history" in tables:
            conn.execute(text(
                "CREATE INDEX IF NOT EXISTS ix_offer_history_offer_currency_observed "
                "ON offer_history (offer_id, currency, observed_at)"
            ))
            results["offer_history_covering"] = True
        if "offer_clicks" in tables:
            conn.execute(text(
                "CREATE INDEX IF NOT EXISTS ix_offer_clicks_offer_created "
                "ON offer_clicks (offer_id, created_at)"
            ))
            results["offer_clicks_offer_created"] = True
    return results


def backfill_search_descriptions(engine: Engine, *, batch_size: int = 1000) -> tuple[int, int]:
    """Backfill raw_products.description_text in bounded id-ordered batches.

    Returns (scanned_rows, updated_rows). Idempotent: rows already carrying
    non-empty description_text are skipped.
    """
    import json
    from sqlalchemy import inspect
    from .offer_text import extract_raw_description

    with engine.connect() as probe_conn:
        if "raw_products" not in set(inspect(probe_conn).get_table_names()):
            return 0, 0
        cols = {row["name"] for row in inspect(probe_conn).get_columns("raw_products")}
        if "description_text" not in cols:
            return 0, 0

    is_pg = engine.dialect.name == "postgresql"
    select_sql = (
        """
        SELECT id, raw_json
        FROM raw_products
        WHERE id > :last_id
          AND (description_text IS NULL OR description_text = '')
          AND (
              COALESCE(raw_json->>'description', '') <> ''
              OR COALESCE(raw_json->>'content', '') <> ''
          )
        ORDER BY id ASC
        LIMIT :batch_size
        FOR UPDATE
        """
        if is_pg
        else """
        SELECT id, raw_json
        FROM raw_products
        WHERE id > :last_id
          AND (description_text IS NULL OR description_text = '')
        ORDER BY id ASC
        LIMIT :batch_size
        """
    )

    last_id = 0
    scanned = 0
    updated = 0
    while True:
        with engine.begin() as conn:
            if is_pg:
                conn.execute(text("SET LOCAL lock_timeout='15s'"))
            rows = conn.execute(
                text(select_sql),
                {"last_id": last_id, "batch_size": batch_size},
            ).fetchall()
            if not rows:
                break
            updates: list[dict[str, object]] = []
            for row_id, raw_val in rows:
                last_id = int(row_id)
                scanned += 1
                parsed = raw_val
                if isinstance(parsed, str):
                    try:
                        parsed = json.loads(parsed)
                    except (TypeError, ValueError):
                        parsed = {}
                plain = extract_raw_description(parsed)
                if plain:
                    updates.append({"row_id": last_id, "description_text": plain})
            if updates:
                result = conn.execute(
                    text(
                        "UPDATE raw_products SET description_text = :description_text "
                        "WHERE id = :row_id AND (description_text IS NULL OR description_text = '')"
                    ),
                    updates,
                )
                updated += result.rowcount if result.rowcount is not None and result.rowcount >= 0 else len(updates)
    return scanned, updated


def ensure_relay_monitoring(conn) -> None:
    from sqlalchemy import Column, DateTime, ForeignKey, Index, Integer, MetaData, String, Table, inspect

    inspector = inspect(conn)
    if "relay_stations" not in inspector.get_table_names():
        return
    columns = {row["name"] for row in inspector.get_columns("relay_stations")}
    additions = {
        "base_url": "TEXT NOT NULL DEFAULT ''",
        "encrypted_api_key": "TEXT NOT NULL DEFAULT ''",
        "probe_protocol": "VARCHAR(20) NOT NULL DEFAULT 'openai'",
        "probe_model": "VARCHAR(120) NOT NULL DEFAULT ''",
        "monitor_enabled": "BOOLEAN NOT NULL DEFAULT FALSE",
        "monitor_revision": "INTEGER NOT NULL DEFAULT 1",
        "next_probe_at": "TIMESTAMP",
        "review_status": "VARCHAR(20) NOT NULL DEFAULT 'approved'",
        "submitted_by": "INTEGER REFERENCES users(id) ON DELETE SET NULL",
        "contact_email": "VARCHAR(200) NOT NULL DEFAULT ''",
        "submission_note": "TEXT NOT NULL DEFAULT ''",
        "submission_key": "VARCHAR(1000)",
    }
    for name, sql_type in additions.items():
        if name not in columns:
            conn.execute(text(f"ALTER TABLE relay_stations ADD COLUMN {name} {sql_type}"))
    conn.execute(text("CREATE UNIQUE INDEX IF NOT EXISTS ix_relay_submission_key ON relay_stations(submission_key)"))
    # Release migrations must not initialize app.database or load a mounted
    # .env. The deployment image runs unprivileged and gets its configuration
    # through --env-file; the host's .env intentionally remains root-only.
    metadata = MetaData()
    Table("relay_stations", metadata, Column("id", Integer, primary_key=True))
    Table(
        "relay_probe_results", metadata,
        Column("id", Integer, primary_key=True),
        Column("station_id", Integer, ForeignKey("relay_stations.id", ondelete="CASCADE"), nullable=False, index=True),
        Column("revision", Integer, nullable=False),
        Column("checked_at", DateTime(timezone=True), nullable=False),
        Column("status", String(30), nullable=False),
        Column("latency_ms", Integer, nullable=False),
        Column("http_status", Integer),
        Index("ix_relay_probe_station_time", "station_id", "checked_at"),
    ).create(conn, checkfirst=True)


def ensure_relay_probe_metrics(conn) -> None:
    from sqlalchemy import inspect

    if "relay_probe_results" not in inspect(conn).get_table_names():
        return
    columns = {row["name"] for row in inspect(conn).get_columns("relay_probe_results")}
    for name in ("connect_latency_ms", "first_token_ms", "input_tokens", "cached_input_tokens"):
        if name not in columns:
            # No defaults: historical samples did not measure these values.
            conn.execute(text(f"ALTER TABLE relay_probe_results ADD COLUMN {name} INTEGER"))


def ensure_relay_benchmark(conn) -> None:
    from sqlalchemy import inspect

    if "relay_probe_results" not in inspect(conn).get_table_names():
        return
    columns = {row["name"] for row in inspect(conn).get_columns("relay_probe_results")}
    for name, sql_type in {"benchmark_version": "VARCHAR(30)", "candy_verdict": "VARCHAR(20)", "candy_answer": "VARCHAR(6)", "cache_probe_status": "VARCHAR(30)"}.items():
        if name not in columns:
            conn.execute(text(f"ALTER TABLE relay_probe_results ADD COLUMN {name} {sql_type}"))


def ensure_relay_pelican(conn) -> None:
    from sqlalchemy import Column, DateTime, ForeignKey, Index, Integer, MetaData, String, Table, Text, inspect

    inspector = inspect(conn)
    if "relay_stations" not in inspector.get_table_names():
        return
    station_columns = {row["name"] for row in inspector.get_columns("relay_stations")}
    if "next_pelican_at" not in station_columns:
        ts_type = "TIMESTAMPTZ" if conn.dialect.name in ("postgresql", "postgres") else "TIMESTAMP"
        conn.execute(text(f"ALTER TABLE relay_stations ADD COLUMN next_pelican_at {ts_type}"))
    metadata = MetaData()
    Table("relay_stations", metadata, Column("id", Integer, primary_key=True))
    Table(
        "relay_pelican_results", metadata,
        Column("id", Integer, primary_key=True),
        Column("station_id", Integer, ForeignKey("relay_stations.id", ondelete="CASCADE"), nullable=False, index=True),
        Column("revision", Integer, nullable=False),
        Column("checked_at", DateTime(timezone=True), nullable=False),
        Column("status", String(30), nullable=False),
        Column("http_status", Integer),
        Column("latency_ms", Integer, nullable=False),
        Column("first_token_ms", Integer),
        Column("probe_model", String(120), nullable=False, server_default=""),
        Column("prompt", Text, nullable=False, server_default=""),
        Column("response_html", Text, nullable=False, server_default=""),
        Column("error_code", String(40)),
        Index("ix_relay_pelican_station_time", "station_id", "checked_at"),
    ).create(conn, checkfirst=True)


def ensure_relay_model_catalog(conn) -> None:
    from sqlalchemy import inspect

    if "relay_stations" not in inspect(conn).get_table_names():
        return
    columns = {row["name"] for row in inspect(conn).get_columns("relay_stations")}
    if "model_catalog" not in columns:
        conn.execute(text("ALTER TABLE relay_stations ADD COLUMN model_catalog JSON NOT NULL DEFAULT '{}'"))
    if "groups" not in columns:
        conn.execute(text("ALTER TABLE relay_stations ADD COLUMN groups JSON NOT NULL DEFAULT '[]'"))
    if "icon_cache" not in columns:
        conn.execute(text("ALTER TABLE relay_stations ADD COLUMN icon_cache JSON NOT NULL DEFAULT '{}'"))


def _migrate_sqlite(conn) -> None:
    # 1. users table columns
    tables = [r[0] for r in conn.execute(text("SELECT name FROM sqlite_master WHERE type='table'")).fetchall()]
    if "users" in tables:
        existing_cols = {r[1] for r in conn.execute(text("PRAGMA table_info(users)")).fetchall()}
        user_cols_to_add = [
            ("last_login_at", "TIMESTAMP"),
            ("last_login_ip", "VARCHAR(64) DEFAULT ''"),
            ("last_active_at", "TIMESTAMP"),
            ("total_duration_seconds", "INTEGER DEFAULT 0"),
            ("button_click_count", "INTEGER DEFAULT 0"),
            ("password_hash", "TEXT DEFAULT ''"),
        ]
        for col_name, col_type in user_cols_to_add:
            if col_name not in existing_cols:
                logger.info("Adding column %s to users table", col_name)
                conn.execute(text(f"ALTER TABLE users ADD COLUMN {col_name} {col_type}"))

    # 2. user_sessions table columns
    if "user_sessions" in tables:
        existing_cols = {r[1] for r in conn.execute(text("PRAGMA table_info(user_sessions)")).fetchall()}
        session_cols_to_add = [
            ("ip_address", "VARCHAR(64) DEFAULT ''"),
            ("user_agent", "TEXT DEFAULT ''"),
            ("last_active_at", "TIMESTAMP"),
        ]
        for col_name, col_type in session_cols_to_add:
            if col_name not in existing_cols:
                logger.info("Adding column %s to user_sessions table", col_name)
                conn.execute(text(f"ALTER TABLE user_sessions ADD COLUMN {col_name} {col_type}"))

    # 3. offer_clicks table columns
    if "offer_clicks" in tables:
        existing_cols = {r[1] for r in conn.execute(text("PRAGMA table_info(offer_clicks)")).fetchall()}
        foreign_keys = conn.execute(text("PRAGMA foreign_key_list(offer_clicks)")).fetchall()
        has_user_foreign_key = any(
            row[2] == "users" and row[3] == "user_id" and str(row[6]).upper() == "SET NULL"
            for row in foreign_keys
        )
        if "user_id" not in existing_cols or not has_user_foreign_key:
            _rebuild_sqlite_offer_clicks(conn, existing_cols)
        else:
            _ensure_sqlite_offer_click_indexes(conn)

    # 3b. offers table columns (click tracking added in v17)
    if "offers" in tables:
        existing_cols = {r[1] for r in conn.execute(text("PRAGMA table_info(offers)")).fetchall()}
        if "click_count" not in existing_cols:
            logger.info("Adding column click_count to offers table")
            conn.execute(text("ALTER TABLE offers ADD COLUMN click_count INTEGER DEFAULT 0 NOT NULL"))

    # 3c. auth_codes table columns (verify attempt counting)
    if "auth_codes" in tables:
        existing_cols = {r[1] for r in conn.execute(text("PRAGMA table_info(auth_codes)")).fetchall()}
        if "attempts" not in existing_cols:
            logger.info("Adding column attempts to auth_codes table")
            conn.execute(text("ALTER TABLE auth_codes ADD COLUMN attempts INTEGER DEFAULT 0 NOT NULL"))

    # 3d. reports table columns (verified product context)
    if "reports" in tables:
        existing_cols = {r[1] for r in conn.execute(text("PRAGMA table_info(reports)")).fetchall()}
        if "product_slug" not in existing_cols:
            logger.info("Adding column product_slug to reports table")
            conn.execute(text("ALTER TABLE reports ADD COLUMN product_slug VARCHAR(160)"))
        conn.execute(text("CREATE INDEX IF NOT EXISTS ix_reports_product_slug ON reports(product_slug)"))

    # 4. admin_broadcasts table
    if "admin_broadcasts" not in tables:
        logger.info("Creating table admin_broadcasts")
        conn.execute(text(
            """
            CREATE TABLE admin_broadcasts (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                operation_key VARCHAR(64) NOT NULL,
                title VARCHAR(200) NOT NULL,
                content TEXT NOT NULL,
                channels JSON DEFAULT '[]',
                target_user_count INTEGER DEFAULT 0,
                email_sent_count INTEGER DEFAULT 0,
                bot_sent_count INTEGER DEFAULT 0,
                status VARCHAR(30) DEFAULT 'sent',
                created_by VARCHAR(100) DEFAULT 'admin',
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
            """
        ))
        conn.execute(text(
            "CREATE INDEX IF NOT EXISTS ix_admin_broadcasts_created_at "
            "ON admin_broadcasts(created_at)"
        ))

    broadcast_cols = {r[1] for r in conn.execute(text("PRAGMA table_info(admin_broadcasts)")).fetchall()}
    if "operation_key" not in broadcast_cols:
        conn.execute(text("ALTER TABLE admin_broadcasts ADD COLUMN operation_key VARCHAR(64)"))
    conn.execute(text(
        "UPDATE admin_broadcasts SET operation_key = 'legacy-' || id "
        "WHERE operation_key IS NULL OR operation_key = ''"
    ))
    conn.execute(text(
        "CREATE UNIQUE INDEX IF NOT EXISTS uq_admin_broadcasts_operation_key "
        "ON admin_broadcasts(operation_key)"
    ))

    if "user_bot_bindings" in tables:
        duplicates = conn.execute(text(
            "SELECT channel, target_id, MAX(id) AS keep_id "
            "FROM user_bot_bindings "
            "WHERE target_id IS NOT NULL "
            "GROUP BY channel, target_id HAVING COUNT(*) > 1"
        )).fetchall()
        for channel, target_id, keep_id in duplicates:
            conn.execute(text(
                "DELETE FROM user_bot_bindings "
                "WHERE channel = :channel AND target_id = :target_id AND id <> :keep_id"
            ), {"channel": channel, "target_id": target_id, "keep_id": keep_id})
        conn.execute(text(
            "CREATE UNIQUE INDEX IF NOT EXISTS uq_user_bot_binding_target "
            "ON user_bot_bindings(channel, target_id)"
        ))


def _migrate_postgres(conn) -> None:
    statements = [
        "ALTER TABLE users ADD COLUMN IF NOT EXISTS last_login_at TIMESTAMPTZ;",
        "ALTER TABLE users ADD COLUMN IF NOT EXISTS last_login_ip VARCHAR(64) DEFAULT '';",
        "ALTER TABLE users ADD COLUMN IF NOT EXISTS last_active_at TIMESTAMPTZ;",
        "ALTER TABLE users ADD COLUMN IF NOT EXISTS total_duration_seconds INTEGER DEFAULT 0;",
        "ALTER TABLE users ADD COLUMN IF NOT EXISTS button_click_count INTEGER DEFAULT 0;",
        "ALTER TABLE users ADD COLUMN IF NOT EXISTS password_hash TEXT DEFAULT '';",
        "ALTER TABLE user_sessions ADD COLUMN IF NOT EXISTS ip_address VARCHAR(64) DEFAULT '';",
        "ALTER TABLE user_sessions ADD COLUMN IF NOT EXISTS user_agent TEXT DEFAULT '';",
        "ALTER TABLE user_sessions ADD COLUMN IF NOT EXISTS last_active_at TIMESTAMPTZ;",
        "ALTER TABLE offer_clicks ADD COLUMN IF NOT EXISTS user_id BIGINT REFERENCES users(id) ON DELETE SET NULL;",
        "ALTER TABLE offers ADD COLUMN IF NOT EXISTS click_count INTEGER DEFAULT 0 NOT NULL;",
        "ALTER TABLE auth_codes ADD COLUMN IF NOT EXISTS attempts INTEGER DEFAULT 0 NOT NULL;",
        "ALTER TABLE reports ADD COLUMN IF NOT EXISTS product_slug VARCHAR(160);",
        "CREATE INDEX IF NOT EXISTS ix_reports_product_slug ON reports(product_slug);",
        """
        DELETE FROM user_bot_bindings duplicate
        USING user_bot_bindings keeper
        WHERE duplicate.channel = keeper.channel
          AND duplicate.target_id = keeper.target_id
          AND duplicate.id < keeper.id;
        """,
        "CREATE UNIQUE INDEX IF NOT EXISTS uq_user_bot_binding_target ON user_bot_bindings(channel, target_id);",
        """
        CREATE TABLE IF NOT EXISTS admin_broadcasts (
            id SERIAL PRIMARY KEY,
            operation_key VARCHAR(64),
            title VARCHAR(200) NOT NULL,
            content TEXT NOT NULL,
            channels JSONB DEFAULT '[]'::jsonb,
            target_user_count INTEGER DEFAULT 0,
            email_sent_count INTEGER DEFAULT 0,
            bot_sent_count INTEGER DEFAULT 0,
            status VARCHAR(30) DEFAULT 'sent',
            created_by VARCHAR(100) DEFAULT 'admin',
            created_at TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP
        );
        """,
        "CREATE INDEX IF NOT EXISTS ix_admin_broadcasts_created_at ON admin_broadcasts(created_at);",
        "ALTER TABLE admin_broadcasts ADD COLUMN IF NOT EXISTS operation_key VARCHAR(64);",
        "UPDATE admin_broadcasts SET operation_key = 'legacy-' || id WHERE operation_key IS NULL OR operation_key = '';",
        "CREATE UNIQUE INDEX IF NOT EXISTS uq_admin_broadcasts_operation_key ON admin_broadcasts(operation_key);",
        "ALTER TABLE admin_broadcasts ALTER COLUMN operation_key SET NOT NULL;",
        """
        DO $$
        BEGIN
            IF EXISTS (SELECT 1 FROM information_schema.tables WHERE table_name = 'source_intakes') THEN
                ALTER TABLE source_intakes DROP CONSTRAINT IF EXISTS ck_source_intakes_type;
                ALTER TABLE source_intakes ADD CONSTRAINT ck_source_intakes_type
                    CHECK (source_type::text = ANY (ARRAY['unknown', 'ldxp', 'merchant_json', 'dujiao_next', 'woocommerce', '16688', 'kmdian', 'schema_org', 'acg_faka', 'other']));
            END IF;
            IF EXISTS (SELECT 1 FROM information_schema.tables WHERE table_name = 'source_candidates') THEN
                ALTER TABLE source_candidates DROP CONSTRAINT IF EXISTS ck_source_candidates_platform;
                ALTER TABLE source_candidates ADD CONSTRAINT ck_source_candidates_platform
                    CHECK (detected_platform::text = ANY (ARRAY['unknown', 'ldxp', 'dujiao_next', 'merchant_json', 'woocommerce', '16688', 'schema_org', 'acg_faka', 'other']));
            END IF;
        END $$;
        """,
    ]
    for stmt in statements:
        conn.execute(text(stmt))
