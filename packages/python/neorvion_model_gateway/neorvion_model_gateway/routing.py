"""确定性规则路由。不再调用 LLM 选择 LLM。Embedding 禁止不兼容切换。"""

from __future__ import annotations

from neorvion_model_gateway.errors import CapabilityError, EmbeddingIncompatibleError, ExperimentMismatchError
from neorvion_model_gateway.types import (
    GatewaySnapshot,
    ModelRecord,
    ModelRequest,
    RoutingDecision,
    RoutingPolicy,
)


def _match_policy(request: ModelRequest, policy: RoutingPolicy) -> bool:
    if not policy.enabled:
        return False
    if policy.model_type != request.model_type:
        return False
    if policy.alias != request.alias and policy.alias != f"{request.source_service}.{request.alias}":
        if policy.alias != request.alias:
            return False
    if policy.source_services and request.source_service not in policy.source_services:
        return False
    if policy.tenant_ids and request.tenant_id is not None and request.tenant_id not in policy.tenant_ids:
        return False
    return True


def _has_capabilities(model: ModelRecord, required: tuple[str, ...]) -> bool:
    have = set(model.capabilities)
    if model.stream:
        have.add("stream")
    if model.function_calling:
        have.add("tools")
    if model.multimodal:
        have.add("vision")
    if model.model_type == "EMBEDDING":
        have.add("embedding")
    if model.model_type == "RERANK":
        have.add("rerank")
    if model.model_type == "IMAGE":
        have.add("image")
    return set(required).issubset(have)


def _compatible_embedding(current: ModelRecord, candidate: ModelRecord) -> bool:
    if current.model_type != "EMBEDDING" or candidate.model_type != "EMBEDDING":
        return False
    if current.model_key == candidate.model_key:
        return True
    if current.embedding_dimensions and candidate.embedding_dimensions:
        if current.embedding_dimensions != candidate.embedding_dimensions:
            return False
    if current.embedding_index_version and candidate.embedding_index_version:
        if current.embedding_index_version != candidate.embedding_index_version:
            return False
    return (
        current.provider_model_id == candidate.provider_model_id
        and current.embedding_dimensions == candidate.embedding_dimensions
        and current.embedding_index_version == candidate.embedding_index_version
    )


def select_route(request: ModelRequest, snapshot: GatewaySnapshot) -> RoutingDecision:
    policies = sorted(
        (item for item in snapshot.policies if _match_policy(request, item)),
        key=lambda item: item.priority,
    )
    pinned = request.requested_model
    if pinned:
        model = snapshot.model(pinned)
        if model is None:
            if request.strict_experiment:
                raise ExperimentMismatchError(data={"requested_model": pinned, "reason": "not_registered"})
            return RoutingDecision(
                requested_model=pinned,
                selected_model=pinned,
                policy_version=None,
                reason="PINNED_UNREGISTERED",
                governed=False,
                candidates=(pinned,),
            )
        if not _has_capabilities(model, request.required_capabilities):
            raise CapabilityError(data={"model_key": model.model_key, "required": list(request.required_capabilities)})
        policy = policies[0] if policies else None
        return RoutingDecision(
            requested_model=pinned,
            selected_model=model.model_key,
            policy_version=policy.version if policy else None,
            reason="PINNED" if not request.strict_experiment else "EXPERIMENT_PINNED",
            governed=True,
            candidates=(model.model_key,),
            fallback_reason=None,
        )

    if not policies:
        return RoutingDecision(
            requested_model=None,
            selected_model=None,
            policy_version=None,
            reason="NO_POLICY",
            governed=False,
            candidates=(),
        )

    policy = policies[0]
    candidates: list[str] = []
    if policy.primary_model_key:
        candidates.append(policy.primary_model_key)
    candidates.extend(key for key in policy.fallback_model_keys if key not in candidates)
    if policy.allowed_model_keys:
        allowed = set(policy.allowed_model_keys)
        candidates = [key for key in candidates if key in allowed] or list(policy.allowed_model_keys)

    usable: list[str] = []
    primary: ModelRecord | None = None
    for key in candidates:
        model = snapshot.model(key)
        if model is None or not model.enabled:
            continue
        if model.health_state in {"UNHEALTHY"}:
            continue
        if not _has_capabilities(model, tuple(request.required_capabilities) + tuple(policy.required_capabilities)):
            continue
        if primary is None:
            primary = model
        elif request.model_type == "EMBEDDING" and not _compatible_embedding(primary, model):
            continue
        usable.append(model.model_key)

    if not usable:
        if request.strict_experiment:
            raise ExperimentMismatchError(data={"alias": request.alias, "reason": "no_healthy_model"})
        return RoutingDecision(
            requested_model=None,
            selected_model=None,
            policy_version=policy.version,
            reason="NO_HEALTHY_CANDIDATE",
            governed=True,
            candidates=tuple(candidates),
        )
    return RoutingDecision(
        requested_model=None,
        selected_model=usable[0],
        policy_version=policy.version,
        reason="PRIORITY_RULE",
        governed=True,
        candidates=tuple(usable),
    )


def next_fallback(
    request: ModelRequest,
    decision: RoutingDecision,
    failed_model: str,
    snapshot: GatewaySnapshot,
    *,
    streamed_output: bool,
) -> RoutingDecision:
    if streamed_output:
        return RoutingDecision(
            requested_model=decision.requested_model,
            selected_model=failed_model,
            policy_version=decision.policy_version,
            reason=decision.reason,
            governed=decision.governed,
            candidates=decision.candidates,
            fallback_reason="STREAM_ALREADY_STARTED",
        )
    if request.strict_experiment or not request.allow_fallback:
        raise ExperimentMismatchError(
            data={"requested_model": failed_model, "reason": "fallback_forbidden"}
        )
    remaining = [key for key in decision.candidates if key != failed_model]
    if request.model_type == "EMBEDDING":
        current = snapshot.model(failed_model)
        filtered: list[str] = []
        for key in remaining:
            candidate = snapshot.model(key)
            if current is None or candidate is None:
                continue
            if _compatible_embedding(current, candidate):
                filtered.append(key)
        remaining = filtered
        if not remaining:
            raise EmbeddingIncompatibleError(data={"failed_model": failed_model})
    if not remaining:
        return RoutingDecision(
            requested_model=decision.requested_model,
            selected_model=None,
            policy_version=decision.policy_version,
            reason=decision.reason,
            governed=decision.governed,
            candidates=decision.candidates,
            fallback_reason="NO_FALLBACK",
        )
    return RoutingDecision(
        requested_model=decision.requested_model,
        selected_model=remaining[0],
        policy_version=decision.policy_version,
        reason=decision.reason,
        governed=decision.governed,
        candidates=tuple(remaining),
        fallback_reason="PRIMARY_FAILED",
    )
