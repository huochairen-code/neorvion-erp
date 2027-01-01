"""Neorvion Model Gateway SDK。控制面在 Platform，数据面在源服务进程内。"""

from neorvion_model_gateway.context import bind_request, current_request, reset_request, use_request
from neorvion_model_gateway.control_plane import HttpControlPlane, MemoryControlPlane, snapshot_from_payload
from neorvion_model_gateway.cost import add_same_currency, as_decimal, estimate_ceiling, settle_cost
from neorvion_model_gateway.errors import (
    BudgetExceededError,
    CapabilityError,
    CircuitOpenError,
    ControlPlaneError,
    EmbeddingIncompatibleError,
    ExperimentMismatchError,
    GatewayError,
    PricingRequiredError,
    RateLimitedError,
    RedisUnavailableError,
)
from neorvion_model_gateway.gateway import ModelGateway
from neorvion_model_gateway.limiter import MemoryLimiter, RedisLimiter
from neorvion_model_gateway.types import (
    CostBreakdown,
    GatewaySnapshot,
    InvokeResult,
    ModelRecord,
    ModelRequest,
    NormalizedUsage,
    PricingRecord,
    ProviderRecord,
    Reservation,
    RoutingDecision,
    RoutingPolicy,
    StreamChunk,
)
from neorvion_model_gateway.usage import estimate_chat_input, normalize_usage

__all__ = [
    "BudgetExceededError",
    "CapabilityError",
    "CircuitOpenError",
    "ControlPlaneError",
    "CostBreakdown",
    "EmbeddingIncompatibleError",
    "ExperimentMismatchError",
    "GatewayError",
    "GatewaySnapshot",
    "HttpControlPlane",
    "InvokeResult",
    "MemoryControlPlane",
    "MemoryLimiter",
    "ModelGateway",
    "ModelRecord",
    "ModelRequest",
    "NormalizedUsage",
    "PricingRecord",
    "PricingRequiredError",
    "ProviderRecord",
    "RateLimitedError",
    "RedisLimiter",
    "RedisUnavailableError",
    "Reservation",
    "RoutingDecision",
    "RoutingPolicy",
    "StreamChunk",
    "add_same_currency",
    "as_decimal",
    "bind_request",
    "current_request",
    "estimate_ceiling",
    "estimate_chat_input",
    "normalize_usage",
    "reset_request",
    "settle_cost",
    "snapshot_from_payload",
    "use_request",
]
