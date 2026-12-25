"""业务 Task 的请求/判定契约。只描述归属，不授予工具权限。"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal

TaskRelation = Literal[
    "NEW_TASK",
    "CONTINUE_TASK",
    "SUPPLEMENT_INPUT",
    "SWITCH_TASK",
    "UPDATE_TASK",
    "CANCEL_TASK",
    "AMBIGUOUS",
]

TaskAction = Literal["new", "continue", "cancel", "update"]


@dataclass(frozen=True, slots=True)
class EntityRef:
    """已确认的定位实体。金额/库存不是定位实体，不得作为长期事实继承。"""

    kind: str
    value: str
    source: str = "user"
    source_message_id: int | None = None
    trusted: bool = True

    def as_dict(self) -> dict[str, Any]:
        return {
            "kind": self.kind,
            "value": self.value,
            "source": self.source,
            "source_message_id": self.source_message_id,
            "trusted": self.trusted,
        }


@dataclass(frozen=True, slots=True)
class TaskCandidate:
    id: int
    status: str
    goal: str
    task_type: str
    version: int
    missing_params: tuple[str, ...] = ()
    entity_refs: tuple[EntityRef, ...] = ()
    confirmed_params: dict[str, Any] = field(default_factory=dict)
    expires_at: object | None = None
    origin_message_id: int | None = None


@dataclass(frozen=True, slots=True)
class TaskResolveRequest:
    """一轮用户消息的归属判定输入。所有 ID 必须由调用方已做租户/用户过滤。"""

    text: str
    conversation_id: int
    user_message_id: int | None
    request_id: str
    retry_of_message_id: int | None = None
    retry_source_task_id: int | None = None
    requested_task_id: int | None = None
    reply_to_message_id: int | None = None
    reply_to_task_id: int | None = None
    task_action: TaskAction | None = None
    expected_task_version: int | None = None
    focus_task_id: int | None = None
    candidates: tuple[TaskCandidate, ...] = ()
    waiting_skill_key: str | None = None
    waiting_missing: tuple[str, ...] = ()
    recent_user_texts: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class TaskResolution:
    """TaskResolver 的唯一输出。失败或歧义时 relation=AMBIGUOUS，不得静默合并。"""

    relation: TaskRelation
    business_task_id: int | None
    candidates: tuple[TaskCandidate, ...] = ()
    reason: str = ""
    source_message_ids: tuple[int, ...] = ()
    inherit_entities: tuple[EntityRef, ...] = ()
    inherit_constraints: dict[str, Any] = field(default_factory=dict)
    missing: tuple[str, ...] = ()
    task_type: str = "generic"
    goal: str = ""
    clarification: str | None = None
    reopen: bool = False
    replaced_task_id: int | None = None

    def public_payload(self) -> dict[str, Any]:
        return {
            "relation": self.relation,
            "business_task_id": self.business_task_id,
            "reason": self.reason,
            "task_type": self.task_type,
            "missing": list(self.missing),
            "candidates": [
                {
                    "id": item.id,
                    "status": item.status,
                    "goal": item.goal[:80],
                    "task_type": item.task_type,
                    "version": item.version,
                }
                for item in self.candidates
            ],
            "reopen": self.reopen,
            "replaced_task_id": self.replaced_task_id,
            "clarification": self.clarification,
        }
