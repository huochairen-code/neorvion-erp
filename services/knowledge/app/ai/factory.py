from functools import lru_cache

from app.ai.dashscope import DashScopeRerankClient
from app.ai.mock import MockChatClient, MockEmbeddingClient, MockRerankClient
from app.ai.openai_compat import (
    OpenAICompatChatClient,
    OpenAICompatEmbeddingClient,
    OpenAICompatRerankClient,
)
from app.ai.types import ChatClient, EmbeddingClient, RerankClient
from app.core.config import settings
from app.core.exceptions import AppError


def _wrap_embedding(client: EmbeddingClient) -> EmbeddingClient:
    if not settings.model_gateway_enabled:
        return client
    from app.ai.gateway import GatewayEmbeddingClient

    return GatewayEmbeddingClient(client, model=settings.embedding_model)


def _wrap_chat(client: ChatClient, *, model: str, pin_model: bool) -> ChatClient:
    if not settings.model_gateway_enabled:
        return client
    from app.ai.gateway import GatewayChatClient

    return GatewayChatClient(client, model=model, pin_model=pin_model)


def _wrap_rerank(client: RerankClient | None) -> RerankClient | None:
    if client is None or not settings.model_gateway_enabled:
        return client
    from app.ai.gateway import GatewayRerankClient

    return GatewayRerankClient(client, model=settings.rerank_model)


@lru_cache
def get_embedding_client() -> EmbeddingClient:
    if settings.resolved_provider("embedding") == "mock":
        return _wrap_embedding(MockEmbeddingClient())
    base_url = settings.resolved_embedding_base_url()
    if not base_url:
        raise AppError("未配置 Embedding Base URL", code=50360, status_code=503)
    return _wrap_embedding(
        OpenAICompatEmbeddingClient(
            base_url=base_url,
            api_key=settings.resolved_embedding_api_key(),
            model=settings.embedding_model,
        )
    )


def build_chat_client(*, model: str | None = None) -> ChatClient:
    """按本次调用创建客户端，不改全局 settings，也不复用缓存实例。"""
    resolved = (model or settings.chat_model).strip()
    if settings.resolved_provider("chat") == "mock":
        client: ChatClient = MockChatClient()
        client.model = resolved or "mock"  # type: ignore[attr-defined]
    else:
        client = OpenAICompatChatClient(
            base_url=settings.resolved_chat_base_url(),
            api_key=settings.resolved_chat_api_key(),
            model=resolved,
        )
    return _wrap_chat(client, model=resolved, pin_model=model is not None)


@lru_cache
def get_chat_client() -> ChatClient:
    return build_chat_client()


@lru_cache
def get_rerank_client() -> RerankClient | None:
    provider = settings.resolved_provider("rerank")
    if provider == "mock":
        return _wrap_rerank(MockRerankClient())
    if not settings.rerank_model.strip():
        return None
    api_key = settings.resolved_rerank_api_key()
    if not api_key:
        return None
    base_url = settings.resolved_rerank_base_url()
    if provider == "dashscope":
        return _wrap_rerank(
            DashScopeRerankClient(base_url=base_url, api_key=api_key, model=settings.rerank_model)
        )
    if not base_url:
        return None
    return _wrap_rerank(
        OpenAICompatRerankClient(base_url=base_url, api_key=api_key, model=settings.rerank_model)
    )
