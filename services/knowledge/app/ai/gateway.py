from __future__ import annotations

import uuid
from collections.abc import AsyncIterator
from functools import lru_cache
from typing import Any

from neorvion_model_gateway import (
    GatewayError,
    HttpControlPlane,
    InvokeResult,
    MemoryControlPlane,
    ModelGateway,
    ModelRecord,
    ModelRequest,
    StreamChunk,
    current_request,
    estimate_chat_input,
    normalize_usage,
)

from app.ai.types import ChatDelta, RerankHit
from app.core.config import settings
from app.core.exceptions import AppError


def _raise(exc: GatewayError) -> None:
    raise AppError(exc.message, code=exc.code, status_code=exc.status_code, data=exc.data) from exc


@lru_cache
def get_model_gateway() -> ModelGateway:
    if (
        not settings.is_test
        and settings.platform_base_url.strip()
        and settings.iam_internal_key.strip()
    ):
        plane: MemoryControlPlane | HttpControlPlane = HttpControlPlane(
            base_url=settings.platform_base_url,
            internal_key=settings.iam_internal_key,
            timeout_seconds=settings.model_gateway_timeout_seconds,
        )
    else:
        plane = MemoryControlPlane()
    return ModelGateway(plane, source_service="knowledge")


def _local(model: str, model_type: str, provider: str) -> ModelRecord:
    return ModelRecord(
        model_key=model,
        provider_key=provider,
        display_name=model,
        provider_model_id=model,
        model_type=model_type,  # type: ignore[arg-type]
        capabilities=(model_type.lower(),),
        embedding_dimensions=settings.embedding_dimensions if model_type == "EMBEDDING" else None,
        health_state="CONFIGURED",
    )


class GatewayChatClient:
    def __init__(self, inner, *, model: str, pin_model: bool = False) -> None:
        self._inner = inner
        self.model = model
        self.pin_model = pin_model

    def stream(self, messages: list[dict[str, str]]) -> AsyncIterator[ChatDelta]:
        return self._stream(messages)

    async def _stream(self, messages: list[dict[str, str]]) -> AsyncIterator[ChatDelta]:
        bound = current_request()
        request = ModelRequest(
            source_service="knowledge",
            model_type="CHAT",
            alias=(bound.alias if bound else None) or "knowledge.rag.answer",
            tenant_id=bound.tenant_id if bound else None,
            user_id=bound.user_id if bound else None,
            call_id=(bound.call_id if bound else None) or uuid.uuid4().hex,
            requested_model=self.model if self.pin_model else None,
            estimated_input_tokens=estimate_chat_input(messages),
            max_output_tokens=1024,
            allow_fallback=not self.pin_model,
            strict_experiment=self.pin_model,
            hard_budget=settings.model_gateway_hard_budget,
        )
        local = _local(self.model, "CHAT", settings.resolved_provider("chat"))

        async def factory(_model: ModelRecord) -> AsyncIterator[StreamChunk]:
            async for delta in self._inner.stream(messages):
                usage = None
                if delta.finished:
                    usage = normalize_usage(
                        {
                            "prompt_tokens": delta.prompt_tokens,
                            "completion_tokens": delta.completion_tokens,
                        },
                        default_source="PROVIDER",
                    )
                yield StreamChunk(
                    text=delta.text,
                    usage=usage,
                    finished=delta.finished,
                )

        try:
            async for chunk in get_model_gateway().stream(request, factory, local_model=local):
                usage = chunk.usage
                yield ChatDelta(
                    text=chunk.text,
                    prompt_tokens=usage.input_tokens if usage else None,
                    completion_tokens=usage.output_tokens if usage else None,
                    finished=chunk.finished,
                )
        except GatewayError as exc:
            _raise(exc)


class GatewayEmbeddingClient:
    def __init__(self, inner, *, model: str) -> None:
        self._inner = inner
        self.model = model

    async def embed(self, texts: list[str]) -> list[list[float]]:
        vectors, _usage = await self.embed_with_usage(texts)
        return vectors

    async def embed_with_usage(self, texts: list[str]) -> tuple[list[list[float]], dict[str, Any] | None]:
        bound = current_request()
        request = ModelRequest(
            source_service="knowledge",
            model_type="EMBEDDING",
            alias="knowledge.rag.embedding",
            tenant_id=bound.tenant_id if bound else None,
            user_id=bound.user_id if bound else None,
            call_id=uuid.uuid4().hex,
            requested_model=self.model,
            required_capabilities=("embedding",),
            allow_fallback=False,
            hard_budget=settings.model_gateway_hard_budget,
            stream=False,
            extra={"index_version": settings.embedding_model},
        )
        local = _local(self.model, "EMBEDDING", settings.resolved_provider("embedding"))

        async def factory(_model: ModelRecord) -> InvokeResult:
            detailed = getattr(self._inner, "embed_with_usage", None)
            if detailed:
                vectors, usage = await detailed(texts)
            else:
                vectors = await self._inner.embed(texts)
                usage = None
            return InvokeResult(
                usage=normalize_usage(usage or {}, default_source="PROVIDER" if usage else "UNKNOWN"),
                extra={"vectors": vectors},
                actual_model=self.model,
            )

        try:
            result = await get_model_gateway().execute(request, factory, local_model=local)
        except GatewayError as exc:
            _raise(exc)
            raise
        vectors = list(result.extra.get("vectors") or [])
        usage = None
        if result.usage:
            usage = {
                "prompt_tokens": result.usage.input_tokens or result.usage.embedding_tokens,
                "embedding_tokens": result.usage.embedding_tokens,
                "usage_source": result.usage.usage_source,
            }
        return vectors, usage


class GatewayRerankClient:
    def __init__(self, inner, *, model: str) -> None:
        self._inner = inner
        self.model = model

    async def rerank(self, query: str, documents: list[str]) -> list[RerankHit]:
        bound = current_request()
        request = ModelRequest(
            source_service="knowledge",
            model_type="RERANK",
            alias="knowledge.rag.rerank",
            tenant_id=bound.tenant_id if bound else None,
            call_id=uuid.uuid4().hex,
            requested_model=self.model,
            allow_fallback=False,
            hard_budget=settings.model_gateway_hard_budget,
            stream=False,
        )
        local = _local(self.model, "RERANK", settings.resolved_provider("rerank"))

        async def factory(_model: ModelRecord) -> InvokeResult:
            hits = await self._inner.rerank(query, documents)
            return InvokeResult(
                usage=normalize_usage(
                    {"rerank_documents": len(documents), "usage_source": "ESTIMATED"},
                    default_source="ESTIMATED",
                ),
                extra={"hits": hits},
                actual_model=self.model,
            )

        try:
            result = await get_model_gateway().execute(request, factory, local_model=local)
        except GatewayError as exc:
            _raise(exc)
            raise
        return list(result.extra.get("hits") or [])
