from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import delete, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.material import (
    Material,
    MaterialAudit,
    MaterialFavorite,
    MaterialFolder,
    MaterialStatus,
    MaterialTag,
    MaterialTagRelation,
)


class MaterialRepository:
    def __init__(self, session: AsyncSession, tenant_id: int, user_id: int) -> None:
        self.session = session
        self.tenant_id = tenant_id
        self.user_id = user_id

    async def get_material(
        self, material_id: int, *, include_deleted: bool = False
    ) -> Material | None:
        statement = select(Material).where(
            Material.tenant_id == self.tenant_id,
            Material.id == material_id,
        )
        if not include_deleted:
            statement = statement.where(
                Material.status == MaterialStatus.ACTIVE,
                Material.deleted_at.is_(None),
            )
        return await self.session.scalar(statement)

    async def list_materials(
        self,
        *,
        page: int,
        page_size: int,
        status: str,
        folder_id: int | None,
        uncategorized: bool,
        source_type: str | None,
        mime_type: str | None,
        tag_id: int | None,
        favorite_only: bool,
        keyword: str | None,
        sort: str,
    ) -> tuple[list[Material], int]:
        filters = [
            Material.tenant_id == self.tenant_id,
            Material.status == status,
        ]
        if status == MaterialStatus.ACTIVE:
            filters.append(Material.deleted_at.is_(None))
        if uncategorized:
            filters.append(Material.folder_id.is_(None))
        elif folder_id is not None:
            filters.append(Material.folder_id == folder_id)
        if source_type:
            filters.append(Material.source_type == source_type)
        if mime_type:
            filters.append(Material.mime_type == mime_type)
        if keyword:
            like = f"%{keyword.strip()}%"
            filters.append(or_(Material.name.ilike(like), Material.original_filename.ilike(like)))

        statement = select(Material)
        count_statement = select(func.count()).select_from(Material)
        if tag_id is not None:
            statement = statement.join(
                MaterialTagRelation,
                (MaterialTagRelation.tenant_id == Material.tenant_id)
                & (MaterialTagRelation.material_id == Material.id),
            ).where(MaterialTagRelation.tag_id == tag_id)
            count_statement = count_statement.join(
                MaterialTagRelation,
                (MaterialTagRelation.tenant_id == Material.tenant_id)
                & (MaterialTagRelation.material_id == Material.id),
            ).where(MaterialTagRelation.tag_id == tag_id)
        if favorite_only:
            statement = statement.join(
                MaterialFavorite,
                (MaterialFavorite.tenant_id == Material.tenant_id)
                & (MaterialFavorite.material_id == Material.id)
                & (MaterialFavorite.user_id == self.user_id),
            )
            count_statement = count_statement.join(
                MaterialFavorite,
                (MaterialFavorite.tenant_id == Material.tenant_id)
                & (MaterialFavorite.material_id == Material.id)
                & (MaterialFavorite.user_id == self.user_id),
            )
        statement = statement.where(*filters)
        count_statement = count_statement.where(*filters)
        total = int(await self.session.scalar(count_statement) or 0)
        order = {
            "created_at_asc": (Material.created_at.asc(), Material.id.asc()),
            "name_asc": (Material.name.asc(), Material.id.asc()),
            "name_desc": (Material.name.desc(), Material.id.desc()),
            "size_desc": (Material.file_size.desc(), Material.id.desc()),
        }.get(sort, (Material.created_at.desc(), Material.id.desc()))
        rows = list(
            (
                await self.session.scalars(
                    statement.order_by(*order).offset((page - 1) * page_size).limit(page_size)
                )
            ).all()
        )
        return rows, total

    async def counts(self) -> tuple[int, int, int]:
        active = int(
            await self.session.scalar(
                select(func.count())
                .select_from(Material)
                .where(
                    Material.tenant_id == self.tenant_id,
                    Material.status == MaterialStatus.ACTIVE,
                    Material.deleted_at.is_(None),
                )
            )
            or 0
        )
        deleted = int(
            await self.session.scalar(
                select(func.count())
                .select_from(Material)
                .where(
                    Material.tenant_id == self.tenant_id,
                    Material.status == MaterialStatus.DELETED,
                )
            )
            or 0
        )
        favorites = int(
            await self.session.scalar(
                select(func.count())
                .select_from(MaterialFavorite)
                .join(
                    Material,
                    (Material.tenant_id == MaterialFavorite.tenant_id)
                    & (Material.id == MaterialFavorite.material_id),
                )
                .where(
                    MaterialFavorite.tenant_id == self.tenant_id,
                    MaterialFavorite.user_id == self.user_id,
                    Material.status == MaterialStatus.ACTIVE,
                    Material.deleted_at.is_(None),
                )
            )
            or 0
        )
        return active, deleted, favorites

    async def list_folders(self) -> list[tuple[MaterialFolder, int]]:
        # 分类与素材分两次查询。外连接后再 WHERE Material.tenant_id
        # 会被隔离守卫变成内连接，空分类会从导航里消失。
        folders = (
            await self.session.scalars(
                select(MaterialFolder)
                .where(MaterialFolder.tenant_id == self.tenant_id)
                .order_by(MaterialFolder.created_at.asc(), MaterialFolder.id.asc())
            )
        ).all()
        if not folders:
            return []
        counts = dict(
            (
                await self.session.execute(
                    select(Material.folder_id, func.count(Material.id))
                    .where(
                        Material.tenant_id == self.tenant_id,
                        Material.status == MaterialStatus.ACTIVE,
                        Material.deleted_at.is_(None),
                        Material.folder_id.in_([folder.id for folder in folders]),
                    )
                    .group_by(Material.folder_id)
                )
            ).all()
        )
        return [(folder, int(counts.get(folder.id, 0))) for folder in folders]

    async def get_folder(self, folder_id: int) -> MaterialFolder | None:
        return await self.session.scalar(
            select(MaterialFolder).where(
                MaterialFolder.tenant_id == self.tenant_id,
                MaterialFolder.id == folder_id,
            )
        )

    async def get_folder_by_name(self, name: str) -> MaterialFolder | None:
        return await self.session.scalar(
            select(MaterialFolder).where(
                MaterialFolder.tenant_id == self.tenant_id,
                MaterialFolder.name == name,
            )
        )

    async def list_tags(self) -> list[MaterialTag]:
        return list(
            (
                await self.session.scalars(
                    select(MaterialTag)
                    .where(MaterialTag.tenant_id == self.tenant_id)
                    .order_by(MaterialTag.name.asc())
                )
            ).all()
        )

    async def get_tag_by_name(self, name: str) -> MaterialTag | None:
        return await self.session.scalar(
            select(MaterialTag).where(
                MaterialTag.tenant_id == self.tenant_id,
                MaterialTag.name == name,
            )
        )

    async def tags_for(self, material_ids: list[int]) -> dict[int, list[MaterialTag]]:
        if not material_ids:
            return {}
        rows = (
            await self.session.execute(
                select(MaterialTagRelation.material_id, MaterialTag)
                .join(
                    MaterialTag,
                    (MaterialTag.tenant_id == MaterialTagRelation.tenant_id)
                    & (MaterialTag.id == MaterialTagRelation.tag_id),
                )
                .where(
                    MaterialTagRelation.tenant_id == self.tenant_id,
                    MaterialTagRelation.material_id.in_(material_ids),
                )
                .order_by(MaterialTag.name.asc())
            )
        ).all()
        mapping: dict[int, list[MaterialTag]] = {item: [] for item in material_ids}
        for material_id, tag in rows:
            mapping.setdefault(material_id, []).append(tag)
        return mapping

    async def favorite_ids(self, material_ids: list[int]) -> set[int]:
        if not material_ids:
            return set()
        rows = (
            await self.session.scalars(
                select(MaterialFavorite.material_id).where(
                    MaterialFavorite.tenant_id == self.tenant_id,
                    MaterialFavorite.user_id == self.user_id,
                    MaterialFavorite.material_id.in_(material_ids),
                )
            )
        ).all()
        return set(rows)

    async def get_favorite(self, material_id: int) -> MaterialFavorite | None:
        return await self.session.scalar(
            select(MaterialFavorite).where(
                MaterialFavorite.tenant_id == self.tenant_id,
                MaterialFavorite.user_id == self.user_id,
                MaterialFavorite.material_id == material_id,
            )
        )

    async def replace_tags(self, material_id: int, tag_ids: list[int]) -> None:
        await self.session.execute(
            delete(MaterialTagRelation).where(
                MaterialTagRelation.tenant_id == self.tenant_id,
                MaterialTagRelation.material_id == material_id,
            )
        )
        for tag_id in tag_ids:
            self.session.add(
                MaterialTagRelation(
                    tenant_id=self.tenant_id,
                    material_id=material_id,
                    tag_id=tag_id,
                )
            )

    async def add_audit(self, *, material_id: int | None, action: str, detail: dict | None = None) -> None:
        self.session.add(
            MaterialAudit(
                tenant_id=self.tenant_id,
                material_id=material_id,
                user_id=self.user_id,
                action=action,
                detail=detail or {},
            )
        )

    async def clear_folder_id(self, folder_id: int) -> None:
        rows = (
            await self.session.scalars(
                select(Material).where(
                    Material.tenant_id == self.tenant_id,
                    Material.folder_id == folder_id,
                )
            )
        ).all()
        now = datetime.now(UTC)
        for row in rows:
            row.folder_id = None
            row.updated_at = now
