"""模型网关数据面。不识别意图、不拼 Prompt、不转发 SSE 到 Platform。"""

from __future__ import annotations

import time
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable
from dataclasses import asdict, is_dataclass
from decimal import Decimal
from typing import Any

from neorvion_model_gateway.circuit import MemoryCircuitStore
from neorvion_model_gateway.cost import estimate_ceiling, settle_cost
from neorvion_model_gateway.errors import (
    BudgetExceededError,
    CapabilityError,
    CircuitOpenError,
    ControlPlaneError,
    GatewayError,
    PricingRequiredError,
)
from neorvion_model_gateway.limiter import MemoryLimiter, enforce_limits
from neorvion_model_gateway.retry import RetryPolicy, classify, error_payload
from neorvion_model_gateway.routing import next_fallback, select_route
from neorvion_model_gateway.types import (
    AttemptRecord,
    ControlPlane,
    CostBreakdown,
    GatewaySnapshot,
    InvokeResult,
    ModelRecord,
    ModelRequest,
    NormalizedUsage,
    Reservation,
    RoutingDecision,
    StreamChunk,
)
from neorvion_model_gateway.usage import normalize_usage

StreamFactory = Callable[[ModelRecord], AsyncIterator[StreamChunk]]
ExecuteFactory = Callable[[ModelRecord], Awaitable[InvokeResult]]


