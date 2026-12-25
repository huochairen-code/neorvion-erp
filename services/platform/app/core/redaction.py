"""脱敏。禁止把密码、Token、API Key 完整写入 Platform。"""

from __future__ import annotations

import re
from typing import Any

_SECRET_KEYS = {
    "password",
    "password_hash",
    "access_token",
    "refresh_token",
    "api_key",
    "apikey",
    "client_secret",
    "authorization",
    "secret",
    "private_key",
}
_TOKEN_METRIC_KEYS = {
    "input_tokens",
    "output_tokens",
    "cached_tokens",
    "reasoning_tokens",
    "prompt_tokens",
    "completion_tokens",
    "total_tokens",
    "embedding_prompt_tokens",
    "embedding_tokens_estimated",
}
_IO_KEYS = {
    "query",
    "answer",
    "expected",
    "actual",
    "retrieved",
    "expected_answer",
    "input_snapshot",
    "output_snapshot",
    "input_summary",
    "output_summary",
    "prompt",
    "content",
}
_TOKEN_RE = re.compile(
    r"(?i)(bearer\s+[a-z0-9._\-]+|sk-[a-z0-9]{8,}|nk_[a-z0-9]{8,}|eyj[a-z0-9_\-]{20,}\.[a-z0-9_\-]{10,})"
)
_EMAIL_RE = re.compile(r"[A-Z0-9._%+\-]+@[A-Z0-9.\-]+\.[A-Z]{2,}", re.I)
_PHONE_RE = re.compile(r"(?<!\d)(?:\+?86)?1[3-9]\d{9}(?!\d)")
_ID_CARD_RE = re.compile(
    r"(?<!\d)[1-9]\d{5}(?:18|19|20)\d{2}(?:0[1-9]|1[0-2])(?:0[1-9]|[12]\d|3[01])\d{3}[\dXx](?!\d)"
)


def redact_text(value: str, *, keep: int = 4, max_len: int | None = None) -> str:
    text = _TOKEN_RE.sub("[REDACTED]", value)
    text = _EMAIL_RE.sub(lambda m: _mask(m.group(0), keep), text)
    text = _PHONE_RE.sub(lambda m: _mask(m.group(0), 3), text)
    text = _ID_CARD_RE.sub(lambda m: _mask(m.group(0), 4), text)
    if max_len is not None and len(text) > max_len:
        text = text[:max_len] + "…"
    return text


def _mask(value: str, keep: int) -> str:
    if len(value) <= keep:
        return "*" * len(value)
    return value[:keep] + "***"


def _is_secret_key(key: str) -> bool:
    lowered = str(key).lower()
    if lowered in _TOKEN_METRIC_KEYS:
        return False
    if lowered in _SECRET_KEYS:
        return True
    if lowered.endswith("_token") or lowered.endswith("_secret") or lowered.endswith("_key"):
        return lowered not in _TOKEN_METRIC_KEYS
    return False


def redact(value: Any, *, max_len: int | None = None) -> Any:
    """递归脱敏 dict/list/str。复杂对象转成可 JSON 的安全载荷。"""
    if value is None or isinstance(value, int | float | bool):
        return value
    if isinstance(value, str):
        return redact_text(value, max_len=max_len)
    if isinstance(value, dict):
        safe: dict[str, Any] = {}
        for key, item in value.items():
            if _is_secret_key(key):
                safe[str(key)] = "[REDACTED]"
            else:
                safe[str(key)] = redact(item, max_len=max_len)
        return safe
    if isinstance(value, list | tuple):
        return [redact(item, max_len=max_len) for item in value[:50]]
    return redact_text(str(value), max_len=max_len)


def strip_io(value: Any) -> Any:
    """无敏感权限时去掉输入输出原文，只保留结构字段。"""
    if isinstance(value, dict):
        safe: dict[str, Any] = {}
        for key, item in value.items():
            if str(key).lower() in _IO_KEYS:
                safe[str(key)] = "[REDACTED_IO]"
            else:
                safe[str(key)] = strip_io(item)
        return safe
    if isinstance(value, list | tuple):
        return [strip_io(item) for item in value[:50]]
    return value
