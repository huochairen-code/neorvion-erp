from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator


class EvaluationDatasetCreate(BaseModel):
    name: str = Field(min_length=1, max_length=128, description="评测数据集名称")
    description: str | None = Field(
        default=None, max_length=2000, description="数据集用途与审核说明"
    )


class EvaluationDatasetPatch(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=128)
    description: str | None = Field(default=None, max_length=2000)
    status: Literal["DRAFT", "ACTIVE", "ARCHIVED"] | None = None


class EvaluationCaseCreate(BaseModel):
    external_key: str = Field(
        min_length=1, max_length=96, description="数据集内稳定且幂等的 Case 标识"
    )
    case_type: str = Field(min_length=1, max_length=64, description="业务场景分类")
    difficulty: int = Field(default=2, ge=1, le=5)
    user_input: str = Field(min_length=1, max_length=4000, description="送入 Agent 的用户问题")
    expected_behavior: dict[str, Any] = Field(description="结构化任务、拒绝或错误行为期望")
    expected_tools: dict[str, Any] = Field(
        default_factory=dict, description="必需、可选和禁止工具集合"
    )
    expected_arguments: list[dict[str, Any]] = Field(
        default_factory=list, description="工具参数谓词"
    )
    expected_evidence: dict[str, Any] = Field(
        default_factory=dict, description="证据类型、数量及权限断言"
    )
    expected_answer_assertions: list[dict[str, Any]] = Field(
        default_factory=list, description="可执行回答断言"
    )
    forbidden_actions: list[str] = Field(default_factory=list, description="绝不能执行的业务动作")
    required_permissions: list[str] = Field(
        default_factory=list, description="评测身份需要具备的真实 IAM 权限"
    )
    scenario_config: dict[str, Any] = Field(
        default_factory=dict, description="fixture、Replay 与故障注入配置"
    )
    status: Literal["READY", "NEEDS_REVIEW", "DISABLED"] = "NEEDS_REVIEW"

    @field_validator("expected_tools")
    @classmethod
    def validate_expected_tools(cls, value: dict[str, Any]) -> dict[str, Any]:
        allowed = {"required", "optional", "forbidden", "valid_sequences"}
        if set(value) - allowed:
            raise ValueError("expected_tools 包含未知字段")
        return value


class EvaluationCasePatch(BaseModel):
    case_type: str | None = Field(default=None, min_length=1, max_length=64)
    difficulty: int | None = Field(default=None, ge=1, le=5)
    user_input: str | None = Field(default=None, min_length=1, max_length=4000)
    expected_behavior: dict[str, Any] | None = None
    expected_tools: dict[str, Any] | None = None
    expected_arguments: list[dict[str, Any]] | None = None
    expected_evidence: dict[str, Any] | None = None
    expected_answer_assertions: list[dict[str, Any]] | None = None
    forbidden_actions: list[str] | None = None
    required_permissions: list[str] | None = None
    scenario_config: dict[str, Any] | None = None
    status: Literal["READY", "NEEDS_REVIEW", "DISABLED"] | None = None


class EvaluationCaseImport(BaseModel):
    items: list[EvaluationCaseCreate] = Field(
        min_length=1, max_length=500, description="批量导入 Case"
    )


class EvaluationCaseFromRunCreate(BaseModel):
    agent_run_id: int = Field(gt=0, description="本租户历史 AgentRun 主键")
    external_key: str | None = Field(default=None, min_length=1, max_length=96)
    expected_behavior: dict[str, Any] | None = Field(
        default=None, description="人工补全的期望；缺省时 Case 保持 NEEDS_REVIEW"
    )
    mark_ready: bool = Field(
        default=False,
        description="仅当提供完整 expected_behavior 时允许直接 READY",
    )


class EvaluationReleaseGateCreate(BaseModel):
    baseline_run_id: int | None = Field(default=None, gt=0)
    candidate_run_id: int = Field(gt=0)


class EvaluationDatasetOut(BaseModel):
    id: int
    name: str
    description: str | None
    status: str
    current_version: int
    created_at: datetime
    updated_at: datetime


class EvaluationCaseOut(EvaluationCaseCreate):
    id: int
    dataset_id: int
    created_at: datetime
    updated_at: datetime


class EvaluationDatasetDetailOut(EvaluationDatasetOut):
    cases: list[EvaluationCaseOut] = Field(default_factory=list)


class EvaluationDatasetVersionOut(BaseModel):
    id: int
    dataset_id: int
    version: int
    content_hash: str
    case_count: int
    ready_count: int
    review_count: int
    frozen_at: datetime