class ModelGateway:
    def __init__(
        self,
        control_plane: ControlPlane,
        *,
        limiter: MemoryLimiter | None = None,
        circuit: MemoryCircuitStore | None = None,
        retry: RetryPolicy | None = None,
        failure_threshold: int = 5,
        cooldown_seconds: float = 30.0,
        source_service: str = "unknown",
    ) -> None:
        self.control = control_plane
        self.limiter = limiter or MemoryLimiter()
        self.circuit = circuit or MemoryCircuitStore()
        self.retry = retry or RetryPolicy(max_attempts=2)
        self.failure_threshold = failure_threshold
        self.cooldown_seconds = cooldown_seconds
        self.source_service = source_service

    async def stream(
        self,
        request: ModelRequest,
        factory: StreamFactory,
        *,
        local_model: ModelRecord | None = None,
    ) -> AsyncIterator[StreamChunk]:
        snapshot = await self._snapshot(request)
        decision = self._route(request, snapshot, local_model)
        reservation = await self._reserve(request, snapshot, decision)
        produced = False
        last_error: BaseException | None = None
        attempt_no = 0
        selected = decision.selected_model
        while selected:
            model = snapshot.model(selected) or local_model
            if model is None:
                break
            attempt_no += 1
            attempt_id = uuid.uuid4().hex
            started = time.monotonic()
            usage: NormalizedUsage | None = None
            uncertain = False
            try:
                await self._before_call(request, model)
                async for chunk in self._stream_model(model, factory, produced_flag=lambda: produced):
                    if chunk.text:
                        produced = True
                    if chunk.usage is not None:
                        usage = chunk.usage
                    if chunk.finished or chunk.text:
                        extra = dict(chunk.extra)
                        extra.update(self._route_meta(decision, model, attempt_no))
                        yield StreamChunk(
                            text=chunk.text,
                            usage=chunk.usage,
                            finished=chunk.finished,
                            extra=extra,
                        )
                await self.circuit.on_success(self._cb_key(model))
                await self._finish_attempt(
                    request,
                    decision,
                    model,
                    attempt_id,
                    attempt_no,
                    started,
                    usage,
                    status="SUCCEEDED",
                    reservation=reservation,
                    last=True,
                )
                return
            except Exception as exc:
                last_error = exc
                retryable = classify(exc).retryable
                if isinstance(exc, (TimeoutError, ConnectionError)) and produced:
                    uncertain = True
                await self.circuit.on_failure(
                    self._cb_key(model),
                    threshold=self.failure_threshold,
                    cooldown_seconds=self.cooldown_seconds,
                )
                await self._finish_attempt(
                    request,
                    decision,
                    model,
                    attempt_id,
                    attempt_no,
                    started,
                    usage,
                    status="UNCERTAIN" if uncertain else "FAILED",
                    reservation=reservation,
                    last=False,
                    error=exc,
                    uncertain=uncertain,
                )
                if produced:
                    await self._settle(
                        request,
                        reservation,
                        usage,
                        snapshot,
                        decision,
                        uncertain=True,
                        status="UNCERTAIN",
                    )
                    raise
                if retryable and attempt_no <= self.retry.max_attempts:
                    selected = model.model_key
                    continue
                try:
                    decision = next_fallback(
                        request, decision, model.model_key, snapshot, streamed_output=produced
                    )
                except GatewayError:
                    await self._settle(
                        request, reservation, usage, snapshot, decision, uncertain=uncertain, status="FAILED"
                    )
                    raise
                selected = decision.selected_model
                if not selected:
                    break
        await self._settle(
            request, reservation, None, snapshot, decision, uncertain=False, status="FAILED"
        )
        if last_error:
            raise last_error
        raise GatewayError("没有可用模型", code=50392, status_code=503)

    async def execute(
        self,
        request: ModelRequest,
        factory: ExecuteFactory,
        *,
        local_model: ModelRecord | None = None,
    ) -> InvokeResult:
        snapshot = await self._snapshot(request)
        decision = self._route(request, snapshot, local_model)
        reservation = await self._reserve(request, snapshot, decision)
        last_error: BaseException | None = None
        attempt_no = 0
        selected = decision.selected_model
        while selected:
            model = snapshot.model(selected) or local_model
            if model is None:
                break
            attempt_no += 1
            attempt_id = uuid.uuid4().hex
            started = time.monotonic()
            try:
                await self._before_call(request, model)

                async def _once() -> InvokeResult:
                    return await factory(model)

                result = await self.retry.run(_once)
                usage = result.usage
                await self.circuit.on_success(self._cb_key(model))
                await self._finish_attempt(
                    request,
                    decision,
                    model,
                    attempt_id,
                    attempt_no,
                    started,
                    usage,
                    status="SUCCEEDED",
                    reservation=reservation,
                    last=True,
                )
                extra = dict(result.extra)
                extra.update(self._route_meta(decision, model, attempt_no))
                return InvokeResult(
                    usage=usage,
                    extra=extra,
                    actual_model=result.actual_model or model.provider_model_id,
                )
            except Exception as exc:
                last_error = exc
                uncertain = isinstance(exc, (TimeoutError, ConnectionError))
                await self.circuit.on_failure(
                    self._cb_key(model),
                    threshold=self.failure_threshold,
                    cooldown_seconds=self.cooldown_seconds,
                )
                await self._finish_attempt(
                    request,
                    decision,
                    model,
                    attempt_id,
                    attempt_no,
                    started,
                    None,
                    status="UNCERTAIN" if uncertain else "FAILED",
                    reservation=reservation,
                    last=False,
                    error=exc,
                    uncertain=uncertain,
                )
                try:
                    decision = next_fallback(
                        request, decision, model.model_key, snapshot, streamed_output=False
                    )
                except GatewayError:
                    await self._settle(
                        request,
                        reservation,
                        None,
                        snapshot,
                        decision,
                        uncertain=uncertain,
                        status="UNCERTAIN" if uncertain else "FAILED",
                    )
                    raise
                selected = decision.selected_model
        await self._settle(request, reservation, None, snapshot, decision, status="FAILED")
        if last_error:
            raise last_error
        raise GatewayError("没有可用模型", code=50392, status_code=503)

    async def _stream_model(
        self,
        model: ModelRecord,
        factory: StreamFactory,
        *,
        produced_flag: Callable[[], bool],
    ) -> AsyncIterator[StreamChunk]:
        del produced_flag
        async for chunk in factory(model):
            yield chunk

    def _route(
        self, request: ModelRequest, snapshot: GatewaySnapshot, local_model: ModelRecord | None
    ) -> RoutingDecision:
        decision = select_route(request, snapshot)
        if decision.selected_model:
            return decision
        if local_model is None:
            if request.hard_budget:
                raise CapabilityError(data={"reason": decision.reason})
            raise GatewayError("没有可用模型", code=50392, status_code=503)
        if not snapshot.allow_ungoverned and request.hard_budget:
            raise CapabilityError(data={"reason": "ungoverned_forbidden"})
        return RoutingDecision(
            requested_model=request.requested_model,
            selected_model=local_model.model_key,
            policy_version=None,
            reason="LOCAL_SETTINGS",
            governed=False,
            candidates=(local_model.model_key,),
        )

    async def _snapshot(self, request: ModelRequest) -> GatewaySnapshot:
        try:
            return await self.control.snapshot()
        except ControlPlaneError:
            if request.hard_budget:
                raise
            return GatewaySnapshot(version="unavailable", allow_ungoverned=True)

    async def _reserve(
        self,
        request: ModelRequest,
        snapshot: GatewaySnapshot,
        decision: RoutingDecision,
    ) -> Reservation | None:
        if not request.hard_budget and not decision.governed:
            return None
        model = snapshot.model(decision.selected_model)
        pricing = snapshot.pricing_for(model.model_key, model.pricing_version) if model else None
        usage = NormalizedUsage(
            input_tokens=request.estimated_input_tokens,
            output_tokens=request.max_output_tokens,
            usage_source="ESTIMATED" if request.estimated_input_tokens is not None else "UNKNOWN",
        )
        ceiling = estimate_ceiling(usage, pricing, max_output_tokens=request.max_output_tokens)
        if request.hard_budget and ceiling.amount is None:
            raise PricingRequiredError(data={"model_key": decision.selected_model})
        if ceiling.amount is None:
            return None
        payload = {
            "call_id": request.call_id or uuid.uuid4().hex,
            "reservation_id": f"rsv-{request.call_id or uuid.uuid4().hex}",
            "tenant_id": request.tenant_id,
            "user_id": request.user_id,
            "source_service": request.source_service,
            "scene": request.scene or request.alias,
            "run_id": request.run_id,
            "model_key": decision.selected_model,
            "estimated_amount": str(ceiling.amount),
            "currency": ceiling.currency,
            "pricing_version": ceiling.pricing_version,
            "hard": request.hard_budget,
        }
        try:
            return await self.control.reserve(payload)
        except BudgetExceededError:
            raise
        except ControlPlaneError:
            if request.hard_budget:
                raise
            return None

    async def _before_call(self, request: ModelRequest, model: ModelRecord) -> None:
        state, _failures = await self.circuit.state(self._cb_key(model))
        if state == "OPEN" and not self.circuit.allow(self._cb_key(model), cooldown_seconds=self.cooldown_seconds):
            raise CircuitOpenError(data={"model_key": model.model_key})
        held = await enforce_limits(
            self.limiter,
            provider=model.provider_key,
            model=model.model_key,
            tenant_id=request.tenant_id,
            rpm=model.rpm,
            tpm=model.tpm,
            tpm_amount=int(request.estimated_input_tokens or 0) + int(request.max_output_tokens or 0),
            model_concurrency=model.max_concurrency,
            tenant_concurrency=None,
            hard=request.hard_budget,
        )
        _ = held

    async def _finish_attempt(
        self,
        request: ModelRequest,
        decision: RoutingDecision,
        model: ModelRecord,
        attempt_id: str,
        attempt_no: int,
        started: float,
        usage: NormalizedUsage | None,
        *,
        status: str,
        reservation: Reservation | None,
        last: bool,
        error: BaseException | None = None,
        uncertain: bool = False,
    ) -> None:
        duration_ms = round((time.monotonic() - started) * 1000)
        payload = {
            "attempt_id": attempt_id,
            "call_id": request.call_id or attempt_id,
            "attempt_no": attempt_no,
            "tenant_id": request.tenant_id,
            "user_id": request.user_id,
            "source_service": request.source_service,
            "business_purpose": request.business_purpose or request.alias,
            "request_id": request.request_id,
            "trace_id": request.trace_id,
            "run_id": request.run_id,
            "provider": model.provider_key,
            "requested_model": decision.requested_model or request.requested_model,
            "selected_model": decision.selected_model,
            "actual_model": model.provider_model_id,
            "status": status,
            "duration_ms": duration_ms,
            "usage": asdict(usage) if usage and is_dataclass(usage) else None,
            "error": error_payload(error) if error else None,
            "routing_policy_version": decision.policy_version,
            "routing_reason": decision.reason,
            "fallback_reason": decision.fallback_reason,
            "reservation_id": reservation.reservation_id if reservation else None,
            "uncertain": uncertain,
            "governed": decision.governed,
        }
        await self.control.report_attempt(payload)
        if last and reservation is not None:
            snapshot = await self._snapshot(request)
            await self._settle(
                request,
                reservation,
                usage,
                snapshot,
                decision,
                uncertain=uncertain,
                status="SETTLED" if status == "SUCCEEDED" else status,
            )

    async def _settle(
        self,
        request: ModelRequest,
        reservation: Reservation | None,
        usage: NormalizedUsage | None,
        snapshot: GatewaySnapshot,
        decision: RoutingDecision,
        *,
        uncertain: bool = False,
        status: str = "SETTLED",
    ) -> None:
        if reservation is None:
            return
        model = snapshot.model(decision.selected_model)
        pricing = snapshot.pricing_for(model.model_key, model.pricing_version) if model else None
        cost = settle_cost(usage or NormalizedUsage(), pricing) if usage else CostBreakdown(
            amount=None,
            currency=reservation.currency,
            cost_source="UNKNOWN",
            pricing_version=pricing.pricing_version if pricing else None,
            usage_source="UNKNOWN",
            uncertain=True,
            note="调用结束但无用量",
        )
        if uncertain and cost.amount is None:
            settle_status = "UNCERTAIN"
            settled_amount = str(reservation.estimated_amount)
            released = "0"
        elif cost.amount is None:
            settle_status = "UNCERTAIN" if status != "SETTLED" else "RELEASED"
            settled_amount = None
            released = str(reservation.estimated_amount)
        else:
            settle_status = "SETTLED"
            settled_amount = str(cost.amount)
            leftover = reservation.estimated_amount - cost.amount
            released = str(leftover if leftover > 0 else Decimal("0"))
        try:
            await self.control.settle(
                {
                    "reservation_id": reservation.reservation_id,
                    "call_id": reservation.call_id,
                    "settled_amount": settled_amount,
                    "released_amount": released,
                    "currency": cost.currency or reservation.currency,
                    "status": settle_status,
                    "cost_source": cost.cost_source,
                    "pricing_version": cost.pricing_version,
                    "usage_source": cost.usage_source,
                    "uncertain": uncertain or cost.uncertain,
                    "usage": asdict(usage) if usage and is_dataclass(usage) else None,
                }
            )
        except ControlPlaneError:
            if request.hard_budget:
                raise

    def _cb_key(self, model: ModelRecord) -> str:
        return f"{model.provider_key}:{model.model_key}"

    def _route_meta(self, decision: RoutingDecision, model: ModelRecord, attempt_no: int) -> dict[str, Any]:
        return {
            "requested_model": decision.requested_model,
            "selected_model": decision.selected_model,
            "actual_model": model.provider_model_id,
            "routing_policy_version": decision.policy_version,
            "routing_reason": decision.reason,
            "fallback_reason": decision.fallback_reason,
            "governed": decision.governed,
            "attempt_no": attempt_no,
        }


def attempt_from_payload(payload: dict[str, Any]) -> AttemptRecord:
    usage_raw = payload.get("usage")
    usage = None
    if isinstance(usage_raw, dict):
        usage = normalize_usage(usage_raw, default_source=usage_raw.get("usage_source") or "UNKNOWN")
    return AttemptRecord(
        attempt_id=str(payload.get("attempt_id") or ""),
        call_id=str(payload.get("call_id") or ""),
        attempt_no=int(payload.get("attempt_no") or 1),
        provider=str(payload.get("provider") or ""),
        requested_model=payload.get("requested_model"),
        selected_model=payload.get("selected_model"),
        actual_model=payload.get("actual_model"),
        status=payload.get("status") or "FAILED",
        duration_ms=payload.get("duration_ms"),
        usage=usage,
        error_code=(payload.get("error") or {}).get("code") if isinstance(payload.get("error"), dict) else None,
        error_message=(payload.get("error") or {}).get("message") if isinstance(payload.get("error"), dict) else None,
        fallback_reason=payload.get("fallback_reason"),
        routing_reason=payload.get("routing_reason"),
        routing_policy_version=payload.get("routing_policy_version"),
        uncertain=bool(payload.get("uncertain")),
    )
