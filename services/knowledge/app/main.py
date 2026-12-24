import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.v1.router import api_router
from app.core.config import settings
from app.core.exceptions import register_exception_handlers
from app.core.logging import setup_logging
from app.core.otel import close_otel, init_otel
from app.core.request_id import REQUEST_ID_HEADER, RequestIdMiddleware
from app.db.session import engine
from app.services.chat_reconcile import reconcile_stale_streaming


async def _chat_reconcile_loop() -> None:
    await reconcile_stale_streaming()
    while True:
        await asyncio.sleep(max(10, settings.chat_reconcile_interval_seconds))
        await reconcile_stale_streaming()


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    setup_logging()
    settings.require_runtime_secrets()
    reconcile_task = None
    if not settings.is_test:
        reconcile_task = asyncio.create_task(_chat_reconcile_loop(), name="knowledge-chat-reconcile")
    try:
        yield
    finally:
        if reconcile_task is not None:
            reconcile_task.cancel()
            try:
                await reconcile_task
            except asyncio.CancelledError:
                pass
        await engine.dispose()
        close_otel()


def create_app() -> FastAPI:
    docs_enabled = settings.enable_api_docs
    app = FastAPI(
        title=settings.app_name,
        version=settings.app_version,
        description="多租户 AI 知识库后端。身份由 IAM 签发，本服务只校验 JWT 与授权快照。",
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