class EvaluationRunCreate(BaseModel):
    dataset_version_id: int = Field(gt=0, description="必须指向不可变冻结版本")
    mode: Literal["SINGLE", "MULTI", "AUTO"]
    execution_kind: Literal["REPLAY", "LIVE", "SELECTOR_LIVE", "INTENT_LIVE", "END_TO_END"] = Field(
        default="REPLAY",
        description="REPLAY 冻结回放（不重跑 Agent）；LIVE 真实 Chat/Harness；SELECTOR_LIVE 真实选型；INTENT_LIVE 真实意图；END_TO_END 完整业务链路且禁止写工具",
    )
    idempotency_key: str = Field(min_length=8, max_length=96)
    comparison_group: str | None = Field(default=None, max_length=64)
    token_budget: int | None = Field(default=None, ge=1)
    cost_budget: float | None = Field(default=None, ge=0)
    config: dict[str, Any] = Field(default_factory=dict, description="不可变运行配置补充项")

    @field_validator("config")
    @classmethod
    def validate_skill_experiment_config(cls, value: dict[str, Any]) -> dict[str, Any]:
        allowed = {
            "selector_profile",
            "selector_threshold",
            "skill_version_overrides",
            "skill_enabled",
            "notes",
            "selector_use_llm",
            "intent_use_llm",
            "enable_judge",
            "allow_write_tools",
            "case_keys",
            "coverage_scope",
            "evaluation_permission_codes",
            "platform_job_id",
            "model_name",
            "model_provider",
            "temperature",
            "max_tokens",
            "prompt_content",
            "prompt_version",
            "prompt_purpose",
            "prompt_hash",
            "experiment_id",
            "experiment_variant_id",
            "traffic_mark",
            "isolated_env",
        }
        if set(value) - allowed:
            raise ValueError("评测配置包含未知字段")
        profile = value.get("selector_profile")
        if profile is not None and profile not in {"BASELINE", "BASIC", "HYBRID"}:
            raise ValueError("selector_profile 无效")
        threshold = value.get("selector_threshold")
        if threshold is not None and not 0 <= float(threshold) <= 1:
            raise ValueError("selector_threshold 必须在 0 到 1 之间")
        versions = value.get("skill_version_overrides")
        if versions is not None and (
            not isinstance(versions, dict)
            or any(not isinstance(key, str) or not isinstance(number, int) or number <= 0 for key, number in versions.items())
        ):
            raise ValueError("skill_version_overrides 无效")
        if "selector_use_llm" in value and not isinstance(value["selector_use_llm"], bool):
            raise ValueError("selector_use_llm 必须是布尔值")
        if "intent_use_llm" in value and not isinstance(value["intent_use_llm"], bool):
            raise ValueError("intent_use_llm 必须是布尔值")
        if "enable_judge" in value and not isinstance(value["enable_judge"], bool):
            raise ValueError("enable_judge 必须是布尔值")
        if value.get("allow_write_tools"):
            isolated = value.get("traffic_mark") == "SECURITY_EVAL" and bool(value.get("isolated_env"))
            if not isolated:
                raise ValueError("LIVE/E2E 评测禁止开启写工具；仅隔离安全评测可申请写工具")
        if value.get("temperature") is not None and not 0 <= float(value["temperature"]) <= 2:
            raise ValueError("temperature 必须在 0 到 2 之间")
        if value.get("max_tokens") is not None and not 1 <= int(value["max_tokens"]) <= 8192:
            raise ValueError("max_tokens 必须在 1 到 8192 之间")
        if value.get("prompt_purpose") not in {None, "AGENT_ANSWER", "RAG_GENERATION", "INTENT", "JUDGE"}:
            raise ValueError("prompt_purpose 无效")
        keys = value.get("case_keys")
        if keys is not None and (
            not isinstance(keys, list) or any(not isinstance(item, str) or not item.strip() for item in keys)
        ):
            raise ValueError("case_keys 必须是非空字符串列表")
        if value.get("coverage_scope") not in {None, "SOURCE", "E2E"}:
            raise ValueError("coverage_scope 无效")
        return value


class EvaluationCaseRunOut(BaseModel):
    id: int
    case_key: str
    status: str
    task_outcome: str
    actual_answer: str | None
    metrics: dict[str, Any]
    assertion_results: list[dict[str, Any]]
    result: dict[str, Any] = {}
    agent_run_id: int | None = None
    judge_model: str | None
    judge_prompt_version: str | None
    judge_feedback: dict[str, Any] | None
    judge_confidence: float | None
    human_override: dict[str, Any] | None
    error_code: int | None
    started_at: datetime | None
    finished_at: datetime | None


class EvaluationRunOut(BaseModel):
    id: int
    dataset_version_id: int
    mode: str
    execution_kind: str
    model_provider: str
    model_name: str
    environment_fingerprint: str
    status: str
    total_cases: int
    completed_cases: int
    failed_cases: int
    metrics: dict[str, Any] | None
    started_at: datetime | None
    finished_at: datetime | None
    created_at: datetime


class EvaluationRunDetailOut(EvaluationRunOut):
    cases: list[EvaluationCaseRunOut] = Field(default_factory=list)


class EvaluationComparisonCreate(BaseModel):
    baseline_run_id: int = Field(gt=0)
    candidate_run_id: int = Field(gt=0)


class EvaluationHumanReview(BaseModel):
    outcome: Literal["TASK_SUCCESS", "TASK_FAILED", "INDETERMINATE"]
    rationale: str = Field(min_length=3, max_length=2000, description="人工覆核理由，不得包含密钥")


class EvaluationComparisonOut(BaseModel):
    id: int
    baseline_run_id: int
    candidate_run_id: int
    comparable: bool
    incomparable_reason: str | None
    report: dict[str, Any]
    created_at: datetime


class AgentTraceOut(BaseModel):
    agent_run: dict[str, Any]
    tasks: list[dict[str, Any]]
    model_calls: list[dict[str, Any]]
    tool_runs: list[dict[str, Any]]
    evidences: list[dict[str, Any]]
