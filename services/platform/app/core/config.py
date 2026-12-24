from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

_PLATFORM_DIR = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    """Platform 配置。不持有业务库写账号，只通过内部导出接口拉取数据。"""

    model_config = SettingsConfigDict(
        env_file=_PLATFORM_DIR / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "Neorvion Platform"
    app_env: str = "development"
    app_host: str = "0.0.0.0"
    app_port: int = 8014
    app_version: str = "4.0.0"
    git_sha: str = ""
    enable_api_docs: bool = True
    cors_origins: str = (
        "http://localhost:8020,http://127.0.0.1:8020,"
        "http://localhost:8015,http://127.0.0.1:8015"
    )

    iam_jwt_issuer: str = "neorvion-iam"
    iam_jwt_audience: str = "neorvion-platform"
    iam_jwks_url: str = "http://127.0.0.1:8010/.well-known/jwks.json"
    iam_jwt_key_id: str = "jwt-v1"
    iam_jwt_public_key_path: str = ""
    iam_jwt_private_key_path: str = ""
    iam_base_url: str = "http://127.0.0.1:8010"
    iam_internal_key: str = ""

    database_url: str = (
        "postgresql+psycopg://neorvion_platform:change-me@127.0.0.1:5432/neorvion_platform"
    )
    test_database_url: str = (
        "postgresql+psycopg://neorvion_platform:change-me@127.0.0.1:5432/neorvion_platform_test"
    )
    database_pool_size: int = 5
    database_max_overflow: int = 5
    database_pool_timeout_seconds: float = 3.0
    database_connect_timeout_seconds: int = 3
    database_statement_timeout_ms: int = 8000

    redis_url: str = "redis://127.0.0.1:6379/0"
    job_queue_key: str = "platform:jobs:v1"
    job_lock_ttl_seconds: int = 300
    job_lease_seconds: int = 120
    sync_timeout_seconds: int = 600
    eval_timeout_seconds: int = 1800
    sync_overlap_seconds: int = 30
    worker_id: str = ""

    erp_base_url: str = "http://127.0.0.1:8011"
    knowledge_base_url: str = "http://127.0.0.1:8012"
    copilot_base_url: str = "http://127.0.0.1:8013"
    source_timeout_seconds: float = 15.0

    sync_page_size: int = 100
    event_retention_days: int = 90
    metric_retention_days: int = 180
    audit_retention_days: int = 365
    trace_retention_days: int = 30
    trace_io_max_chars: int = 500
    jaeger_query_url: str = ""
    jaeger_query_timeout_seconds: float = 2.5
    slow_request_ms: int = 2000
    worker_poll_seconds: int = 3
    scheduler_poll_seconds: int = 20
    scheduler_lock_seconds: int = 25
    report_daily_enabled: bool = True
    alert_cooldown_minutes: int = 30
    scheduled_sync_enabled: bool = True
    scheduled_security_scan_enabled: bool = True

    def require_runtime_secrets(self) -> None:
        if not self.is_production:
            return
        if not self.iam_jwks_url and not self.iam_jwt_public_key_path:
            raise RuntimeError("生产环境必须配置 IAM_JWKS_URL 或 IAM_JWT_PUBLIC_KEY_PATH")
        if not self.iam_internal_key:
            raise RuntimeError("生产环境必须配置 IAM_INTERNAL_KEY")

    @property
    def is_production(self) -> bool:
        return self.app_env.lower() in {"prod", "production"}

    @property
    def is_test(self) -> bool:
        return self.app_env.lower() in {"test", "testing"}

    @property
    def cors_origin_list(self) -> list[str]:
        return [item.strip() for item in self.cors_origins.split(",") if item.strip()]

    @property
    def cors_origin_regex(self) -> str | None:
        if self.is_production:
            return None
        return r"https?://(localhost|127\.0\.0\.1)(:\d+)?"


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
