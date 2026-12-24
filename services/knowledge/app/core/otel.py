"""Knowledge 进程的 OpenTelemetry 生命周期。"""

from __future__ import annotations

from typing import Any

from neorvion_observability import setup_observability, shutdown_observability

from app.core.config import settings
from app.db.session import engine


def init_otel(app: Any | None = None):
    return setup_observability(
        service_name="knowledge",
        service_version=settings.app_version,
        environment=settings.app_env,
        app=app,
        sqlalchemy_engines=[engine],
        excluded_urls="health,docs,redoc,openapi.json,/api/v1/health",
    )


def close_otel() -> None:
    shutdown_observability()
