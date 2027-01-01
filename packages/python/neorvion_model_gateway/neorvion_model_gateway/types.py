from __future__ import annotations

from collections.abc import AsyncIterator, Awaitable, Callable, Mapping
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any, Literal, Protocol

ModelType = Literal["CHAT", "EMBEDDING", "RERANK", "IMAGE"]
UsageSource = Literal["PROVIDER", "ESTIMATED", "UNKNOWN"]
CostSource = Literal["PRICE_TABLE", "PROVIDER_BILL", "ESTIMATED", "UNKNOWN"]
BudgetScope = Literal["PLATFORM", "TENANT", "USER", "SCENE", "EVAL", "REQUEST"]
CircuitState = Literal["CLOSED", "OPEN", "HALF_OPEN"]
AttemptStatus = Literal["SUCCEEDED", "FAILED", "CANCELLED", "UNCERTAIN"]
HealthState = Literal["UNKNOWN", "REGISTERED", "CONFIGURED", "HEALTHY", "UNHEALTHY", "VERIFIED"]

REQUIRED_CAPABILITIES = frozenset(
    {"stream", "tools", "vision", "json", "embedding", "rerank", "image"}
)


@dataclass(frozen=True, slots=True)
class ModelRequest:
    source_service: str
    model_type: ModelType
    alias: str
    tenant_id: int | None = None
    user_id: int | None = None
    scene: str | None = None
    call_id: str | None = None
    request_id: str | None = None
    trace_id: str | None = None
    run_id: str | None = None
    business_purpose: str | None = None
    requested_model: str | None = None
    required_capabilities: tuple[str, ...] = ()
    estimated_input_tokens: int | None = None
    max_output_tokens: int | None = None
    context_length: int | None = None
    allow_fallback: bool = True
    strict_experiment: bool = False
    hard_budget: bool = True
    stream: bool = True
    extra: Mapping[str, Any] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class ProviderRecord:
    provider_key: str
    display_name: str
    protocol: str
    credential_ref: str
    enabled: bool = True
    extra: Mapping[str, Any] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class ModelRecord:
    model_key: str
    provider_key: str
    display_name: str
    provider_model_id: str
    model_type: ModelType
    capabilities: tuple[str, ...] = ()
    context_window: int | None = None
    max_output_tokens: int | None = None
    stream: bool = True
    function_calling: bool = False
    multimodal: bool = False
    embedding_dimensions: int | None = None
    embedding_index_version: str | None = None
    enabled: bool = True
    health_state: HealthState = "REGISTERED"
    timeout_seconds: float | None = None
    max_concurrency: int | None = None
    rpm: int | None = None
    tpm: int | None = None
    region: str | None = None
    pricing_version: str | None = None
    config_updated_at: str | None = None


@dataclass(frozen=True, slots=True)
class PricingRecord:
    model_key: str
    pricing_version: str
    currency: str
    unit: str
    input_price: Decimal | None = None
    output_price: Decimal | None = None
    cached_input_price: Decimal | None = None
    unit_quantity: int = 1_000_000
    image_price: Decimal | None = None
    rerank_price: Decimal | None = None
    effective_from: str | None = None
    snapshot: Mapping[str, Any] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class RoutingPolicy:
    alias: str
    version: str
    model_type: ModelType
    primary_model_key: str | None
    fallback_model_keys: tuple[str, ...] = ()
    allowed_model_keys: tuple[str, ...] = ()
    tenant_ids: tuple[int, ...] = ()
    source_services: tuple[str, ...] = ()
    required_capabilities: tuple[str, ...] = ()
    max_cost: Decimal | None = None
    allow_fallback: bool = True
    priority: int = 100
    enabled: bool = True
    extra: Mapping[str, Any] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class RoutingDecision:
    requested_model: str | None
    selected_model: str | None
    policy_version: str | None
    reason: str
    governed: bool
    candidates: tuple[str, ...] = ()
    fallback_reason: str | None = None


