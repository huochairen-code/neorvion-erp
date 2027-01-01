from decimal import Decimal

import pytest

from neorvion_model_gateway.control_plane import MemoryControlPlane
from neorvion_model_gateway.cost import add_same_currency, estimate_ceiling, settle_cost
from neorvion_model_gateway.errors import (
    BudgetExceededError,
    EmbeddingIncompatibleError,
    ExperimentMismatchError,
    PricingRequiredError,
)
from neorvion_model_gateway.gateway import ModelGateway
from neorvion_model_gateway.retry import classify
from neorvion_model_gateway.routing import next_fallback, select_route
from neorvion_model_gateway.types import (
    GatewaySnapshot,
    InvokeResult,
    ModelRecord,
    ModelRequest,
    NormalizedUsage,
    PricingRecord,
    RoutingDecision,
    RoutingPolicy,
    StreamChunk,
)
from neorvion_model_gateway.usage import normalize_usage


def _model(key: str, *, model_type: str = "CHAT", **extra) -> ModelRecord:
    return ModelRecord(
        model_key=key,
        provider_key="openai_compat",
        display_name=key,
        provider_model_id=key,
        model_type=model_type,  # type: ignore[arg-type]
        capabilities=("stream", "tools"),
        health_state="HEALTHY",
        pricing_version="v1",
        **extra,
    )


def _pricing(key: str) -> PricingRecord:
    return PricingRecord(
        model_key=key,
        pricing_version="v1",
        currency="CNY",
        unit="token",
        input_price=Decimal("2"),
        output_price=Decimal("8"),
        unit_quantity=1_000_000,
    )


def _snapshot(*keys: str) -> GatewaySnapshot:
    models = tuple(_model(key) for key in keys)
    return GatewaySnapshot(
        version="t",
        models=models,
        pricing=tuple(_pricing(key) for key in keys),
        policies=(
            RoutingPolicy(
                alias="copilot.agent.default",
                version="1",
                model_type="CHAT",
                primary_model_key=keys[0] if keys else None,
                fallback_model_keys=tuple(keys[1:]),
                source_services=("copilot",),
                priority=10,
            ),
        ),
    )


def test_unknown_usage_not_zero() -> None:
    usage = normalize_usage({})
    assert usage.input_tokens is None
    assert usage.output_tokens is None
    assert usage.usage_source == "UNKNOWN"
    cost = settle_cost(usage, _pricing("m"))
    assert cost.amount is None
    assert cost.cost_source == "UNKNOWN"


def test_cost_uses_decimal_snapshot() -> None:
    usage = NormalizedUsage(input_tokens=1000, output_tokens=500, usage_source="PROVIDER")
    cost = estimate_ceiling(usage, _pricing("m"))
    assert cost.amount == Decimal("0.006")
    assert cost.currency == "CNY"
    assert cost.cost_source == "PRICE_TABLE"


def test_currency_must_not_mix() -> None:
    amount, currency, note = add_same_currency(
        [(Decimal("1"), "CNY"), (Decimal("2"), "USD")]
    )
    assert amount is None
    assert currency is None
    assert "跨币种" in note


def test_route_priority_and_experiment_pin() -> None:
    snap = _snapshot("deepseek-chat", "deepseek-flash")
    request = ModelRequest(source_service="copilot", model_type="CHAT", alias="copilot.agent.default")
    decision = select_route(request, snap)
    assert decision.selected_model == "deepseek-chat"
    assert decision.reason == "PRIORITY_RULE"
    pinned = ModelRequest(
        source_service="copilot",
        model_type="CHAT",
        alias="copilot.agent.default",
        requested_model="deepseek-flash",
        strict_experiment=True,
        allow_fallback=False,
    )
    assert select_route(pinned, snap).reason == "EXPERIMENT_PINNED"


def test_embedding_cannot_fallback_to_other_dimension() -> None:
    current = _model("emb-a", model_type="EMBEDDING", embedding_dimensions=1024, embedding_index_version="kb-1")
    other = _model("emb-b", model_type="EMBEDDING", embedding_dimensions=768, embedding_index_version="kb-2")
    snap = GatewaySnapshot(version="e", models=(current, other))
    decision = RoutingDecision(
        requested_model=None,
        selected_model="emb-a",
        policy_version="1",
        reason="PRIORITY_RULE",
        governed=True,
        candidates=("emb-a", "emb-b"),
    )
    request = ModelRequest(
        source_service="knowledge",
        model_type="EMBEDDING",
        alias="knowledge.rag.embedding",
        allow_fallback=True,
    )
    with pytest.raises(EmbeddingIncompatibleError):
        next_fallback(request, decision, "emb-a", snap, streamed_output=False)


def test_stream_started_blocks_model_switch() -> None:
    snap = _snapshot("a", "b")
    decision = select_route(
        ModelRequest(source_service="copilot", model_type="CHAT", alias="copilot.agent.default"),
        snap,
    )
    request = ModelRequest(source_service="copilot", model_type="CHAT", alias="copilot.agent.default")
    result = next_fallback(request, decision, decision.selected_model or "a", snap, streamed_output=True)
    assert result.fallback_reason == "STREAM_ALREADY_STARTED"


