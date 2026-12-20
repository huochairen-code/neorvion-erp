"""规范化 memory_key 目录。模型不得为同一偏好发明无限多个 Key。"""

from __future__ import annotations

from dataclasses import dataclass

from app.models.memory import MemoryType


@dataclass(frozen=True, slots=True)
class MemoryKeySpec:
    key: str
    memory_type: MemoryType
    aliases: tuple[str, ...]
    auto_save: bool
    task_prefixes: tuple[str, ...]
    description: str


MEMORY_KEY_SPECS: tuple[MemoryKeySpec, ...] = (
    MemoryKeySpec(
        key="sales.analysis.currency",
        memory_type=MemoryType.USER_PREFERENCE,
        aliases=(
            "sales.currency",
            "sales.display.currency",
            "currency.sales",
            "analysis.currency",
        ),
        auto_save=True,
        task_prefixes=("sales", "analytics.sales"),
        description="销售分析默认币种",
    ),
    MemoryKeySpec(
        key="copilot.response.language",
        memory_type=MemoryType.USER_PREFERENCE,
        aliases=("ui.language", "response.language", "language", "answer.language"),
        auto_save=True,
        task_prefixes=(),
        description="回答默认语言",
    ),
    MemoryKeySpec(
        key="copilot.response.style",
        memory_type=MemoryType.WORKFLOW_PREFERENCE,
        aliases=("answer.style", "response.style"),
        auto_save=True,
        task_prefixes=(),
        description="回答风格或详细程度",
    ),
    MemoryKeySpec(
        key="inventory.default_warehouse",
        memory_type=MemoryType.BUSINESS_PREFERENCE,
        aliases=("warehouse.default", "inventory.warehouse"),
        auto_save=False,
        task_prefixes=("inventory", "warehouse"),
        description="默认仓库；推断结果只能作为候选",
    ),
    MemoryKeySpec(
        key="sales.default_period",
        memory_type=MemoryType.BUSINESS_PREFERENCE,
        aliases=("sales.period", "analytics.sales.period"),
        auto_save=False,
        task_prefixes=("sales", "analytics.sales"),
        description="销售分析默认时间范围",
    ),
    MemoryKeySpec(
        key="after_sale.default_window",
        memory_type=MemoryType.WORKFLOW_PREFERENCE,
        aliases=("after_sale.window", "after_sale.period"),
        auto_save=False,
        task_prefixes=("after_sale",),
        description="售后分析默认时间窗口",
    ),
    MemoryKeySpec(
        key="user.profile.role",
        memory_type=MemoryType.USER_PROFILE,
        aliases=("user.role", "profile.role"),
        auto_save=True,
        task_prefixes=(),
        description="用户工作角色或岗位",
    ),
    MemoryKeySpec(
        key="user.profile.department",
        memory_type=MemoryType.USER_PROFILE,
        aliases=("user.department", "profile.department"),
        auto_save=True,
        task_prefixes=(),
        description="用户所属部门",
    ),
    MemoryKeySpec(
        key="user.constraint.must_confirm_write",
        memory_type=MemoryType.USER_CONSTRAINT,
        aliases=("constraint.write_confirm", "user.confirm_write"),
        auto_save=True,
        task_prefixes=(),
        description="写操作必须再次确认等长期约束",
    ),
)

_SPEC_BY_KEY = {item.key: item for item in MEMORY_KEY_SPECS}
_ALIAS_TO_KEY = {
    alias: spec.key for spec in MEMORY_KEY_SPECS for alias in (spec.key, *spec.aliases)
}

ALLOWED_MEMORY_KEYS: frozenset[str] = frozenset(_SPEC_BY_KEY)


def get_spec(memory_key: str) -> MemoryKeySpec | None:
    return _SPEC_BY_KEY.get(memory_key)


def canonical_memory_key(raw: str | None) -> str | None:
    """把模型或用户给出的 Key 映射到目录。无法映射则拒绝，避免无限 Key。"""
    if not raw:
        return None
    normalized = ".".join(part for part in raw.strip().lower().replace("-", "_").split(".") if part)
    if not normalized:
        return None
    mapped = _ALIAS_TO_KEY.get(normalized)
    if mapped:
        return mapped
    return None
