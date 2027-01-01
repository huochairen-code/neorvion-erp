from functools import lru_cache

from app.ai.mock import MockChatAdapter
from app.ai.openai_compat import OpenAICompatChatAdapter
from app.ai.types import ChatAdapter
from app.core.config import settings
from app.core.exceptions import AppError


def build_inner_chat_adapter(
    *,
    provider: str | None = None,
    model: str | None = None,
    max_output_tokens: int | None = None,
    temperature: float | None = None,
) -> ChatAdapter:
    """直接创建供应商适配器，不含网关。"""
    resolved_provider = (provider or settings.model_provider).strip().lower()
    resolved_model = (model or settings.chat_model).strip()
    resolved_tokens = int(max_output_tokens or settings.chat_max_output_tokens)
    if resolved_provider == "mock":
        if settings.app_env.lower() not in {"test", "testing", "development", "dev"}:
            raise AppError("当前环境禁止 Mock 模型", code=50360, status_code=503)
        return MockChatAdapter(model=resolved_model or "mock", provider="mock")
    if resolved_provider != "openai_compat":
        raise AppError("不支持的模型 Provider", code=50061, status_code=500)
    return OpenAICompatChatAdapter(
        base_url=settings.chat_base_url,
        api_key=settings.resolved_chat_api_key(),
        model=resolved_model,
        timeout_seconds=settings.chat_timeout_seconds,
        max_output_tokens=resolved_tokens,
        temperature=temperature,
        provider=resolved_provider,
    )


def build_chat_adapter(
    *,
    provider: str | None = None,
    model: str | None = None,
    max_output_tokens: int | None = None,
    temperature: float | None = None,
) -> ChatAdapter:
    """按本次调用创建适配器，不改全局 settings，也不复用缓存实例。"""
    inner = build_inner_chat_adapter(
        provider=provider,
        model=model,
        max_output_tokens=max_output_tokens,
        temperature=temperature,
    )
    if not settings.model_gateway_enabled:
        return inner
    from app.ai.gateway import GatewayChatAdapter

    resolved_provider = (provider or settings.model_provider).strip().lower()
    resolved_model = (model or settings.chat_model).strip()
    return GatewayChatAdapter(
        lambda provider, model: build_inner_chat_adapter(
            provider=provider,
            model=model,
            max_output_tokens=max_output_tokens,
            temperature=temperature,
        ),
        provider=resolved_provider,
        model=resolved_model,
        pin_model=model is not None,
        alias="copilot.agent.default",
    )


@lru_cache
def get_chat_adapter() -> ChatAdapter:
    return build_chat_adapter()