def test_strict_experiment_forbids_fallback() -> None:
    snap = _snapshot("a", "b")
    decision = select_route(
        ModelRequest(source_service="copilot", model_type="CHAT", alias="copilot.agent.default"),
        snap,
    )
    request = ModelRequest(
        source_service="copilot",
        model_type="CHAT",
        alias="copilot.agent.default",
        strict_experiment=True,
        allow_fallback=False,
    )
    with pytest.raises(ExperimentMismatchError):
        next_fallback(request, decision, decision.selected_model or "a", snap, streamed_output=False)


def test_auth_errors_are_not_retryable() -> None:
    class Err(Exception):
        code = 40160
        status_code = 502

    assert classify(Err()).retryable is False


@pytest.mark.asyncio
async def test_hard_budget_refuse_without_price() -> None:
    plane = MemoryControlPlane(GatewaySnapshot(version="empty"))
    gateway = ModelGateway(plane)
    request = ModelRequest(
        source_service="copilot",
        model_type="CHAT",
        alias="copilot.agent.default",
        call_id="c1",
        hard_budget=True,
        estimated_input_tokens=10,
        max_output_tokens=20,
    )

    async def factory(_model: ModelRecord):
        yield StreamChunk(text="x", finished=True)

    with pytest.raises(PricingRequiredError):
        async for _ in gateway.stream(request, factory, local_model=_model("local")):
            pass


@pytest.mark.asyncio
async def test_budget_exceeded_does_not_call_provider() -> None:
    snap = _snapshot("deepseek-chat")
    plane = MemoryControlPlane(snap)
    plane.balances["default"] = Decimal("0")
    gateway = ModelGateway(plane)
    called = {"n": 0}
    request = ModelRequest(
        source_service="copilot",
        model_type="CHAT",
        alias="copilot.agent.default",
        call_id="c-budget",
        hard_budget=True,
        estimated_input_tokens=1000,
        max_output_tokens=1000,
    )

    async def factory(_model: ModelRecord):
        called["n"] += 1
        yield StreamChunk(text="nope", finished=True)

    with pytest.raises(BudgetExceededError):
        async for _ in gateway.stream(request, factory):
            pass
    assert called["n"] == 0


@pytest.mark.asyncio
async def test_successful_stream_settles_and_records_attempt() -> None:
    snap = _snapshot("deepseek-chat")
    plane = MemoryControlPlane(snap)
    plane.balances["default"] = Decimal("10")
    gateway = ModelGateway(plane)
    request = ModelRequest(
        source_service="copilot",
        model_type="CHAT",
        alias="copilot.agent.default",
        call_id="c-ok",
        tenant_id=1,
        hard_budget=True,
        estimated_input_tokens=100,
        max_output_tokens=50,
    )

    async def factory(model: ModelRecord):
        yield StreamChunk(text="hello")
        yield StreamChunk(
            finished=True,
            usage=NormalizedUsage(input_tokens=10, output_tokens=4, usage_source="PROVIDER"),
            extra={"actual_model": model.provider_model_id},
        )

    texts: list[str] = []
    async for chunk in gateway.stream(request, factory):
        if chunk.text:
            texts.append(chunk.text)
    assert texts == ["hello"]
    assert plane.attempts
    assert plane.settlements
    assert plane.settlements[0]["status"] == "SETTLED"


@pytest.mark.asyncio
async def test_fallback_records_two_attempts() -> None:
    snap = _snapshot("primary", "backup")
    plane = MemoryControlPlane(snap)
    plane.balances["default"] = Decimal("10")
    gateway = ModelGateway(plane, retry=__import__("neorvion_model_gateway.retry", fromlist=["RetryPolicy"]).RetryPolicy(max_attempts=0))
    request = ModelRequest(
        source_service="copilot",
        model_type="CHAT",
        alias="copilot.agent.default",
        call_id="c-fb",
        hard_budget=True,
        estimated_input_tokens=10,
        max_output_tokens=10,
        allow_fallback=True,
    )
    seen: list[str] = []

    async def factory(model: ModelRecord):
        seen.append(model.model_key)
        if model.model_key == "primary":
            err = Exception("down")
            err.code = 50260  # type: ignore[attr-defined]
            err.status_code = 502  # type: ignore[attr-defined]
            raise err
        yield StreamChunk(
            finished=True,
            usage=NormalizedUsage(input_tokens=1, output_tokens=1, usage_source="PROVIDER"),
        )

    async for _ in gateway.stream(request, factory):
        pass
    assert seen == ["primary", "backup"]
    assert len(plane.attempts) >= 2


@pytest.mark.asyncio
async def test_execute_records_usage() -> None:
    snap = _snapshot("deepseek-chat")
    plane = MemoryControlPlane(snap)
    plane.balances["default"] = Decimal("10")
    gateway = ModelGateway(plane)
    request = ModelRequest(
        source_service="copilot",
        model_type="CHAT",
        alias="copilot.agent.default",
        call_id="c-exec",
        hard_budget=True,
        estimated_input_tokens=8,
        max_output_tokens=8,
        stream=False,
    )

    async def factory(model: ModelRecord) -> InvokeResult:
        return InvokeResult(
            usage=NormalizedUsage(embedding_tokens=12, usage_source="PROVIDER"),
            actual_model=model.provider_model_id,
        )

    result = await gateway.execute(request, factory)
    assert result.usage is not None
    assert result.usage.embedding_tokens == 12
