"""请求级 request_id，与 ERP 响应头约定保持一致。

使用纯 ASGI 中间件，避免 Starlette BaseHTTPMiddleware 在客户端取消
（浏览器 Network 显示「已取消」）后卡住后续 HTTP 请求。
"""

from __future__ import annotations

import re
import uuid
from contextvars import ContextVar

from starlette.datastructures import MutableHeaders
from starlette.requests import Request
from starlette.types import ASGIApp, Message, Receive, Scope, Send

REQUEST_ID_HEADER = "X-Request-ID"
_REQUEST_ID_HEADER_BYTES = b"x-request-id"
_REQUEST_ID_PATTERN = re.compile(r"^[A-Za-z0-9._-]{8,64}$")

current_request_id: ContextVar[str | None] = ContextVar("current_request_id", default=None)


def get_request_id() -> str | None:
    return current_request_id.get()


def new_request_id() -> str:
    return uuid.uuid4().hex


def resolve_request_id(raw: str | None) -> str:
    if raw is None:
        return new_request_id()
    candidate = raw.strip()
    if _REQUEST_ID_PATTERN.fullmatch(candidate):
        return candidate
    return new_request_id()


def _incoming_request_id(scope: Scope) -> str | None:
    for key, value in scope.get("headers") or []:
        if key == _REQUEST_ID_HEADER_BYTES:
            return value.decode("latin-1")
    return None


class RequestIdMiddleware:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        request_id = resolve_request_id(_incoming_request_id(scope))
        request = Request(scope)
        request.state.request_id = request_id
        token = current_request_id.set(request_id)

        async def send_with_id(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                headers[REQUEST_ID_HEADER] = request_id
            await send(message)

        try:
            await self.app(scope, receive, send_with_id)
        finally:
            current_request_id.reset(token)
