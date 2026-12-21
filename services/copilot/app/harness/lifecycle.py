"""Run 生命周期语义。状态枚举继续使用 MessageStatus 与 AgentRun.status，不新增数据库状态。"""

from __future__ import annotations

# 权威终态：Message 与 AgentRun 共用这组字符串（Message 另有 COMPLETED）。
TERMINAL_AGENT_STATUSES = frozenset(
    {"SUCCEEDED", "FAILED", "CANCELLED", "DEGRADED", "INTERRUPTED", "TIMED_OUT"}
)
TERMINAL_MESSAGE_STATUSES = frozenset(
    {"COMPLETED", "FAILED", "CANCELLED", "INTERRUPTED", "TIMED_OUT"}
)

# 谁改状态：预检/占位由 PersistentChatService.prepare；执行中由 PersistentChatService.events
# 与 ConversationRepository.finish_*；补偿由 chat_reconcile；取消由 request_cancel + events。
AGENT_TRANSITIONS: dict[str, frozenset[str]] = {
    "RUNNING": TERMINAL_AGENT_STATUSES,
}

MESSAGE_TRANSITIONS: dict[str, frozenset[str]] = {
    "RUNNING": TERMINAL_MESSAGE_STATUSES,
}


def is_terminal_agent(status: str | None) -> bool:
    return str(status or "") in TERMINAL_AGENT_STATUSES


def is_terminal_message(status: str | None) -> bool:
    return str(status or "") in TERMINAL_MESSAGE_STATUSES


def can_transition_agent(current: str, nxt: str) -> bool:
    """AgentRun 只允许 RUNNING → 终态。终态不可互转，避免取消与完成竞态互相覆盖。"""
    if current == nxt:
        return True
    return nxt in AGENT_TRANSITIONS.get(current, frozenset())


def can_transition_message(current: str, nxt: str) -> bool:
    if current == nxt:
        return True
    return nxt in MESSAGE_TRANSITIONS.get(current, frozenset())


def phase_of(
    *,
    live_phase: str | None = None,
    message_status: str | None = None,
    agent_status: str | None = None,
    awaiting_input: bool = False,
) -> str:
    """用现有状态表达 Harness 阶段，不写入新列。

    RECEIVED/PREPARING 来自 ChatLiveRun.phase；WAITING 是已登记但尚未 Graph；
    RUNNING 是 Graph 执行；AWAITING_INPUT 是 Skill 补参或意图澄清（complete_without_run）；
    其余映射 Message/AgentRun 终态。
    """
    if awaiting_input:
        return "AWAITING_INPUT"
    if is_terminal_message(message_status):
        if message_status == "COMPLETED":
            return "COMPLETED"
        if message_status == "CANCELLED":
            return "CANCELLED"
        if message_status == "TIMED_OUT":
            return "FAILED"
        return "FAILED" if message_status == "FAILED" else "INTERRUPTED"
    if is_terminal_agent(agent_status):
        if agent_status in {"SUCCEEDED", "DEGRADED"}:
            return "COMPLETED"
        if agent_status == "CANCELLED":
            return "CANCELLED"
        return "FAILED" if agent_status in {"FAILED", "TIMED_OUT"} else "INTERRUPTED"
    if live_phase == "preparing":
        return "PREPARING"
    if live_phase == "running" or message_status == "RUNNING" or agent_status == "RUNNING":
        return "RUNNING"
    return "WAITING"


def can_retry_message(*, status: str, has_unsafe_write: bool) -> bool:
    """重试只允许失败类终态，且没有已成功的写工具。Graph 中间节点续跑不属于重试。"""
    if has_unsafe_write:
        return False
    return status in {"FAILED", "INTERRUPTED", "TIMED_OUT", "CANCELLED"}


def can_resume_graph() -> bool:
    """普通 Chat 没有 PostgresSaver，进程重启后不能从 LangGraph 节点续跑。"""
    return False


def duplicate_request_behavior(existing_status: str) -> str:
    """同一 client_request_id：RUNNING 复用订阅，COMPLETED 回放答案，其它终态 409。"""
    if existing_status == "RUNNING":
        return "RESUBSCRIBE"
    if existing_status == "COMPLETED":
        return "REPLAY_ANSWER"
    return "REJECT"
