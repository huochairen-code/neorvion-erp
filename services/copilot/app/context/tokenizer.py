"""Token 计量。精确计数依赖提供商；缺省使用保守估算，宁可多计不可少计。"""

from __future__ import annotations

import json
from typing import Any, Literal

TokenMethod = Literal["estimate", "provider"]

_CJK_RANGES = (
    (0x3040, 0x30FF),
    (0x3400, 0x4DBF),
    (0x4E00, 0x9FFF),
    (0xF900, 0xFAFF),
    (0xFF00, 0xFFEF),
    (0x20000, 0x2A6DF),
)


def _is_cjk(char: str) -> bool:
    code = ord(char)
    return any(start <= code <= end for start, end in _CJK_RANGES)


def estimate_tokens(text: str) -> int:
    """按字符类别保守估算。中日韩按 2 token/字，其余按约 3 字符 1 token。

    用途：预算控制。不能当成账单级精确用量。现有 `(len+2)//3` 会低估中文。
    """
    if not text:
        return 0
    cjk = sum(1 for char in text if _is_cjk(char))
    other = len(text) - cjk
    return max(1, cjk * 2 + (other + 2) // 3)


def estimate_payload(value: Any) -> int:
    """估算任意可序列化结构占用的 token。"""
    if value is None:
        return 0
    if isinstance(value, str):
        return estimate_tokens(value)
    if isinstance(value, dict):
        content = value.get("content")
        extra = 0
        if value.get("tool_calls"):
            extra = estimate_payload(value.get("tool_calls"))
        if isinstance(content, str):
            return estimate_tokens(content) + extra + 4
        return estimate_tokens(json.dumps(value, ensure_ascii=False, default=str)) + extra
    if isinstance(value, (list, tuple)):
        return sum(estimate_payload(item) for item in value)
    return estimate_tokens(str(value))


def count_tokens(text: str, *, method: TokenMethod = "estimate") -> tuple[int, TokenMethod]:
    """返回 (数量, 方法)。当前仓库未引入 tokenizer 依赖，provider 路径回退估算。"""
    if method == "provider":
        counted = _try_provider_count(text)
        if counted is not None:
            return counted, "provider"
    return estimate_tokens(text), "estimate"


def _try_provider_count(text: str) -> int | None:
    """可选精确计数入口。未安装 tiktoken 时返回 None，调用方必须按估算处理。"""
    try:
        import tiktoken  # type: ignore[import-not-found]
    except Exception:
        return None
    try:
        encoding = tiktoken.get_encoding("cl100k_base")
        return len(encoding.encode(text or ""))
    except Exception:
        return None
