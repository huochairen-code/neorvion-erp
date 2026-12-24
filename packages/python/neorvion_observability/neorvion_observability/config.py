"""从环境变量读取可观测性配置。未启用时全部埋点退化为 NoOp。"""

from __future__ import annotations

import os
from dataclasses import dataclass


def _env_bool(name: str, default: bool = False) -> bool:
    raw = os.getenv(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def _env_float(name: str, default: float) -> float:
    raw = os.getenv(name)
    if raw is None or not raw.strip():
        return default
    try:
        return float(raw)
    except ValueError:
        return default


def _env_int(name: str, default: int) -> int:
    raw = os.getenv(name)
    if raw is None or not raw.strip():
        return default
    try:
        return int(raw)
    except ValueError:
        return default


@dataclass(frozen=True, slots=True)
class ObservabilitySettings:
    """进程级 OTel 配置。业务 run_id 不是 OTel trace_id，两者禁止互相转换。"""

    enabled: bool
    endpoint: str
    service_name: str
    service_version: str
    environment: str
    sample_ratio: float
    export_timeout_millis: int
    instrument_fastapi: bool
    instrument_httpx: bool
    instrument_sqlalchemy: bool
    capture_db_statement: bool

    @property
    def sample_ratio_clamped(self) -> float:
        return min(1.0, max(0.0, self.sample_ratio))


def load_settings(
    *,
    service_name: str,
    service_version: str = "",
    environment: str = "",
) -> ObservabilitySettings:
    """组合标准 OTEL_* 与 NEORVION_OTEL_*。默认关闭，避免测试和未部署 Collector 时阻塞。"""
    env = environment or os.getenv("NEORVION_OTEL_ENVIRONMENT") or os.getenv("APP_ENV") or "development"
    return ObservabilitySettings(
        enabled=_env_bool("NEORVION_OTEL_ENABLED", False),
        endpoint=(
            os.getenv("OTEL_EXPORTER_OTLP_ENDPOINT")
            or os.getenv("NEORVION_OTEL_EXPORTER_OTLP_ENDPOINT")
            or "http://127.0.0.1:4318"
        ).rstrip("/"),
        service_name=os.getenv("OTEL_SERVICE_NAME") or service_name,
        service_version=service_version or os.getenv("OTEL_SERVICE_VERSION") or os.getenv("APP_VERSION") or "",
        environment=env,
        sample_ratio=_env_float("NEORVION_OTEL_SAMPLE_RATIO", 1.0),
        export_timeout_millis=_env_int("NEORVION_OTEL_EXPORT_TIMEOUT_MS", 5000),
        instrument_fastapi=_env_bool("NEORVION_OTEL_INSTRUMENT_FASTAPI", True),
        instrument_httpx=_env_bool("NEORVION_OTEL_INSTRUMENT_HTTPX", True),
        instrument_sqlalchemy=_env_bool("NEORVION_OTEL_INSTRUMENT_SQLALCHEMY", True),
        capture_db_statement=_env_bool("NEORVION_OTEL_CAPTURE_DB_STATEMENT", False),
    )
