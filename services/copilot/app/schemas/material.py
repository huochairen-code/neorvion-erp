from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

MaterialSourceOut = Literal["UPLOAD", "AI_GENERATED", "AI_EDITED", "AGENT_GENERATED"]
MaterialStatusOut = Literal["ACTIVE", "DELETED"]
MaterialSortOut = Literal["created_at_desc", "created_at_asc", "name_asc", "name_desc", "size_desc"]
BatchAction = Literal["delete", "restore", "purge", "move", "download"]


class MaterialTagOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str


class MaterialFolderOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    material_count: int = 0
    created_at: datetime


class MaterialFolderIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=80)


class MaterialTagIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=40)


class MaterialOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    original_filename: str
    mime_type: str
    file_size: int
    width: int
    height: int
    checksum: str
    source_type: str
    folder_id: int | None
    folder_name: str | None = None
    status: str
    created_by: int
    created_at: datetime
    updated_at: datetime
    deleted_at: datetime | None = None
    tags: list[MaterialTagOut] = Field(default_factory=list)
    is_favorite: bool = False
    file_available: bool | None = None


class MaterialListOut(BaseModel):
    items: list[MaterialOut]
    total: int
    page: int
    page_size: int


class MaterialNavOut(BaseModel):
    total_active: int
    total_deleted: int
    favorite_count: int
    folders: list[MaterialFolderOut]
    tags: list[MaterialTagOut]


class MaterialPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, min_length=1, max_length=180)
    folder_id: int | None = None
    clear_folder: bool = False
    tags: list[str] | None = Field(default=None, max_length=20)


class MaterialBatchIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    action: BatchAction
    ids: list[int] = Field(min_length=1, max_length=50)
    folder_id: int | None = None


class MaterialBatchOut(BaseModel):
    affected: int
    failed_ids: list[int] = Field(default_factory=list)
