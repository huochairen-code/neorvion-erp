from datetime import datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.data import MetricSnapshot, RuntimeEvent


class MetricsQueryService:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def latest_by_service(
        self, tenant_ids: list[int], source_service: str | None = None
    ) -> list[MetricSnapshot]:
        stmt = select(MetricSnapshot).where(MetricSnapshot.tenant_id.in_(tenant_ids))
        if source_service:
            stmt = stmt.where(MetricSnapshot.source_service == source_service)
        rows = list((await self.session.scalars(stmt.order_by(MetricSnapshot.captured_at.desc()))).all())
        latest: dict[tuple[str, int, str], MetricSnapshot] = {}
        for row in rows:
            key = (row.source_service, row.tenant_id, row.metric_key)
            if key not in latest:
                latest[key] = row
        return list(latest.values())

    async def overview(self, tenant_ids: list[int]) -> dict[str, Any]:
        rows = await self.latest_by_service(tenant_ids)
        grouped: dict[str, dict[str, Any]] = {"erp": {}, "knowledge": {}, "copilot": {}}
        for row in rows:
            bucket = grouped.setdefault(row.source_service, {})
            item = {
                "value": float(row.metric_value) if row.metric_value is not None else None,
                "currency": row.currency,
                "unit": row.unit,
                "availability": row.availability,
                "unavailable_reason": row.unavailable_reason,
                "tenant_id": row.tenant_id,
                "captured_at": row.captured_at.isoformat() if row.captured_at else None,
            }
            existing = bucket.get(row.metric_key)
            if existing is None:
                bucket[row.metric_key] = {**item, "by_tenant": [item]}
            else:
                existing["by_tenant"].append(item)
                if row.availability != "AVAILABLE" or item["currency"]:
                    existing["availability"] = "UNAVAILABLE"
                    existing["unavailable_reason"] = "跨租户金额/币种不可直接汇总"
                    existing["value"] = None
                elif existing.get("value") is not None and item["value"] is not None:
                    if row.unit in {"count", "qty", "token", "ms"} and not row.currency:
                        if row.unit == "ms" or row.unit == "ratio":
                            existing["availability"] = "UNAVAILABLE"
                            existing["unavailable_reason"] = "比率与耗时不跨租户平均展示，请看分租户"
                            existing["value"] = None
                        else:
                            existing["value"] = (existing["value"] or 0) + item["value"]
        return grouped

    async def list_events(
        self,
        tenant_ids: list[int],
        *,
        source_service: str | None = None,
        event_type: str | None = None,
        run_id: str | None = None,
        trace_id: str | None = None,
        page: int = 1,
        page_size: int = 20,
    ) -> tuple[list[RuntimeEvent], int]:
        from sqlalchemy import func

        stmt = select(RuntimeEvent).where(RuntimeEvent.tenant_id.in_(tenant_ids))
        count_stmt = select(func.count()).select_from(RuntimeEvent).where(
            RuntimeEvent.tenant_id.in_(tenant_ids)
        )
        if source_service:
            stmt = stmt.where(RuntimeEvent.source_service == source_service)
            count_stmt = count_stmt.where(RuntimeEvent.source_service == source_service)
        if event_type:
            stmt = stmt.where(RuntimeEvent.event_type == event_type)
            count_stmt = count_stmt.where(RuntimeEvent.event_type == event_type)
        if run_id:
            stmt = stmt.where(RuntimeEvent.run_id == run_id)
            count_stmt = count_stmt.where(RuntimeEvent.run_id == run_id)
        if trace_id:
            stmt = stmt.where(RuntimeEvent.trace_id == trace_id)
            count_stmt = count_stmt.where(RuntimeEvent.trace_id == trace_id)
        total = int(await self.session.scalar(count_stmt) or 0)
        rows = list(
            (
                await self.session.scalars(
                    stmt.order_by(RuntimeEvent.occurred_at.desc())
                    .offset((page - 1) * page_size)
                    .limit(page_size)
                )
            ).all()
        )
        return rows, total
