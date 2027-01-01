"""Copilot ChatAdapter 接入共享 Model Gateway。保留现有 Adapter，不改调用方接口。"""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator
from functools import lru_cache

from neorvion_model_gateway import (
    GatewayError,
    HttpControlPlane,
    MemoryControlPlane,
    ModelGateway,
    ModelRecord,
    ModelRequest,
    StreamChunk,
    current_request,
    estimate_chat_input,
)
from neorvion_model_gateway.usage import normalize_usage

from app.ai.types import ChatDelta, ModelMessage, ModelToolDefinition
from app.core.config import settings
from app.core.exceptions import AppError


def _to_app_error(exc: GatewayError) -> AppError:
    return AppError(exc.message, code=exc.code, status_code=exc.status_code, data=exc.data)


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
    return ModelGateway(plane, source_service="copilot")


def local_chat_record(*, provider: str, model: str, max_output_tokens: int | None = None) -> ModelRecord:
    return ModelRecord(
        model_key=model,
        provider_key=provider,
        display_name=model,
        provider_model_id=model,
        model_type="CHAT",
        capabilities=("stream", "tools"),
        stream=True,
        function_calling=True,
        max_output_tokens=max_output_tokens,
        health_state="CONFIGURED",
    )


class GatewayChatAdapter:
    """对外仍是 ChatAdapter。owns_retry=True，Harness 不再重试同一模型 HTTP。"""

    owns_retry = True

    def __init__(
        self,
        inner_factory,
        *,
        provider: str,
        model: str,
        pin_model: bool = False,
        alias: str = "copilot.agent.default",
    ) -> None:
        self._inner_factory = inner_factory
        self.provider = provider
        self.model = model
        self.pin_model = pin_model
        self.alias = alias
        self._inner = inner_factory(provider=provider, model=model)

    async def stream(
        self,
        messages: list[ModelMessage],
        *,
        tools: list[ModelToolDefinition] | None = None,
        tool_choice: str | None = None,
    ) -> AsyncIterator[ChatDelta]:
        bound = current_request()
        call_id = (bound.call_id if bound else None) or uuid.uuid4().hex
        request = ModelRequest(
            source_service="copilot",
            model_type="CHAT",
            alias=(bound.alias if bound else None) or self.alias,
            tenant_id=bound.tenant_id if bound else None,
            user_id=bound.user_id if bound else None,
            scene=bound.scene if bound else self.alias,
            call_id=call_id,
            request_id=bound.request_id if bound else None,
            trace_id=bound.trace_id if bound else None,
            run_id=bound.run_id if bound else None,
            business_purpose=bound.business_purpose if bound else self.alias,
            requested_model=self.model if self.pin_model else (bound.requested_model if bound else None),
            required_capabilities=("stream", "tools") if tools else ("stream",),
            estimated_input_tokens=estimate_chat_input(messages),
            max_output_tokens=settings.chat_max_output_tokens,
            allow_fallback=False
            if self.pin_model
            else (bound.allow_fallback if bound else True),
            strict_experiment=self.pin_model or (bound.strict_experiment if bound else False),
            hard_budget=bound.hard_budget if bound else settings.model_gateway_hard_budget,
            stream=True,
        )
        local = local_chat_record(provider=self.provider, model=self.model)

        async def factory(model: ModelRecord) -> AsyncIterator[StreamChunk]:
            adapter = self._inner_factory(
                provider=model.provider_key if model.provider_key != "mock" else self.provider,
                model=model.provider_model_id,
            )
            async for delta in adapter.stream(messages, tools=tools, tool_choice=tool_choice):
                usage = None
                if delta.usage:
                    usage = normalize_usage(delta.usage, default_source="PROVIDER")
                yield StreamChunk(
                    text=delta.text,
                    usage=usage,
                    finished=delta.finished,
                    extra={
                        "tool_calls": delta.tool_calls,
                        "finish_reason": delta.finish_reason,
                    },
                )

        try:
            async for chunk in get_model_gateway().stream(request, factory, local_model=local):
                extra = chunk.extra if isinstance(chunk.extra, dict) else {}
                usage = None
                if chunk.usage is not None:
                    usage = {
                        "prompt_tokens": chunk.usage.input_tokens,
                        "completion_tokens": chunk.usage.output_tokens,
                        "cached_tokens": chunk.usage.cached_tokens,
                        "reasoning_tokens": chunk.usage.reasoning_tokens,
                    }
                yield ChatDelta(
                    text=chunk.text,
                    usage=usage,
                    tool_calls=extra.get("tool_calls") or (),
                    finished=chunk.finished,
                    finish_reason=extra.get("finish_reason"),
                )
                if extra.get("actual_model"):
                    self.model = str(extra["actual_model"])
        except GatewayError as exc:
            raise _to_app_error(exc) from exc