@dataclass(frozen=True, slots=True)
class NormalizedUsage:
    input_tokens: int | None = None
    output_tokens: int | None = None
    cached_tokens: int | None = None
    reasoning_tokens: int | None = None
    embedding_tokens: int | None = None
    rerank_documents: int | None = None
    image_count: int | None = None
    usage_source: UsageSource = "UNKNOWN"
    raw: Mapping[str, Any] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class CostBreakdown:
    amount: Decimal | None
    currency: str | None
    cost_source: CostSource
    pricing_version: str | None
    usage_source: UsageSource
    uncertain: bool = False
    note: str = ""


@dataclass(frozen=True, slots=True)
class Reservation:
    reservation_id: str
    call_id: str
    estimated_amount: Decimal
    currency: str
    budget_ids: tuple[int, ...] = ()
    status: str = "PENDING"


@dataclass(frozen=True, slots=True)
class Settlement:
    reservation_id: str
    call_id: str
    settled_amount: Decimal | None
    released_amount: Decimal | None
    currency: str | None
    status: str
    cost_source: CostSource = "UNKNOWN"
    uncertain: bool = False


@dataclass(slots=True)
class AttemptRecord:
    attempt_id: str
    call_id: str
    attempt_no: int
    provider: str
    requested_model: str | None
    selected_model: str | None
    actual_model: str | None
    status: AttemptStatus
    duration_ms: int | None = None
    usage: NormalizedUsage | None = None
    cost: CostBreakdown | None = None
    error_code: int | None = None
    error_message: str | None = None
    fallback_reason: str | None = None
    routing_reason: str | None = None
    routing_policy_version: str | None = None
    uncertain: bool = False


@dataclass(slots=True)
class StreamChunk:
    text: str = ""
    usage: NormalizedUsage | None = None
    finished: bool = False
    extra: Mapping[str, Any] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class InvokeResult:
    usage: NormalizedUsage | None
    extra: Mapping[str, Any] = field(default_factory=dict)
    actual_model: str | None = None


class StreamInvoker(Protocol):
    def __call__(self, model: ModelRecord) -> AsyncIterator[StreamChunk]: ...


class ExecuteInvoker(Protocol):
    def __call__(self, model: ModelRecord) -> Awaitable[InvokeResult]: ...


class ControlPlane(Protocol):
    async def snapshot(self) -> GatewaySnapshot: ...

    async def reserve(self, payload: dict[str, Any]) -> Reservation: ...

    async def settle(self, payload: dict[str, Any]) -> Settlement: ...

    async def report_attempt(self, payload: dict[str, Any]) -> None: ...


class RateLimiter(Protocol):
    async def acquire(self, *, key: str, limit: int, window_seconds: int) -> bool: ...

    async def add(self, *, key: str, amount: int, limit: int, window_seconds: int) -> bool: ...

    async def incr_inflight(self, *, key: str, limit: int) -> bool: ...

    async def decr_inflight(self, *, key: str) -> None: ...

    async def available(self) -> bool: ...


class CircuitStore(Protocol):
    async def state(self, key: str) -> tuple[CircuitState, int]: ...

    async def on_success(self, key: str) -> CircuitState: ...

    async def on_failure(self, key: str, *, threshold: int, cooldown_seconds: float) -> CircuitState: ...


@dataclass(frozen=True, slots=True)
class GatewaySnapshot:
    version: str
    providers: tuple[ProviderRecord, ...] = ()
    models: tuple[ModelRecord, ...] = ()
    pricing: tuple[PricingRecord, ...] = ()
    policies: tuple[RoutingPolicy, ...] = ()
    redis_hard_limit_required: bool = True
    allow_ungoverned: bool = True

    def model(self, key: str | None) -> ModelRecord | None:
        if not key:
            return None
        for item in self.models:
            if item.model_key == key or item.provider_model_id == key:
                return item
        return None

    def pricing_for(self, model_key: str, version: str | None = None) -> PricingRecord | None:
        matched = [item for item in self.pricing if item.model_key == model_key]
        if version:
            for item in matched:
                if item.pricing_version == version:
                    return item
        return matched[-1] if matched else None


SelectInvoker = Callable[[ModelRecord], Awaitable[InvokeResult]]
SelectStream = Callable[[ModelRecord], AsyncIterator[StreamChunk]]
