import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.v1.router import api_router
from app.clients import close_clients
from app.core.config import settings
from app.core.exceptions import register_exception_handlers
from app.core.logging import setup_logging
from app.core.otel import close_otel, init_otel
from app.core.request_id import REQUEST_ID_HEADER, RequestIdMiddleware
from app.db.session import SessionLocal, close_database
from app.services.bootstrap import bootstrap_catalog
from app.tasks.worker import recover_loop, scheduler_loop


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    setup_logging()
    settings.require_runtime_secrets()
    async with SessionLocal() as session:
        await bootstrap_catalog(session)
    recover_task = None
    scheduler_task = None
    if not settings.is_test:
        recover_task = asyncio.create_task(recover_loop(), name="platform-recover")
        scheduler_task = asyncio.create_task(scheduler_loop(), name="platform-scheduler")
    try:
        yield
    finally:
        for task in (recover_task, scheduler_task):
            if task is not None:
                task.cancel()
                try:
                    await task
                except asyncio.CancelledError:
                    pass
        await close_clients()
        await close_database()
        close_otel()


def create_app() -> FastAPI:
    docs_enabled = settings.enable_api_docs
    app = FastAPI(
        title=settings.app_name,
        version=settings.app_version,
        description="Neorvion Platform V4：OpenTelemetry 跨服务追踪、性能分析与治理中台。",
        lifespan=lifespan,
        docs_url="/docs" if docs_enabled else None,
        redoc_url="/redoc" if docs_enabled else None,
        openapi_url="/openapi.json" if docs_enabled else None,
    )
    app.add_middleware(RequestIdMiddleware)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,
        allow_origin_regex=settings.cors_origin_regex,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
        expose_headers=[REQUEST_ID_HEADER, "traceparent"],
    )
    register_exception_handlers(app)
    app.include_router(api_router)
    init_otel(app)
    return app


app = create_app()
