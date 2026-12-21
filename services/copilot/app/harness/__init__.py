"""Copilot Agent Harness：统一执行契约与协调，不替代 LangGraph。"""

from app.harness.contracts import (
    ExecutionEvent,
    ExecutionPolicy,
    ExecutionRequest,
    ExecutionResult,
)
from app.harness.coordinator import AgentHarness

__all__ = [
    "AgentHarness",
    "ExecutionEvent",
    "ExecutionPolicy",
    "ExecutionRequest",
    "ExecutionResult",
]
