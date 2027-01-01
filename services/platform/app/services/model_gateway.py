"""模型治理控制面：注册、路由、快照、账本查询。不含 Provider HTTP。"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import Select, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import AppError
from app.models.model_gateway import (
    ModelBudget,
    ModelBudgetEvent,
    ModelBudgetPeriod,
    ModelBudgetReservation,
    ModelCallAttempt,
    ModelPricingVersion,
    ModelProvider,
    ModelRegistry,
    ModelRoutingPolicy,
)
from app.schemas.auth import PlatformPrincipal
from app.services.audit import AuditService
from app.services.model_budget import ModelBudgetService, remaining

DEFAULT_ALIASES = (
    ("copilot.intent", "CHAT", "copilot"),
    ("copilot.agent.default", "CHAT", "copilot"),
    ("copilot.agent.complex", "CHAT", "copilot"),
    ("copilot.evaluation.judge", "CHAT", "copilot"),
    ("copilot.image.default", "IMAGE", "copilot"),
    ("knowledge.rag.answer", "CHAT", "knowledge"),
    ("knowledge.rag.embedding", "EMBEDDING", "knowledge"),
    ("knowledge.rag.rerank", "RERANK", "knowledge"),
    ("knowledge.evaluation.judge", "CHAT", "knowledge"),
)


def _money(value: Any) -> str | None:
    if value is None:
        return None
    return str(Decimal(value))


def _row_provider(row: ModelProvider) -> dict[str, Any]:
    return {
        "id": row.id,
        "provider_key": row.provider_key,
        "display_name": row.display_name,
        "protocol": row.protocol,
        "credential_ref": row.credential_ref,
        "enabled": row.enabled,
        "extra": row.extra,
        "updated_at": row.updated_at.isoformat() if row.updated_at else None,
    }


def _row_model(row: ModelRegistry) -> dict[str, Any]:
    return {
        "id": row.id,
        "provider_key": row.provider_key,
        "model_key": row.model_key,
        "display_name": row.display_name,
        "provider_model_id": row.provider_model_id,
        "model_type": row.model_type,
        "capabilities": row.capabilities or [],
        "context_window": row.context_window,
        "max_output_tokens": row.max_output_tokens,
        "stream": row.stream,
        "function_calling": row.function_calling,
        "multimodal": row.multimodal,
        "embedding_dimensions": row.embedding_dimensions,
        "embedding_index_version": row.embedding_index_version,
        "enabled": row.enabled,
        "health_state": row.health_state,
        "health_detail": row.health_detail,
        "timeout_seconds": float(row.timeout_seconds) if row.timeout_seconds is not None else None,
        "max_concurrency": row.max_concurrency,
        "rpm": row.rpm,
        "tpm": row.tpm,
        "region": row.region,
        "pricing_version": row.pricing_version,
        "consecutive_failures": row.consecutive_failures,
        "config_updated_at": row.config_updated_at.isoformat() if row.config_updated_at else None,
        "last_health_at": row.last_health_at.isoformat() if row.last_health_at else None,
        "last_verified_at": row.last_verified_at.isoformat() if row.last_verified_at else None,
        "available": row.enabled
        and row.health_state in {"HEALTHY", "VERIFIED"}
        and bool(row.pricing_version or row.model_type),
    }


class ModelGatewayAdminService:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def bootstrap_defaults(self) -> None:
        if await self.session.scalar(select(ModelProvider.id).limit(1)):
            await self._ensure_aliases()
            return
        self.session.add(
            ModelProvider(
                provider_key="openai_compat",
                display_name="OpenAI Compatible",
                protocol="openai_compat",
                credential_ref="CHAT_API_KEY",
            )
        )
        self.session.add(
            ModelProvider(
                provider_key="dashscope",
                display_name="DashScope",
                protocol="dashscope",
                credential_ref="DASHSCOPE_API_KEY",
            )
        )
        self.session.add(
            ModelProvider(
                provider_key="mock",
                display_name="Mock",
                protocol="mock",
                credential_ref="",
                enabled=True,
            )
        )
        now = datetime.now(UTC)
        self.session.add(
            ModelRegistry(
                provider_key="openai_compat",
                model_key="deepseek-chat",
                display_name="DeepSeek Chat",
                provider_model_id="deepseek-chat",
                model_type="CHAT",
                capabilities=["stream", "tools"],
                stream=True,
                function_calling=True,
                health_state="REGISTERED",
                health_detail="仅完成注册，尚未健康检查或真实调用",
                config_updated_at=now,
            )
        )
        await self._ensure_aliases(primary="deepseek-chat")
        await self.session.flush()

    async def _ensure_aliases(self, primary: str | None = None) -> None:
        existing = set((await self.session.scalars(select(ModelRoutingPolicy.alias))).all())
        for alias, model_type, service in DEFAULT_ALIASES:
            if alias in existing:
                continue
            self.session.add(
                ModelRoutingPolicy(
                    alias=alias,
                    version="1",
                    model_type=model_type,
                    primary_model_key=primary if model_type == "CHAT" else None,
                    source_services=[service],
                    allow_fallback=model_type != "EMBEDDING",
                    extra={"seed": True},
                )
            )

    async def snapshot(self) -> dict[str, Any]:
        providers = list((await self.session.scalars(select(ModelProvider))).all())
        models = list((await self.session.scalars(select(ModelRegistry))).all())
        pricing = list((await self.session.scalars(select(ModelPricingVersion))).all())
        policies = list(
            (await self.session.scalars(select(ModelRoutingPolicy).where(ModelRoutingPolicy.enabled.is_(True)))).all()
        )
        return {
            "version": datetime.now(UTC).strftime("%Y%m%d%H%M%S"),
            "providers": [_row_provider(item) for item in providers],
            "models": [_row_model(item) for item in models],
            "pricing": [
                {
                    "model_key": item.model_key,
                    "pricing_version": item.pricing_version,
                    "currency": item.currency,
                    "unit": item.unit,
                    "input_price": _money(item.input_price),
                    "output_price": _money(item.output_price),
                    "cached_input_price": _money(item.cached_input_price),
                    "unit_quantity": item.unit_quantity,
                    "image_price": _money(item.image_price),
                    "rerank_price": _money(item.rerank_price),
                    "effective_from": item.effective_from.isoformat() if item.effective_from else None,
                    "snapshot": item.snapshot,
                }
                for item in pricing
            ],
            "policies": [
                {
                    "alias": item.alias,
                    "version": item.version,
                    "model_type": item.model_type,
                    "primary_model_key": item.primary_model_key,
                    "fallback_model_keys": item.fallback_model_keys or [],
                    "allowed_model_keys": item.allowed_model_keys or [],
                    "tenant_ids": item.tenant_ids or [],
                    "source_services": item.source_services or [],
                    "required_capabilities": item.required_capabilities or [],
                    "max_cost": _money(item.max_cost),
                    "allow_fallback": item.allow_fallback,
                    "priority": item.priority,
                    "enabled": item.enabled,
                    "extra": item.extra,
                }
                for item in policies
            ],
            "redis_hard_limit_required": True,
            "allow_ungoverned": True,
        }

    async def list_models(self) -> list[dict[str, Any]]:
        rows = list((await self.session.scalars(select(ModelRegistry).order_by(ModelRegistry.id))).all())
        return [_row_model(item) for item in rows]

    async def upsert_model(self, principal: PlatformPrincipal, payload: dict[str, Any]) -> dict[str, Any]:
        key = str(payload.get("model_key") or "").strip()
        if not key:
            raise AppError("缺少 model_key", code=40098, status_code=400)
        if payload.get("credential") or payload.get("api_key"):
            raise AppError("不允许保存明文 API Key", code=40099, status_code=400)
        row = await self.session.scalar(select(ModelRegistry).where(ModelRegistry.model_key == key))
        now = datetime.now(UTC)
        fields = {
            "provider_key": str(payload.get("provider_key") or "openai_compat"),
            "display_name": str(payload.get("display_name") or key),
            "provider_model_id": str(payload.get("provider_model_id") or key),
            "model_type": str(payload.get("model_type") or "CHAT"),
            "capabilities": payload.get("capabilities") or [],
            "context_window": payload.get("context_window"),
            "max_output_tokens": payload.get("max_output_tokens"),
            "stream": bool(payload.get("stream", True)),
            "function_calling": bool(payload.get("function_calling", False)),
            "multimodal": bool(payload.get("multimodal", False)),
            "embedding_dimensions": payload.get("embedding_dimensions"),
            "embedding_index_version": payload.get("embedding_index_version"),
            "enabled": bool(payload.get("enabled", True)),
            "timeout_seconds": payload.get("timeout_seconds"),
            "max_concurrency": payload.get("max_concurrency"),
            "rpm": payload.get("rpm"),
            "tpm": payload.get("tpm"),
            "region": payload.get("region"),
            "config_updated_at": now,
        }
        created = row is None
        if row is None:
            row = ModelRegistry(model_key=key, health_state="REGISTERED", health_detail="已注册，待配置与健康检查", **fields)
            self.session.add(row)
        else:
            for name, value in fields.items():
                setattr(row, name, value)
            if row.health_state == "REGISTERED" and row.provider_key:
                row.health_state = "CONFIGURED"
                row.health_detail = "配置已更新，尚未通过健康检查或真实调用"
        await AuditService(self.session).write(
            principal,
            action="MODEL_CREATED" if created else "MODEL_UPDATED",
            target_type="model",
            target_id=key,
            detail={"model_type": row.model_type, "provider_key": row.provider_key},
        )
        await self.session.commit()
        await self.session.refresh(row)
        return _row_model(row)

    async def set_enabled(self, principal: PlatformPrincipal, model_key: str, enabled: bool) -> dict[str, Any]:
        row = await self._model(model_key)
        row.enabled = enabled
        row.config_updated_at = datetime.now(UTC)
        await AuditService(self.session).write(
            principal,
            action="MODEL_ENABLED" if enabled else "MODEL_DISABLED",
            target_type="model",
            target_id=model_key,
        )
        await self.session.commit()
        await self.session.refresh(row)
        return _row_model(row)

    async def add_pricing(self, principal: PlatformPrincipal, payload: dict[str, Any]) -> dict[str, Any]:
        model_key = str(payload.get("model_key") or "")
        version = str(payload.get("pricing_version") or "")
        if not model_key or not version:
            raise AppError("缺少模型或价格版本", code=40098, status_code=400)
        if payload.get("api_key"):
            raise AppError("不允许保存明文 API Key", code=40099, status_code=400)
        exists = await self.session.scalar(
            select(ModelPricingVersion).where(
                ModelPricingVersion.model_key == model_key,
                ModelPricingVersion.pricing_version == version,
            )
        )
        if exists is not None:
            raise AppError("价格版本已存在，历史快照不可改写", code=40992, status_code=409)
        row = ModelPricingVersion(
            model_key=model_key,
            pricing_version=version,
            currency=str(payload.get("currency") or "CNY"),
            unit=str(payload.get("unit") or "token"),
            input_price=payload.get("input_price"),
            output_price=payload.get("output_price"),
            cached_input_price=payload.get("cached_input_price"),
            unit_quantity=int(payload.get("unit_quantity") or 1_000_000),
            image_price=payload.get("image_price"),
            rerank_price=payload.get("rerank_price"),
            snapshot={
                "input_price": payload.get("input_price"),
                "output_price": payload.get("output_price"),
                "currency": payload.get("currency") or "CNY",
            },
            effective_from=datetime.now(UTC),
            created_by=principal.user_id,
        )
        self.session.add(row)
        model = await self.session.scalar(select(ModelRegistry).where(ModelRegistry.model_key == model_key))
        if model is not None:
            model.pricing_version = version
            if model.health_state == "REGISTERED":
                model.health_state = "CONFIGURED"
        await AuditService(self.session).write(
            principal, action="MODEL_PRICING_CREATED", target_type="model_pricing", target_id=f"{model_key}:{version}"
        )
        await self.session.commit()
        return {"model_key": model_key, "pricing_version": version}

    async def list_policies(self) -> list[dict[str, Any]]:
        rows = list((await self.session.scalars(select(ModelRoutingPolicy).order_by(ModelRoutingPolicy.alias))).all())
        return [
            {
                "id": item.id,
                "alias": item.alias,
                "version": item.version,
                "model_type": item.model_type,
                "primary_model_key": item.primary_model_key,
                "fallback_model_keys": item.fallback_model_keys,
                "allowed_model_keys": item.allowed_model_keys,
                "tenant_ids": item.tenant_ids,
                "source_services": item.source_services,
                "allow_fallback": item.allow_fallback,
                "priority": item.priority,
                "enabled": item.enabled,
                "max_cost": _money(item.max_cost),
            }
            for item in rows
        ]

    async def upsert_policy(self, principal: PlatformPrincipal, payload: dict[str, Any]) -> dict[str, Any]:
        alias = str(payload.get("alias") or "").strip()
        version = str(payload.get("version") or "1")
        if not alias:
            raise AppError("缺少路由别名", code=40098, status_code=400)
        row = await self.session.scalar(
            select(ModelRoutingPolicy).where(
                ModelRoutingPolicy.alias == alias, ModelRoutingPolicy.version == version
            )
        )
        fields = {
            "model_type": payload.get("model_type") or "CHAT",
            "primary_model_key": payload.get("primary_model_key"),
            "fallback_model_keys": payload.get("fallback_model_keys") or [],
            "allowed_model_keys": payload.get("allowed_model_keys") or [],
            "tenant_ids": payload.get("tenant_ids") or [],
            "source_services": payload.get("source_services") or [],
            "required_capabilities": payload.get("required_capabilities") or [],
            "max_cost": payload.get("max_cost"),
            "allow_fallback": bool(payload.get("allow_fallback", True)),
            "priority": int(payload.get("priority") or 100),
            "enabled": bool(payload.get("enabled", True)),
            "updated_at": datetime.now(UTC),
        }
        created = row is None
        if row is None:
            row = ModelRoutingPolicy(alias=alias, version=version, created_by=principal.user_id, **fields)
            self.session.add(row)
        else:
            for name, value in fields.items():
                setattr(row, name, value)
        await AuditService(self.session).write(
            principal,
            action="MODEL_ROUTE_CREATED" if created else "MODEL_ROUTE_UPDATED",
            target_type="model_route",
            target_id=f"{alias}:{version}",
        )
        await self.session.commit()
        return {"alias": alias, "version": version}

    async def list_budgets(self) -> list[dict[str, Any]]:
        rows = list((await self.session.scalars(select(ModelBudget).order_by(ModelBudget.id))).all())
        out = []
        now = datetime.now(UTC)
        for item in rows:
            period = await self.session.scalar(
                select(ModelBudgetPeriod)
                .where(
                    ModelBudgetPeriod.budget_id == item.id,
                    ModelBudgetPeriod.period_start <= now,
                    ModelBudgetPeriod.period_end > now,
                )
                .order_by(ModelBudgetPeriod.id.desc())
            )
            out.append(
                {
                    "id": item.id,
                    "name": item.name,
                    "scope_type": item.scope_type,
                    "scope_id": item.scope_id,
                    "currency": item.currency,
                    "amount": _money(item.amount),
                    "period_kind": item.period_kind,
                    "hard_limit": item.hard_limit,
                    "enabled": item.enabled,
                    "reserved_amount": _money(period.reserved_amount) if period else "0",
                    "settled_amount": _money(period.settled_amount) if period else "0",
                    "remaining": _money(remaining(period)) if period else _money(item.amount),
                    "status": period.status if period else "OK",
                }
            )
        return out

    async def upsert_budget(self, principal: PlatformPrincipal, payload: dict[str, Any]) -> dict[str, Any]:
        scope_type = str(payload.get("scope_type") or "TENANT")
        scope_id = str(payload.get("scope_id") or "")
        currency = str(payload.get("currency") or "CNY")
        period_kind = str(payload.get("period_kind") or "MONTH")
        if not scope_id:
            raise AppError("缺少预算范围", code=40098, status_code=400)
        row = await self.session.scalar(
            select(ModelBudget).where(
                ModelBudget.scope_type == scope_type,
                ModelBudget.scope_id == scope_id,
                ModelBudget.period_kind == period_kind,
                ModelBudget.currency == currency,
            )
        )
        amount = Decimal(str(payload.get("amount") or "0"))
        if row is None:
            row = ModelBudget(
                name=str(payload.get("name") or f"{scope_type}:{scope_id}"),
                scope_type=scope_type,
                scope_id=scope_id,
                currency=currency,
                amount=amount,
                period_kind=period_kind,
                hard_limit=bool(payload.get("hard_limit", True)),
                enabled=bool(payload.get("enabled", True)),
                created_by=principal.user_id,
            )
            self.session.add(row)
        else:
            row.name = str(payload.get("name") or row.name)
            row.amount = amount
            row.hard_limit = bool(payload.get("hard_limit", row.hard_limit))
            row.enabled = bool(payload.get("enabled", row.enabled))
        await AuditService(self.session).write(
            principal,
            action="MODEL_BUDGET_UPSERTED",
            target_type="model_budget",
            target_id=f"{scope_type}:{scope_id}",
            detail={"amount": str(amount), "currency": currency},
        )
        await self.session.commit()
        return {"id": row.id, "scope_type": scope_type, "scope_id": scope_id}

    async def record_attempt(self, payload: dict[str, Any]) -> None:
        attempt_id = str(payload.get("attempt_id") or "")
        if not attempt_id:
            return
        existing = await self.session.scalar(
            select(ModelCallAttempt.id).where(ModelCallAttempt.attempt_id == attempt_id)
        )
        if existing is not None:
            return
        usage = payload.get("usage") if isinstance(payload.get("usage"), dict) else {}
        error = payload.get("error") if isinstance(payload.get("error"), dict) else {}
        row = ModelCallAttempt(
            attempt_id=attempt_id,
            call_id=str(payload.get("call_id") or attempt_id),
            attempt_no=int(payload.get("attempt_no") or 1),
            tenant_id=payload.get("tenant_id"),
            user_id=payload.get("user_id"),
            source_service=str(payload.get("source_service") or "unknown"),
            business_purpose=payload.get("business_purpose"),
            request_id=payload.get("request_id"),
            trace_id=payload.get("trace_id"),
            run_id=str(payload.get("run_id") or "") if payload.get("run_id") is not None else None,
            provider=str(payload.get("provider") or ""),
            requested_model=payload.get("requested_model"),
            selected_model=payload.get("selected_model"),
            actual_model=payload.get("actual_model"),
            status=str(payload.get("status") or "FAILED"),
            duration_ms=payload.get("duration_ms"),
            input_tokens=usage.get("input_tokens"),
            output_tokens=usage.get("output_tokens"),
            cached_tokens=usage.get("cached_tokens"),
            embedding_tokens=usage.get("embedding_tokens"),
            rerank_documents=usage.get("rerank_documents"),
            image_count=usage.get("image_count"),
            usage_source=str(usage.get("usage_source") or "UNKNOWN"),
            routing_policy_version=payload.get("routing_policy_version"),
            routing_reason=payload.get("routing_reason"),
            fallback_reason=payload.get("fallback_reason"),
            reservation_id=payload.get("reservation_id"),
            governed=bool(payload.get("governed")),
            uncertain=bool(payload.get("uncertain")),
            error_code=error.get("code"),
            error_message=error.get("message"),
            extra={"retryable": error.get("retryable")} if error else {},
        )
        self.session.add(row)
        model_key = payload.get("selected_model") or payload.get("actual_model")
        if model_key:
            model = await self.session.scalar(select(ModelRegistry).where(ModelRegistry.model_key == str(model_key)))
            if model is not None:
                if payload.get("status") == "SUCCEEDED":
                    model.consecutive_failures = 0
                    if model.health_state in {"REGISTERED", "CONFIGURED", "HEALTHY", "UNHEALTHY"}:
                        model.health_state = "VERIFIED" if model.health_state != "UNHEALTHY" else "HEALTHY"
                        model.last_verified_at = datetime.now(UTC)
                        model.health_detail = "真实调用成功"
                else:
                    model.consecutive_failures = int(model.consecutive_failures or 0) + 1
                    if model.consecutive_failures >= 5:
                        model.health_state = "UNHEALTHY"
                        model.health_detail = str(error.get("message") or "连续失败")
        await self.session.commit()

    async def list_attempts(
        self,
        tenant_ids: list[int],
        *,
        source_service: str | None = None,
        page: int = 1,
        page_size: int = 20,
    ) -> tuple[list[dict[str, Any]], int]:
        stmt: Select[Any] = select(ModelCallAttempt)
        count_stmt = select(func.count()).select_from(ModelCallAttempt)
        if tenant_ids:
            stmt = stmt.where(
                or_(ModelCallAttempt.tenant_id.in_(tenant_ids), ModelCallAttempt.tenant_id.is_(None))
            )
            count_stmt = count_stmt.where(
                or_(ModelCallAttempt.tenant_id.in_(tenant_ids), ModelCallAttempt.tenant_id.is_(None))
            )
        if source_service:
            stmt = stmt.where(ModelCallAttempt.source_service == source_service)
            count_stmt = count_stmt.where(ModelCallAttempt.source_service == source_service)
        total = int(await self.session.scalar(count_stmt) or 0)
        rows = list(
            (
                await self.session.scalars(
                    stmt.order_by(ModelCallAttempt.id.desc()).offset((page - 1) * page_size).limit(page_size)
                )
            ).all()
        )
        items = [
            {
                "id": item.id,
                "call_id": item.call_id,
                "attempt_id": item.attempt_id,
                "attempt_no": item.attempt_no,
                "tenant_id": item.tenant_id,
                "source_service": item.source_service,
                "business_purpose": item.business_purpose,
                "provider": item.provider,
                "requested_model": item.requested_model,
                "selected_model": item.selected_model,
                "actual_model": item.actual_model,
                "status": item.status,
                "duration_ms": item.duration_ms,
                "input_tokens": item.input_tokens,
                "output_tokens": item.output_tokens,
                "usage_source": item.usage_source,
                "estimated_cost": _money(item.estimated_cost),
                "currency": item.currency,
                "cost_source": item.cost_source,
                "routing_reason": item.routing_reason,
                "fallback_reason": item.fallback_reason,
                "trace_id": item.trace_id,
                "run_id": item.run_id,
                "governed": item.governed,
                "uncertain": item.uncertain,
                "error_message": item.error_message,
                "created_at": item.created_at.isoformat() if item.created_at else None,
            }
            for item in rows
        ]
        return items, total

    async def cost_analysis(self, tenant_ids: list[int]) -> dict[str, Any]:
        now = datetime.now(UTC)
        day_start = now.replace(hour=0, minute=0, second=0, microsecond=0)
        month_start = day_start.replace(day=1)
        stmt = select(ModelCallAttempt)
        if tenant_ids:
            stmt = stmt.where(
                or_(ModelCallAttempt.tenant_id.in_(tenant_ids), ModelCallAttempt.tenant_id.is_(None))
            )
        rows = list((await self.session.scalars(stmt)).all())
        currencies = {item.currency for item in rows if item.estimated_cost is not None and item.currency}
        def _sum(items: list[ModelCallAttempt]) -> dict[str, Any]:
            if not items:
                return {
                    "amount": None,
                    "currency": None,
                    "availability": "EMPTY",
                    "reason": "暂无账本数据",
                    "unknown_count": 0,
                    "calls": 0,
                }
            known = [item for item in items if item.estimated_cost is not None and item.currency]
            unknown = len([item for item in items if item.estimated_cost is None or item.usage_source == "UNKNOWN"])
            curr = {item.currency for item in known}
            if len(curr) > 1:
                return {
                    "amount": None,
                    "currency": None,
                    "availability": "UNAVAILABLE",
                    "reason": "跨币种金额不可直接汇总",
                    "unknown_count": unknown,
                    "calls": len(items),
                }
            total = sum((Decimal(item.estimated_cost) for item in known), Decimal("0")) if known else None
            return {
                "amount": str(total) if total is not None else None,
                "currency": next(iter(curr)) if curr else None,
                "availability": "AVAILABLE" if total is not None else "UNKNOWN",
                "reason": "按价格表估算，不等于供应商账单" if total is not None else "存在未知用量或未配置价格",
                "unknown_count": unknown,
                "calls": len(items),
            }

        today = [item for item in rows if item.created_at and item.created_at >= day_start]
        month = [item for item in rows if item.created_at and item.created_at >= month_start]
        by_model: dict[str, list[ModelCallAttempt]] = {}
        by_tenant: dict[str, list[ModelCallAttempt]] = {}
        by_service: dict[str, list[ModelCallAttempt]] = {}
        by_scene: dict[str, list[ModelCallAttempt]] = {}
        for item in month:
            by_model.setdefault(item.actual_model or "unknown", []).append(item)
            by_tenant.setdefault(str(item.tenant_id or "none"), []).append(item)
            by_service.setdefault(item.source_service, []).append(item)
            by_scene.setdefault(item.business_purpose or "unknown", []).append(item)
        tokens = {
            "input": sum(int(item.input_tokens or 0) for item in month if item.input_tokens is not None) or None,
            "output": sum(int(item.output_tokens or 0) for item in month if item.output_tokens is not None) or None,
            "unknown_usage": sum(1 for item in month if item.usage_source == "UNKNOWN"),
        }
        if not any(item.input_tokens is not None for item in month):
            tokens["input"] = None
        trend = []
        for offset in range(6, -1, -1):
            start = day_start - timedelta(days=offset)
            end = start + timedelta(days=1)
            bucket = [item for item in rows if item.created_at and start <= item.created_at < end]
            trend.append({"date": start.date().isoformat(), **_sum(bucket)})
        return {
            "today": _sum(today),
            "month": _sum(month),
            "by_model": [{"key": key, **_sum(value)} for key, value in sorted(by_model.items(), key=lambda kv: -len(kv[1]))],
            "by_tenant": [{"key": key, **_sum(value)} for key, value in by_tenant.items()],
            "by_service": [{"key": key, **_sum(value)} for key, value in by_service.items()],
            "by_scene": [{"key": key, **_sum(value)} for key, value in by_scene.items()],
            "tokens": tokens,
            "trend": trend,
            "mixed_currency": len(currencies) > 1,
            "ledger": "platform_model_call_attempts",
            "note": "不与源服务 ModelCall 同步指标相加。无数据不生成假统计。",
        }

    async def budget_events(self, tenant_ids: list[int]) -> list[dict[str, Any]]:
        stmt = select(ModelBudgetEvent).order_by(ModelBudgetEvent.id.desc()).limit(100)
        if tenant_ids:
            stmt = stmt.where(
                or_(ModelBudgetEvent.tenant_id.in_(tenant_ids), ModelBudgetEvent.tenant_id.is_(None))
            )
        rows = list((await self.session.scalars(stmt)).all())
        return [
            {
                "id": item.id,
                "tenant_id": item.tenant_id,
                "budget_id": item.budget_id,
                "event_type": item.event_type,
                "call_id": item.call_id,
                "detail": item.detail,
                "created_at": item.created_at.isoformat() if item.created_at else None,
            }
            for item in rows
        ]

    async def test_readiness(self, model_key: str) -> dict[str, Any]:
        """配置就绪检查。不会把模型标记为 VERIFIED，也不会向供应商发请求。"""
        row = await self._model(model_key)
        provider = await self.session.scalar(
            select(ModelProvider).where(ModelProvider.provider_key == row.provider_key)
        )
        pricing = None
        if row.pricing_version:
            pricing = await self.session.scalar(
                select(ModelPricingVersion).where(
                    ModelPricingVersion.model_key == row.model_key,
                    ModelPricingVersion.pricing_version == row.pricing_version,
                )
            )
        last_ok = await self.session.scalar(
            select(ModelCallAttempt.id)
            .where(
                ModelCallAttempt.selected_model == row.model_key,
                ModelCallAttempt.status == "SUCCEEDED",
            )
            .order_by(ModelCallAttempt.id.desc())
            .limit(1)
        )
        credential_ref = (provider.credential_ref if provider else "") or ""
        configured = bool(row.provider_key and row.provider_model_id and provider)
        has_pricing = bool(
            pricing
            and (
                pricing.input_price is not None
                or pricing.output_price is not None
                or pricing.image_price is not None
                or pricing.rerank_price is not None
            )
        )
        checks = {
            "registered": True,
            "configured": configured,
            "has_pricing": has_pricing,
            "credential_is_ref": bool(credential_ref) and "sk-" not in credential_ref.lower(),
            "enabled": row.enabled,
            "healthy": row.health_state in {"HEALTHY", "VERIFIED"},
            "verified_by_real_call": row.health_state == "VERIFIED" or last_ok is not None,
        }
        if configured and row.health_state == "REGISTERED":
            row.health_state = "CONFIGURED"
            row.health_detail = "配置检查通过，尚未健康检查或真实调用"
            row.last_health_at = datetime.now(UTC)
            await self.session.commit()
            await self.session.refresh(row)
        return {
            "model_key": row.model_key,
            "health_state": row.health_state,
            "health_detail": row.health_detail,
            "checks": checks,
            "available": bool(row.enabled and configured),
            "hard_budget_ready": bool(row.enabled and configured and has_pricing),
            "note": "配置检查通过不等于真实调用通过。VERIFIED 只来自网关 Attempt 成功，本接口不会标记。",
        }

    async def mark_health(self, model_key: str, *, state: str, detail: str) -> dict[str, Any]:
        row = await self._model(model_key)
        if state == "VERIFIED":
            raise AppError("不能仅凭页面操作标记为真实调用通过", code=40093, status_code=400)
        if state not in {"HEALTHY", "UNHEALTHY", "CONFIGURED", "REGISTERED"}:
            raise AppError("不支持的健康状态", code=40094, status_code=400)
        row.health_state = state
        row.health_detail = detail
        row.last_health_at = datetime.now(UTC)
        await self.session.commit()
        await self.session.refresh(row)
        return _row_model(row)

    async def _model(self, model_key: str) -> ModelRegistry:
        row = await self.session.scalar(select(ModelRegistry).where(ModelRegistry.model_key == model_key))
        if row is None:
            raise AppError("模型未注册", code=40492, status_code=404)
        return row


async def recover_model_reservations(session: AsyncSession) -> int:
    return await ModelBudgetService(session).recover_stale()
