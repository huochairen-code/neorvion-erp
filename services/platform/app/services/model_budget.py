"""多层级预算。PostgreSQL 是账本；预占事务不得跨越模型 HTTP。"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import AppError
from app.models.model_gateway import (
    ModelBudget,
    ModelBudgetEvent,
    ModelBudgetPeriod,
    ModelBudgetReservation,
)

SOFT = Decimal("0.8")


def period_window(kind: str, now: datetime) -> tuple[datetime, datetime]:
    current = now if now.tzinfo else now.replace(tzinfo=UTC)
    if kind == "DAY":
        start = current.replace(hour=0, minute=0, second=0, microsecond=0)
        return start, start + timedelta(days=1)
    if kind == "MONTH":
        start = current.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
        if start.month == 12:
            end = start.replace(year=start.year + 1, month=1)
        else:
            end = start.replace(month=start.month + 1)
        return start, end
    return current, current + timedelta(days=30)


def remaining(period: ModelBudgetPeriod) -> Decimal:
    return Decimal(period.limit_amount) - Decimal(period.reserved_amount) - Decimal(period.settled_amount)


def apply_status(period: ModelBudgetPeriod, *, soft_ratio: Decimal) -> str:
    used = Decimal(period.reserved_amount) + Decimal(period.settled_amount)
    if used >= Decimal(period.limit_amount):
        period.status = "HARD"
    elif used >= Decimal(period.limit_amount) * Decimal(soft_ratio):
        period.status = "SOFT"
    elif period.status != "PAUSED":
        period.status = "OK"
    return period.status


class ModelBudgetService:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def applicable(
        self,
        *,
        tenant_id: int | None,
        user_id: int | None,
        scene: str | None,
        run_id: str | None,
        currency: str,
    ) -> list[ModelBudget]:
        rows = list(
            (
                await self.session.scalars(
                    select(ModelBudget).where(
                        ModelBudget.enabled.is_(True),
                        ModelBudget.currency == currency,
                    )
                )
            ).all()
        )
        matched: list[ModelBudget] = []
        for row in rows:
            if row.scope_type == "PLATFORM" and row.scope_id in {"*", "platform", "0"}:
                matched.append(row)
            elif row.scope_type == "TENANT" and tenant_id is not None and row.scope_id == str(tenant_id):
                matched.append(row)
            elif row.scope_type == "USER" and user_id is not None and row.scope_id == str(user_id):
                matched.append(row)
            elif row.scope_type == "SCENE" and scene and row.scope_id == scene:
                matched.append(row)
            elif row.scope_type == "EVAL" and run_id and row.scope_id == str(run_id):
                matched.append(row)
        return matched

    async def ensure_period(self, budget: ModelBudget, now: datetime) -> ModelBudgetPeriod:
        start, end = period_window(budget.period_kind, now)
        row = await self.session.scalar(
            select(ModelBudgetPeriod).where(
                ModelBudgetPeriod.budget_id == budget.id,
                ModelBudgetPeriod.period_start == start,
                ModelBudgetPeriod.period_end == end,
            )
        )
        if row is not None:
            return row
        row = ModelBudgetPeriod(
            budget_id=budget.id,
            period_start=start,
            period_end=end,
            currency=budget.currency,
            limit_amount=budget.amount,
            reserved_amount=Decimal("0"),
            settled_amount=Decimal("0"),
            status="OK",
        )
        self.session.add(row)
        await self.session.flush()
        return row

    async def reserve(self, payload: dict[str, Any]) -> dict[str, Any]:
        call_id = str(payload.get("call_id") or "")
        source = str(payload.get("source_service") or "")
        if not call_id or not source:
            raise AppError("缺少 call_id", code=40097, status_code=400)
        existing = await self.session.scalar(
            select(ModelBudgetReservation).where(
                ModelBudgetReservation.source_service == source,
                ModelBudgetReservation.call_id == call_id,
            )
        )
        if existing is not None:
            return self._reservation_out(existing)
        amount = Decimal(str(payload.get("estimated_amount") or "0"))
        if amount <= 0:
            raise AppError("缺少价格快照，硬预算受控调用已拒绝", code=50391, status_code=503, data={"reason": "missing_price"})
        currency = str(payload.get("currency") or "CNY")
        tenant_id = payload.get("tenant_id")
        now = datetime.now(UTC)
        budgets = await self.applicable(
            tenant_id=int(tenant_id) if tenant_id else None,
            user_id=int(payload["user_id"]) if payload.get("user_id") else None,
            scene=payload.get("scene"),
            run_id=payload.get("run_id"),
            currency=currency,
        )
        hard_budgets = [item for item in budgets if item.hard_limit]
        if payload.get("hard") and not hard_budgets:
            # 没有配置硬预算时，登记调用但不预占，避免把未治理路径说成已保护。
            row = ModelBudgetReservation(
                reservation_id=str(payload.get("reservation_id") or f"rsv-{call_id}"),
                call_id=call_id,
                source_service=source,
                tenant_id=int(tenant_id) if tenant_id else None,
                user_id=int(payload["user_id"]) if payload.get("user_id") else None,
                scene=payload.get("scene"),
                run_id=str(payload.get("run_id") or "") or None,
                model_key=payload.get("model_key"),
                currency=currency,
                estimated_amount=amount,
                pricing_version=payload.get("pricing_version"),
                status="PENDING",
                period_ids=[],
                extra={"ungoverned_budget": True},
            )
            self.session.add(row)
            await self.session.commit()
            await self.session.refresh(row)
            return self._reservation_out(row)

        periods: list[ModelBudgetPeriod] = []
        for budget in hard_budgets:
            periods.append(await self.ensure_period(budget, now))
        await self.session.flush()
        period_ids = sorted(item.id for item in periods)
        if period_ids:
            locked = list(
                (
                    await self.session.scalars(
                        select(ModelBudgetPeriod)
                        .where(ModelBudgetPeriod.id.in_(period_ids))
                        .order_by(ModelBudgetPeriod.id)
                        .with_for_update()
                    )
                ).all()
            )
        else:
            locked = []
        budget_by_id = {item.id: item for item in hard_budgets}
        for period in locked:
            budget = next((item for item in hard_budgets if item.id == period.budget_id), None)
            if period.status == "PAUSED" or remaining(period) < amount:
                self.session.add(
                    ModelBudgetEvent(
                        tenant_id=int(tenant_id) if tenant_id else None,
                        budget_id=period.budget_id,
                        event_type="BUDGET_EXCEEDED",
                        call_id=call_id,
                        detail={
                            "remaining": str(remaining(period)),
                            "estimated": str(amount),
                            "scope": budget.scope_type if budget else None,
                        },
                    )
                )
                await self.session.commit()
                raise AppError(
                    "模型预算不足，已拒绝本次调用",
                    code=42990,
                    status_code=429,
                    data={
                        "budget_id": period.budget_id,
                        "remaining": str(remaining(period)),
                        "estimated": str(amount),
                    },
                )
            period.reserved_amount = Decimal(period.reserved_amount) + amount
            apply_status(period, soft_ratio=budget.soft_ratio if budget else SOFT)
            if period.status == "SOFT":
                self.session.add(
                    ModelBudgetEvent(
                        tenant_id=int(tenant_id) if tenant_id else None,
                        budget_id=period.budget_id,
                        event_type="BUDGET_SOFT",
                        call_id=call_id,
                        detail={"used": str(Decimal(period.reserved_amount) + Decimal(period.settled_amount))},
                    )
                )
        row = ModelBudgetReservation(
            reservation_id=str(payload.get("reservation_id") or f"rsv-{call_id}"),
            call_id=call_id,
            source_service=source,
            tenant_id=int(tenant_id) if tenant_id else None,
            user_id=int(payload["user_id"]) if payload.get("user_id") else None,
            scene=payload.get("scene"),
            run_id=str(payload.get("run_id") or "") or None,
            model_key=payload.get("model_key"),
            currency=currency,
            estimated_amount=amount,
            pricing_version=payload.get("pricing_version"),
            status="PENDING",
            period_ids=period_ids,
        )
        self.session.add(row)
        await self.session.commit()
        await self.session.refresh(row)
        return self._reservation_out(row)

    async def settle(self, payload: dict[str, Any]) -> dict[str, Any]:
        call_id = str(payload.get("call_id") or "")
        reservation_id = str(payload.get("reservation_id") or "")
        row = await self.session.scalar(
            select(ModelBudgetReservation).where(ModelBudgetReservation.reservation_id == reservation_id)
        )
        if row is None:
            row = await self.session.scalar(
                select(ModelBudgetReservation).where(ModelBudgetReservation.call_id == call_id)
            )
        if row is None:
            raise AppError("预占记录不存在", code=40491, status_code=404)
        if row.status in {"SETTLED", "RELEASED"}:
            return self._reservation_out(row)
        period_ids = [int(item) for item in (row.period_ids or [])]
        locked = []
        if period_ids:
            locked = list(
                (
                    await self.session.scalars(
                        select(ModelBudgetPeriod)
                        .where(ModelBudgetPeriod.id.in_(period_ids))
                        .order_by(ModelBudgetPeriod.id)
                        .with_for_update()
                    )
                ).all()
            )
        estimated = Decimal(row.estimated_amount)
        status = str(payload.get("status") or "SETTLED")
        uncertain = bool(payload.get("uncertain"))
        settled = payload.get("settled_amount")
        settled_amount = Decimal(str(settled)) if settled not in (None, "") else None
        if uncertain or status == "UNCERTAIN":
            row.status = "UNCERTAIN"
            row.uncertain = True
            row.settled_amount = settled_amount
            # 无法确认供应商是否扣费时，不得无条件释放预占。
        elif settled_amount is None:
            for period in locked:
                period.reserved_amount = max(Decimal("0"), Decimal(period.reserved_amount) - estimated)
            row.status = "RELEASED"
            row.released_amount = estimated
        else:
            used = min(settled_amount, estimated) if settled_amount <= estimated else settled_amount
            leftover = estimated - used if estimated >= used else Decimal("0")
            for period in locked:
                period.reserved_amount = max(Decimal("0"), Decimal(period.reserved_amount) - estimated)
                period.settled_amount = Decimal(period.settled_amount) + used
            row.status = "SETTLED"
            row.settled_amount = used
            row.released_amount = leftover
        row.settled_at = datetime.now(UTC)
        row.extra = {
            **(row.extra or {}),
            "cost_source": payload.get("cost_source"),
            "usage_source": payload.get("usage_source"),
            "pricing_version": payload.get("pricing_version"),
        }
        await self.session.commit()
        await self.session.refresh(row)
        return self._reservation_out(row)

    async def recover_stale(self, *, older_than_seconds: int = 900) -> int:
        cutoff = datetime.now(UTC) - timedelta(seconds=older_than_seconds)
        rows = list(
            (
                await self.session.scalars(
                    select(ModelBudgetReservation).where(
                        ModelBudgetReservation.status == "PENDING",
                        ModelBudgetReservation.created_at < cutoff,
                    )
                )
            ).all()
        )
        for row in rows:
            row.status = "UNCERTAIN"
            row.uncertain = True
            row.extra = {**(row.extra or {}), "recover": "worker_timeout"}
        await self.session.commit()
        return len(rows)

    def _reservation_out(self, row: ModelBudgetReservation) -> dict[str, Any]:
        return {
            "reservation_id": row.reservation_id,
            "call_id": row.call_id,
            "estimated_amount": str(row.estimated_amount),
            "settled_amount": str(row.settled_amount) if row.settled_amount is not None else None,
            "released_amount": str(row.released_amount) if row.released_amount is not None else None,
            "currency": row.currency,
            "status": row.status,
            "budget_ids": list(row.period_ids or []),
            "uncertain": row.uncertain,
        }


def apply_reserve_sql() -> str:
    """给文档和测试引用的原子条件更新。"""
    return """
    UPDATE platform_model_budget_periods
       SET reserved_amount = reserved_amount + :amount
     WHERE id = :id
       AND status <> 'PAUSED'
       AND reserved_amount + settled_amount + :amount <= limit_amount
    """


_ = text  # keep sqlalchemy.text import used by apply_reserve_sql docs
