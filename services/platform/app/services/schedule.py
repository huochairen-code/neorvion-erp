"""调度窗口与频率控制。纯函数，便于单测且不依赖分布式 exactly-once。"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any


ALLOWED_EXECUTION_KINDS = frozenset({"REPLAY"})
MANUAL_EXECUTION_KINDS = frozenset(
    {"REPLAY", "SELECTOR_LIVE", "INTENT_LIVE", "LIVE", "END_TO_END", "MOCK"}
)
VERSION_TRIGGERS = frozenset(
    {"VERSION_CHANGE", "COMMIT", "PROMPT_CHANGE", "MODEL_CHANGE", "RAG_CHANGE"}
)
# 定时持续评测仍只允许 REPLAY。受信任发布候选可在预算约束下跑 LIVE。
# 手动 LIVE/E2E 由 EvaluationHubService 另行放行，且强制禁止写工具。


def interval_bucket(now: datetime, interval_minutes: int) -> datetime:
    """把当前时间对齐到固定窗口起点，用于同一时间窗口去重。"""
    minutes = max(int(interval_minutes), 1)
    epoch_minutes = int(now.timestamp() // 60)
    bucket = (epoch_minutes // minutes) * minutes
    return datetime.fromtimestamp(bucket * 60, tz=UTC)


def advance_next_run(next_run_at: datetime, now: datetime, interval_minutes: int) -> datetime:
    """错过的窗口不回放成多次任务：只保留一个到期槽，随后跳到当前之后。"""
    step = timedelta(minutes=max(int(interval_minutes), 1))
    nxt = next_run_at + step
    while nxt <= now:
        nxt += step
    return nxt


def trigger_key_for(kind: str, *, slot: datetime | None = None, event_key: str | None = None) -> str:
    if kind == "INTERVAL":
        if slot is None:
            raise ValueError("INTERVAL 触发需要窗口起点")
        return f"interval:{slot.isoformat()}"
    if kind in VERSION_TRIGGERS:
        return f"{kind.lower()}:{event_key or 'unspecified'}"
    if kind == "CANDIDATE":
        return f"candidate:{event_key or slot.isoformat() if slot else 'manual'}"
    return f"manual:{event_key or datetime.now(UTC).isoformat()}"


def frequency_blocked(last_triggered_at: datetime | None, now: datetime, min_interval_seconds: int) -> bool:
    if last_triggered_at is None:
        return False
    return (now - last_triggered_at).total_seconds() < max(int(min_interval_seconds), 0)


def concurrency_blocked(running_count: int, max_concurrency: int) -> bool:
    return running_count >= max(int(max_concurrency), 1)


def estimated_usage(max_samples: int | None, token_budget: int | None) -> dict[str, Any]:
    """估算消耗。不得当作真实账单。"""
    return {
        "basis": "estimate",
        "max_samples": max_samples,
        "token_budget": token_budget,
        "note": "估算值，不是源服务账单",
    }


def reject_live_kind(
    execution_kind: str,
    *,
    allow_trusted_live: bool = False,
    trigger_kind: str = "INTERVAL",
) -> str | None:
    kind = (execution_kind or "REPLAY").upper()
    trigger = (trigger_kind or "INTERVAL").upper()
    if kind == "END_TO_END":
        return "END_TO_END 未通过写操作安全验收，禁止自动评测"
    if trigger == "INTERVAL" and kind != "REPLAY":
        return "定时持续评测仅允许 REPLAY，避免消耗真实模型和写路径"
    if allow_trusted_live and kind == "LIVE" and trigger in {"MANUAL", "COMMIT", *VERSION_TRIGGERS}:
        return None
    if kind not in {"REPLAY", "SELECTOR_LIVE", "INTENT_LIVE", "LIVE", "MOCK"}:
        return f"不支持的评测模式 {kind}"
    if kind in {"SELECTOR_LIVE", "INTENT_LIVE", "LIVE", "MOCK"} and not allow_trusted_live:
        return "持续评测仅允许 REPLAY，避免消耗真实写路径或未验收 LIVE"
    return None
