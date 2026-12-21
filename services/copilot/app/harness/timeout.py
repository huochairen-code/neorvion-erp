"""分层超时：Run 截止约束单次模型/工具/HTTP 的实际等待时间。

活跃执行时间与审批等待、SSE 连接生命周期分开。
进程内 monotonic 只用于当前 Worker；跨进程以 deadline_at 墙钟为准。
取消本地协程不能保证远端业务已停止，超时写操作按结果未知处理。
"""

from __future__ import annotations

from app.harness.budget import ExecutionBudget
from app.harness.errors import CODE_RUN_TIMEOUT, stop_error


def remaining_or_raise(budget: ExecutionBudget | None) -> float | None:
    if budget is None:
        return None
    budget.raise_if_deadline()
    return budget.remaining_seconds()


def cap_timeout(configured: float, remaining: float | None) -> float:
    """单次调用超时取配置与 Run 剩余时间的较小值。"""
    if remaining is None:
        return max(0.01, float(configured))
    if remaining <= 0:
        raise stop_error("RUN_TIMEOUT", code=CODE_RUN_TIMEOUT, status_code=504)
    return max(0.01, min(float(configured), float(remaining)))
