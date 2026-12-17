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
    "token",
    "secret",
    "private_key",
}
_TOKEN_RE = re.compile(r"(?i)(bearer\s+[a-z0-9._\-]+|sk-[a-z0-9]{8,}|nk_[a-z0-9]{8,}|eyj[a-z0-9_\-]{20,}\.[a-z0-9_\-]{10,})")
_EMAIL_RE = re.compile(r"[A-Z0-9._%+\-]+@[A-Z0-9.\-]+\.[A-Z]{2,}", re.I)
_PHONE_RE = re.compile(r"(?<!\d)(?:\+?86)?1[3-9]\d{9}(?!\d)")


def redact_text(value: str, *, keep: int = 4) -> str:
    text = _TOKEN_RE.sub("[REDACTED]", value)
    text = _EMAIL_RE.sub(lambda m: _mask(m.group(0), keep), text)
    text = _PHONE_RE.sub(lambda m: _mask(m.group(0), 3), text)
    return text


def _mask(value: str, keep: int) -> str:
    if len(value) <= keep:
        return "*" * len(value)
    return value[:keep] + "***"


def redact(value: Any) -> Any:
    """递归脱敏 dict/list/str。复杂对象转成可 JSON 的安全载荷。"""
    if value is None or isinstance(value, int | float | bool):
        return value
    if isinstance(value, str):
        return redact_text(value)
    if isinstance(value, dict):
        safe: dict[str, Any] = {}
        for key, item in value.items():
            lowered = str(key).lower()
            if any(secret in lowered for secret in _SECRET_KEYS):
                safe[str(key)] = "[REDACTED]"
            else:
                safe[str(key)] = redact(item)
        return safe
    if isinstance(value, list | tuple):
        return [redact(item) for item in value[:50]]
    return redact_text(str(value))
