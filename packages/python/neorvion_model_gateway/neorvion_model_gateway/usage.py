"""把供应商 usage 归一化。缺失字段保持 None，禁止填 0。"""

from __future__ import annotations

from typing import Any

from neorvion_model_gateway.types import NormalizedUsage, UsageSource


def _int(value: Any) -> int | None:
    if value is None or value == "":
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def normalize_usage(raw: Any, *, default_source: UsageSource = "UNKNOWN") -> NormalizedUsage:
    payload = raw if isinstance(raw, dict) else {}
    prompt = _int(
        payload.get("prompt_tokens")
        if payload.get("prompt_tokens") is not None
        else payload.get("input_tokens")
    )
    completion = _int(
        payload.get("completion_tokens")
        if payload.get("completion_tokens") is not None
        else payload.get("output_tokens")
    )
    cached = _int(payload.get("cached_tokens"))
    details = payload.get("prompt_tokens_details") if isinstance(payload.get("prompt_tokens_details"), dict) else {}
    if cached is None:
        cached = _int(details.get("cached_tokens"))
    completion_details = (
        payload.get("completion_tokens_details")
        if isinstance(payload.get("completion_tokens_details"), dict)
        else {}
    )
    reasoning = _int(payload.get("reasoning_tokens") or completion_details.get("reasoning_tokens"))
    embedding = _int(payload.get("embedding_tokens"))
    if embedding is None and prompt is not None and completion is None:
        embedding = prompt
    elif embedding is None and prompt is None:
        embedding = _int(payload.get("total_tokens"))
    rerank_docs = _int(payload.get("rerank_documents") or payload.get("document_count"))
    image_count = _int(payload.get("image_count") or payload.get("n") or payload.get("image_count_used"))
    source = payload.get("usage_source") or default_source
    if source not in {"PROVIDER", "ESTIMATED", "UNKNOWN"}:
        source = default_source
    has_any = any(
        item is not None
        for item in (prompt, completion, cached, reasoning, embedding, rerank_docs, image_count)
    )
    if has_any and source == "UNKNOWN" and default_source == "PROVIDER":
        source = "PROVIDER"
    if not has_any:
        source = "UNKNOWN"
        embedding = None
    return NormalizedUsage(
        input_tokens=prompt,
        output_tokens=completion,
        cached_tokens=cached,
        reasoning_tokens=reasoning,
        embedding_tokens=embedding,
        rerank_documents=rerank_docs,
        image_count=image_count,
        usage_source=source,  # type: ignore[arg-type]
        raw={key: value for key, value in payload.items() if key not in {"api_key", "authorization"}},
    )


def estimate_chat_input(messages: list[Any] | None, fallback: int | None = None) -> int | None:
    """本地粗估，仅用于预算预占上限。结果必须标记 ESTIMATED。"""
    if not messages:
        return fallback
    total = 0
    for item in messages:
        if isinstance(item, dict):
            total += len(str(item.get("content") or "")) // 4 + 4
        else:
            total += len(str(item)) // 4 + 4
    return max(1, total)
