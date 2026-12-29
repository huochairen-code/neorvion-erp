from __future__ import annotations

from datetime import UTC, datetime, timedelta

from sqlalchemy import Select, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.creative import (
    ACTIVE_STATUSES,
    CreativeInputRole,
    CreativeTask,
    CreativeTaskEvent,
    CreativeTaskInput,
    CreativeTaskResult,
    CreativeTaskStatus,
)
from app.models.material import Material


class CreativeRepository:
    def __init__(self, session: AsyncSession, tenant_id: int) -> None:
        self.session = session
        self.tenant_id = tenant_id

    async def get(self, task_id: int) -> CreativeTask | None:
        return await self.session.scalar(
            select(CreativeTask).where(
                CreativeTask.tenant_id == self.tenant_id,
                CreativeTask.id == task_id,
            )
        )

    async def get_by_client_request(self, client_request_id: str) -> CreativeTask | None:
        return await self.session.scalar(
            select(CreativeTask).where(
                CreativeTask.tenant_id == self.tenant_id,
                CreativeTask.client_request_id == client_request_id,
            )
        )

    async def lock(self, task_id: int) -> CreativeTask | None:
        return await self.session.scalar(
            select(CreativeTask)
            .where(CreativeTask.tenant_id == self.tenant_id, CreativeTask.id == task_id)
            .with_for_update()
        )

    def _filtered(
        self,
        *,
        status: str | None = None,
        model: str | None = None,
        task_type: str | None = None,
        keyword: str | None = None,
        created_from: datetime | None = None,
        created_to: datetime | None = None,
        include_archived: bool = False,
    ) -> Select[tuple[CreativeTask]]:
        statement = select(CreativeTask).where(CreativeTask.tenant_id == self.tenant_id)
        if not include_archived:
            statement = statement.where(CreativeTask.archived_at.is_(None))
        if status:
            statement = statement.where(CreativeTask.status == status)
        if task_type:
            statement = statement.where(CreativeTask.task_type == task_type)
        if model:
            statement = statement.where(CreativeTask.model == model)
        if created_from:
            statement = statement.where(CreativeTask.created_at >= created_from)
        if created_to:
            statement = statement.where(CreativeTask.created_at <= created_to)
        if keyword:
            like = f"%{keyword.strip()}%"
            statement = statement.where(
                or_(CreativeTask.prompt.ilike(like), CreativeTask.error_message.ilike(like))
            )
        return statement

    async def list_tasks(
        self,
        *,
        page: int,
        page_size: int,
        status: str | None = None,
        model: str | None = None,
        task_type: str | None = None,
        keyword: str | None = None,
        created_from: datetime | None = None,
        created_to: datetime | None = None,
    ) -> tuple[list[CreativeTask], int]:
        filters = self._filtered(
            status=status,
            model=model,
            task_type=task_type,
            keyword=keyword,
            created_from=created_from,
            created_to=created_to,
        )
        total = int(await self.session.scalar(select(func.count()).select_from(filters.subquery())) or 0)
        rows = (
            await self.session.scalars(
                filters.order_by(CreativeTask.created_at.desc(), CreativeTask.id.desc())
                .offset((page - 1) * page_size)
                .limit(page_size)
            )
        ).all()
        return list(rows), total

    async def recent(self, limit: int = 20, task_type: str | None = None) -> list[CreativeTask]:
        statement = select(CreativeTask).where(
            CreativeTask.tenant_id == self.tenant_id,
            CreativeTask.archived_at.is_(None),
        )
        if task_type:
            statement = statement.where(CreativeTask.task_type == task_type)
        return list(
            (
                await self.session.scalars(
                    statement.order_by(CreativeTask.created_at.desc()).limit(limit)
                )
            ).all()
        )

    async def count_active(self) -> int:
        return int(
            await self.session.scalar(
                select(func.count(CreativeTask.id)).where(
                    CreativeTask.tenant_id == self.tenant_id,
                    CreativeTask.status.in_(
                        [
                            CreativeTaskStatus.PENDING,
                            CreativeTaskStatus.SUBMITTING,
                            CreativeTaskStatus.RUNNING,
                            CreativeTaskStatus.IMPORTING,
                            CreativeTaskStatus.SUBMISSION_UNKNOWN,
                        ]
                    ),
                )
            )
            or 0
        )

    async def count_user_since(self, user_id: int, since: datetime) -> int:
        return int(
            await self.session.scalar(
                select(func.count(CreativeTask.id)).where(
                    CreativeTask.tenant_id == self.tenant_id,
                    CreativeTask.created_by == user_id,
                    CreativeTask.created_at >= since,
                )
            )
            or 0
        )

    async def results_for(self, task_ids: list[int]) -> dict[int, list[tuple[CreativeTaskResult, Material | None]]]:
        if not task_ids:
            return {}
        results = list(
            (
                await self.session.scalars(
                    select(CreativeTaskResult)
                    .where(
                        CreativeTaskResult.tenant_id == self.tenant_id,
                        CreativeTaskResult.task_id.in_(task_ids),
                    )
                    .order_by(CreativeTaskResult.output_index.asc())
                )
            ).all()
        )
        material_ids = [item.material_id for item in results]
        materials = {
            item.id: item
            for item in (
                await self.session.scalars(
                    select(Material).where(
                        Material.tenant_id == self.tenant_id,
                        Material.id.in_(material_ids),
                    )
                )
            ).all()
        } if material_ids else {}
        grouped: dict[int, list[tuple[CreativeTaskResult, Material | None]]] = {task_id: [] for task_id in task_ids}
        for result in results:
            grouped.setdefault(result.task_id, []).append((result, materials.get(result.material_id)))
        return grouped

    async def result_indexes(self, task_id: int) -> set[int]:
        rows = (
            await self.session.scalars(
                select(CreativeTaskResult.output_index).where(
                    CreativeTaskResult.tenant_id == self.tenant_id,
                    CreativeTaskResult.task_id == task_id,
                )
            )
        ).all()
        return set(rows)

    async def inputs_for(self, task_ids: list[int]) -> dict[int, list[tuple[CreativeTaskInput, Material | None]]]:
        if not task_ids:
            return {}
        rows = list(
            (
                await self.session.scalars(
                    select(CreativeTaskInput)
                    .where(
                        CreativeTaskInput.tenant_id == self.tenant_id,
                        CreativeTaskInput.task_id.in_(task_ids),
                    )
                    .order_by(CreativeTaskInput.input_index.asc())
                )
            ).all()
        )
        material_ids = [item.material_id for item in rows]
        materials = {
            item.id: item
            for item in (
                await self.session.scalars(
                    select(Material).where(
                        Material.tenant_id == self.tenant_id,
                        Material.id.in_(material_ids),
                    )
                )
            ).all()
        } if material_ids else {}
        grouped: dict[int, list[tuple[CreativeTaskInput, Material | None]]] = {task_id: [] for task_id in task_ids}
        for row in rows:
            grouped.setdefault(row.task_id, []).append((row, materials.get(row.material_id)))
        return grouped

    async def input_rows(self, task_id: int) -> list[CreativeTaskInput]:
        return list(
            (
                await self.session.scalars(
                    select(CreativeTaskInput)
                    .where(
                        CreativeTaskInput.tenant_id == self.tenant_id,
                        CreativeTaskInput.task_id == task_id,
                    )
                    .order_by(CreativeTaskInput.input_index.asc())
                )
            ).all()
        )

    async def material_in_active_tasks(self, material_id: int) -> bool:
        count = await self.session.scalar(
            select(func.count(CreativeTaskInput.id)).where(
                CreativeTaskInput.tenant_id == self.tenant_id,
                CreativeTaskInput.material_id == material_id,
                CreativeTaskInput.task_id.in_(
                    select(CreativeTask.id).where(
                        CreativeTask.tenant_id == self.tenant_id,
                        CreativeTask.status.in_(list(ACTIVE_STATUSES)),
                    )
                ),
            )
        )
        return int(count or 0) > 0

    async def material_referenced(self, material_id: int) -> bool:
        as_input = await self.session.scalar(
            select(func.count(CreativeTaskInput.id)).where(
                CreativeTaskInput.tenant_id == self.tenant_id,
                CreativeTaskInput.material_id == material_id,
            )
        )
        as_result = await self.session.scalar(
            select(func.count(CreativeTaskResult.id)).where(
                CreativeTaskResult.tenant_id == self.tenant_id,
                CreativeTaskResult.material_id == material_id,
            )
        )
        return int(as_input or 0) > 0 or int(as_result or 0) > 0

    async def primary_parent_task(self, material_id: int) -> CreativeTask | None:
        return await self.session.scalar(
            select(CreativeTask)
            .join(
                CreativeTaskResult,
                (CreativeTaskResult.tenant_id == CreativeTask.tenant_id)
                & (CreativeTaskResult.task_id == CreativeTask.id),
            )
            .where(
                CreativeTask.tenant_id == self.tenant_id,
                CreativeTaskResult.material_id == material_id,
            )
            .order_by(CreativeTask.created_at.asc())
        )

    async def primary_input_material_id(self, task_id: int) -> int | None:
        return await self.session.scalar(
            select(CreativeTaskInput.material_id).where(
                CreativeTaskInput.tenant_id == self.tenant_id,
                CreativeTaskInput.task_id == task_id,
                CreativeTaskInput.input_role == CreativeInputRole.PRIMARY,
            )
        )

    async def derivative_tasks(self, material_id: int) -> list[CreativeTask]:
        return list(
            (
                await self.session.scalars(
                    select(CreativeTask)
                    .join(
                        CreativeTaskInput,
                        (CreativeTaskInput.tenant_id == CreativeTask.tenant_id)
                        & (CreativeTaskInput.task_id == CreativeTask.id),
                    )
                    .where(
                        CreativeTask.tenant_id == self.tenant_id,
                        CreativeTaskInput.material_id == material_id,
                        CreativeTaskInput.input_role == CreativeInputRole.PRIMARY,
                    )
                    .order_by(CreativeTask.created_at.desc())
                )
            ).all()
        )

    def add_input(
        self,
        *,
        task_id: int,
        material_id: int,
        input_index: int,
        input_role: str,
        checksum: str,
    ) -> None:
        self.session.add(
            CreativeTaskInput(
                tenant_id=self.tenant_id,
                task_id=task_id,
                material_id=material_id,
                input_index=input_index,
                input_role=input_role,
                material_checksum=checksum,
            )
        )

    def add_event(self, task_id: int, event_type: str, detail: dict | None = None) -> None:
        self.session.add(
            CreativeTaskEvent(
                tenant_id=self.tenant_id,
                task_id=task_id,
                event_type=event_type,
                detail=detail or {},
            )
        )


def lease_deadline(seconds: int) -> datetime:
    return datetime.now(UTC) + timedelta(seconds=max(5, seconds))
