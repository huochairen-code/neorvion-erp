from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.advertising import AdvertisingProject, AdvertisingRevision


class AdvertisingRepository:
    def __init__(self, session: AsyncSession, tenant_id: int) -> None:
        self.session = session
        self.tenant_id = tenant_id

    async def get_project(self, project_id: int) -> AdvertisingProject | None:
        return await self.session.scalar(
            select(AdvertisingProject).where(
                AdvertisingProject.tenant_id == self.tenant_id,
                AdvertisingProject.id == project_id,
                AdvertisingProject.archived_at.is_(None),
            )
        )

    async def list_projects(self, *, page: int, page_size: int) -> tuple[list[AdvertisingProject], int]:
        filters = select(AdvertisingProject).where(
            AdvertisingProject.tenant_id == self.tenant_id,
            AdvertisingProject.archived_at.is_(None),
        )
        total = int(await self.session.scalar(select(func.count()).select_from(filters.subquery())) or 0)
        rows = (
            await self.session.scalars(
                filters.order_by(AdvertisingProject.created_at.desc(), AdvertisingProject.id.desc())
                .offset((page - 1) * page_size)
                .limit(page_size)
            )
        ).all()
        return list(rows), total

    async def revisions_for(self, project_id: int) -> list[AdvertisingRevision]:
        return list(
            (
                await self.session.scalars(
                    select(AdvertisingRevision)
                    .where(
                        AdvertisingRevision.tenant_id == self.tenant_id,
                        AdvertisingRevision.project_id == project_id,
                    )
                    .order_by(AdvertisingRevision.revision_index.desc())
                )
            ).all()
        )

    async def get_revision(self, revision_id: int) -> AdvertisingRevision | None:
        return await self.session.scalar(
            select(AdvertisingRevision).where(
                AdvertisingRevision.tenant_id == self.tenant_id,
                AdvertisingRevision.id == revision_id,
            )
        )

    async def next_index(self, project_id: int) -> int:
        current = await self.session.scalar(
            select(func.max(AdvertisingRevision.revision_index)).where(
                AdvertisingRevision.tenant_id == self.tenant_id,
                AdvertisingRevision.project_id == project_id,
            )
        )
        return int(current or 0) + 1
