from __future__ import annotations

from functools import lru_cache

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from .email import normalize_email


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    app_name: str = "AI Price Memory API"
    app_env: str = "development"
    database_url: str = "sqlite:///./price_radar.db"
    admin_api_key: str = ""
    llmp_jev_api_key: SecretStr = SecretStr("")
    web_origin: str = "http://localhost:3000"
    public_site_url: str = "http://localhost:3000"
    indexnow_key: SecretStr = SecretStr("")
    content_web_url: str = "http://web:3000"
    content_revalidate_key: str = ""
    relay_snapshot_dir: str = ""
    catalog_snapshot_dir: str = ""

    @field_validator("content_revalidate_key")
    @classmethod
    def validate_content_key(cls, value: str) -> str:
        if value and (len(value) < 32 or any(ord(char) < 33 or ord(char) > 126 for char in value)):
            raise ValueError("CONTENT_REVALIDATE_KEY must be empty or at least 32 printable non-whitespace ASCII characters")
        return value
    seed_demo_data: bool = False
    stale_offer_hours: int = Field(default=72, ge=1, le=24 * 30)
    # An in_stock observation older than this is shown as 库存待确认 and no
    # longer counts as available stock (counts, lowest prices, in_stock filter).
    # The publisher pipeline reads the same STOCK_CONFIRM_HOURS variable.
    stock_confirm_hours: float = Field(default=3.0, gt=0, le=24 * 30)
    # Per-product price trend cache TTL. Trend buckets only change when a new
    # snapshot publishes (cache keys include the current snapshot id), so the
    # TTL is a staleness backstop. 0 disables the cache entirely.
    price_trend_cache_ttl_seconds: int = Field(default=3600, ge=0, le=24 * 60 * 60)
    # Current-snapshot lookup cache TTL. Every public request resolves the
    # current snapshot, so the row is cached by id and invalidated whenever the
    # publisher advances the pointer. 0 disables the cache entirely.
    current_snapshot_cache_ttl_seconds: int = Field(default=30, ge=0, le=600)
    # Bounded snapshot-keyed public read cache TTL (/meta, /catalog/groups, /products/{slug}).
    public_read_cache_ttl_seconds: int = Field(default=30, ge=0, le=300)
    # Connection pool & concurrency limits. Keeping api_max_concurrent_requests
    # strictly below both (db_pool_size + db_pool_max_overflow) and
    # api_worker_threads prevents AnyIO/QueuePool priority-inversion livelocks
    # where db.close() cannot obtain a worker thread behind queued requests.
    db_pool_size: int = Field(default=15, ge=1, le=100)
    db_pool_max_overflow: int = Field(default=15, ge=0, le=100)
    db_pool_timeout_seconds: float = Field(default=5.0, gt=0, le=60)
    db_pool_recycle_seconds: int = Field(default=1800, ge=60, le=86400)
    db_statement_timeout_ms: int = Field(default=15000, ge=0, le=120000)
    db_idle_in_transaction_timeout_ms: int = Field(default=15000, ge=0, le=120000)
    api_worker_threads: int = Field(default=64, ge=40, le=256)
    api_max_concurrent_requests: int = Field(default=24, ge=1, le=200)
    api_concurrency_wait_seconds: float = Field(default=4.0, gt=0, le=30)
    report_rate_limit_count: int = Field(default=5, ge=1, le=100)
    report_rate_limit_window_seconds: int = Field(default=3600, ge=60, le=24 * 60 * 60)
    trusted_proxy_cidrs: str = ""
    shop_intake_admin_emails: str = "admin@example.invalid"
    shop_intake_auto_approve: bool = False
    intake_worker_key: str = ""
    detector_worker_key: str = ""
    detector_16688_on_oracle: bool = False
    discovery_worker_key: str = ""
    collector_worker_key: str = ""
    collector_results_dir: str = "./data/collector-results"
    collector_enabled: bool = False
    intake_lease_seconds: int = Field(default=900, ge=60, le=24 * 60 * 60)
    discovery_enabled: bool = True
    discovery_sources: str = "seed,16688,commoncrawl,bing,github"
    discovery_max_raw_urls: int = Field(default=2000, ge=1, le=10_000)
    discovery_max_new_candidates: int = Field(default=1000, ge=1, le=10_000)
    discovery_max_processed_candidates: int = Field(default=3000, ge=1, le=10_000)
    discovery_reverify_stale_hours: float = Field(default=24, ge=1, le=24 * 30)
    discovery_bing_pages: int = Field(default=5, ge=1, le=20)
    discovery_bing_count: int = Field(default=30, ge=10, le=50)
    discovery_bing_delay_seconds: float = Field(default=2.0, ge=0, le=60)
    discovery_github_pages: int = Field(default=3, ge=1, le=10)
    discovery_github_count: int = Field(default=100, ge=1, le=100)
    discovery_github_max_candidates: int = Field(default=300, ge=0, le=500)
    discovery_commoncrawl_indexes: int = Field(default=2, ge=1, le=10)
    discovery_commoncrawl_max_urls: int = Field(default=500, ge=1, le=2000)
    discovery_request_interval_seconds: float = Field(default=2.0, ge=0.5, le=60)
    discovery_dujiao_auto_approve: bool = True
    discovery_woocommerce_auto_approve: bool = True
    discovery_schema_auto_approve: bool = False
    discovery_merchant_auto_approve: bool = False
    discovery_16688_auto_approve: bool = False
    resend_api_key: str = ""
    resend_from: str = ""
    smtp_host: str = ""
    smtp_port: int = Field(default=587, ge=1, le=65535)
    smtp_username: str = ""
    smtp_password: str = ""
    smtp_from: str = ""
    smtp_starttls: bool = True
    smtp_ssl: bool = False
    smtp_timeout_seconds: int = Field(default=20, ge=1, le=120)
    qq_auth_enabled: bool = False
    qq_app_id: str = ""
    qq_app_key: str = ""
    qq_redirect_uri: str = ""
    # Dev/test-only switch for mock QQ auth (mock login callback & scan-mock).
    # Never enable in production: it allows creating sessions without QQ authorization.
    qq_mock_auth_enabled: bool = False
    # Dev-only switch to print email login codes to the console when mail is unconfigured.
    dev_print_auth_codes: bool = False
    session_secret_key: str = "pricememo-auth-secret-key-change-in-production"
    bot_secret_encryption_key: str = ""
    bot_secret_encryption_previous_keys: str = ""
    session_cookie_name: str = "pm_session"
    session_max_age_days: int = Field(default=30, ge=1, le=365)
    privacy_log_retention_days: int = Field(default=90, ge=7, le=3650)
    api_docs_enabled: bool = True

    @field_validator("shop_intake_admin_emails")
    @classmethod
    def validate_admin_emails(cls, value: str) -> str:
        return ",".join(normalize_email(item) for item in value.replace(";", ",").split(",") if item.strip())


@lru_cache
def get_settings() -> Settings:
    return Settings()
