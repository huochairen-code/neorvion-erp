"""进程级 TracerProvider / MeterProvider 初始化。Collector 不可用时不得影响业务请求。"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any

from opentelemetry import metrics, trace
from opentelemetry.exporter.otlp.proto.http.metric_exporter import OTLPMetricExporter
from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
from opentelemetry.sdk.metrics import MeterProvider
from opentelemetry.sdk.metrics.export import PeriodicExportingMetricReader
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor, SpanExporter, SpanExportResult
from opentelemetry.sdk.trace.sampling import (
    ALWAYS_OFF,
    ALWAYS_ON,
    ParentBased,
    TraceIdRatioBased,
)

from neorvion_observability.config import ObservabilitySettings, load_settings
from neorvion_observability.redaction import RedactingSpanProcessor

logger = logging.getLogger(__name__)

_STATE: dict[str, Any] = {"initialized": False, "enabled": False, "settings": None}


class FailOpenSpanExporter(SpanExporter):
    """导出失败时丢弃本批 Span，不重试、不抛到请求线程。"""

    def __init__(self, wrapped: SpanExporter) -> None:
        self._wrapped = wrapped

    def export(self, spans) -> SpanExportResult:  # noqa: ANN001
        try:
            self._wrapped.export(spans)
        except Exception:
            logger.warning("otel span export failed; dropping batch", exc_info=True)
        return SpanExportResult.SUCCESS

    def shutdown(self) -> None:
        try:
            self._wrapped.shutdown()
        except Exception:
            logger.warning("otel span exporter shutdown failed", exc_info=True)

    def force_flush(self, timeout_millis: int = 30000) -> bool:
        try:
            return bool(self._wrapped.force_flush(timeout_millis))
        except Exception:
            logger.warning("otel span flush failed", exc_info=True)
            return False


@dataclass(slots=True)
class ObservabilityRuntime:
    enabled: bool
    settings: ObservabilitySettings
    tracer_provider: TracerProvider | None = None
    meter_provider: MeterProvider | None = None


def is_enabled() -> bool:
    return bool(_STATE.get("enabled"))


def current_settings() -> ObservabilitySettings | None:
    settings = _STATE.get("settings")
    return settings if isinstance(settings, ObservabilitySettings) else None


def setup_observability(
    *,
    service_name: str,
    service_version: str = "",
    environment: str = "",
    app: Any | None = None,
    sqlalchemy_engines: list[Any] | None = None,
    excluded_urls: str = "health,docs,redoc,openapi.json,jwks",
) -> ObservabilityRuntime:
    """初始化 Tracer/Meter，并按配置接入 FastAPI / HTTPX / SQLAlchemy。

    可重复调用：第二次直接返回。未启用时不创建导出器，埋点函数仍可安全调用。
    """
    if _STATE["initialized"]:
        settings = current_settings() or load_settings(
            service_name=service_name, service_version=service_version, environment=environment
        )
        return ObservabilityRuntime(enabled=is_enabled(), settings=settings)

    settings = load_settings(
        service_name=service_name,
        service_version=service_version,
        environment=environment,
    )
    _STATE["initialized"] = True
    _STATE["settings"] = settings
    if not settings.enabled:
        logger.info("otel disabled service=%s", settings.service_name)
        return ObservabilityRuntime(enabled=False, settings=settings)

    resource = Resource.create(
        {
            "service.name": settings.service_name,
            "service.version": settings.service_version or "unknown",
            "deployment.environment": settings.environment,
        }
    )
    ratio = settings.sample_ratio_clamped
    if ratio <= 0:
        sampler = ALWAYS_OFF
    elif ratio >= 1:
        sampler = ParentBased(ALWAYS_ON)
    else:
        sampler = ParentBased(TraceIdRatioBased(ratio))

    timeout_sec = max(0.2, settings.export_timeout_millis / 1000)
    span_exporter = FailOpenSpanExporter(
        OTLPSpanExporter(endpoint=f"{settings.endpoint}/v1/traces", timeout=timeout_sec)
    )
    provider = TracerProvider(resource=resource, sampler=sampler)
    provider.add_span_processor(RedactingSpanProcessor())
    provider.add_span_processor(
        BatchSpanProcessor(
            span_exporter,
            max_queue_size=2048,
            schedule_delay_millis=5000,
            max_export_batch_size=256,
            export_timeout_millis=settings.export_timeout_millis,
        )
    )
    trace.set_tracer_provider(provider)

    meter_provider: MeterProvider | None = None
    try:
        metric_exporter = OTLPMetricExporter(
            endpoint=f"{settings.endpoint}/v1/metrics",
            timeout=timeout_sec,
        )
        reader = PeriodicExportingMetricReader(
            metric_exporter,
            export_interval_millis=15000,
            export_timeout_millis=settings.export_timeout_millis,
        )
        meter_provider = MeterProvider(resource=resource, metric_readers=[reader])
        metrics.set_meter_provider(meter_provider)
    except Exception:
        logger.warning("otel meter setup failed; traces still enabled", exc_info=True)
        meter_provider = None

    _instrument(settings, app=app, sqlalchemy_engines=sqlalchemy_engines, excluded_urls=excluded_urls)
    _STATE["enabled"] = True
    logger.info(
        "otel enabled service=%s endpoint=%s sample_ratio=%s",
        settings.service_name,
        settings.endpoint,
        ratio,
    )
    return ObservabilityRuntime(
        enabled=True,
        settings=settings,
        tracer_provider=provider,
        meter_provider=meter_provider,
    )


def shutdown_observability() -> None:
    """进程退出时刷新缓冲区。失败只记日志。"""
    provider = trace.get_tracer_provider()
    if isinstance(provider, TracerProvider):
        try:
            provider.force_flush(timeout_millis=2000)
        except Exception:
            logger.warning("otel tracer flush failed", exc_info=True)
        try:
            provider.shutdown()
        except Exception:
            logger.warning("otel tracer shutdown failed", exc_info=True)
    meter = metrics.get_meter_provider()
    shutdown = getattr(meter, "shutdown", None)
    if callable(shutdown):
        try:
            shutdown()
        except Exception:
            logger.warning("otel meter shutdown failed", exc_info=True)
    _STATE["initialized"] = False
    _STATE["enabled"] = False
    _STATE["settings"] = None


def _instrument(
    settings: ObservabilitySettings,
    *,
    app: Any | None,
    sqlalchemy_engines: list[Any] | None,
    excluded_urls: str,
) -> None:
    if settings.instrument_fastapi and app is not None:
        try:
            from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor

            FastAPIInstrumentor.instrument_app(
                app,
                excluded_urls=excluded_urls,
                http_capture_headers_server_request=["x-request-id"],
                http_capture_headers_server_response=["x-request-id"],
                http_capture_headers_sanitize_fields=[
                    "authorization",
                    "cookie",
                    "set-cookie",
                    "x-internal-key",
                    "x-api-key",
                ],
            )
        except Exception:
            logger.warning("otel fastapi instrumentation failed", exc_info=True)
    if settings.instrument_httpx:
        try:
            from opentelemetry.instrumentation.httpx import HTTPXClientInstrumentor

            HTTPXClientInstrumentor().instrument()
        except Exception:
            logger.warning("otel httpx instrumentation failed", exc_info=True)
    if settings.instrument_sqlalchemy and sqlalchemy_engines:
        try:
            from opentelemetry.instrumentation.sqlalchemy import SQLAlchemyInstrumentor

            for engine in sqlalchemy_engines:
                sync_engine = getattr(engine, "sync_engine", engine)
                SQLAlchemyInstrumentor().instrument(
                    engine=sync_engine,
                    enable_commenter=False,
                    capture_parameters=False,
                )
                if not settings.capture_db_statement:
                    # 默认不把 SQL 文本写入 Span，避免查询参数泄漏。
                    continue
        except Exception:
            logger.warning("otel sqlalchemy instrumentation failed", exc_info=True)
