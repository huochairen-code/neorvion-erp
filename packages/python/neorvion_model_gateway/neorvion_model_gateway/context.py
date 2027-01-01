from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar, Token
from collections.abc import Iterator

from neorvion_model_gateway.types import ModelRequest

_request: ContextVar[ModelRequest | None] = ContextVar("neorvion_model_request", default=None)


def current_request() -> ModelRequest | None:
    return _request.get()


def bind_request(request: ModelRequest) -> Token[ModelRequest | None]:
    return _request.set(request)


def reset_request(token: Token[ModelRequest | None]) -> None:
    _request.reset(token)


@contextmanager
def use_request(request: ModelRequest) -> Iterator[ModelRequest]:
    token = bind_request(request)
    try:
        yield request
    finally:
        reset_request(token)
