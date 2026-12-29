from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field


class CreativeGenerateIn(BaseModel):
    prompt: str
    negative_prompt: str = ""
    size: str = "1280*1280"
    ratio: str | None = None
    n: int = 1
    prompt_extend: bool = True
    watermark: bool = False
    seed: int | None = None
    client_request_id: str = Field(min_length=8, max_length=64)
    entry_point: str = "IMAGE_PAGE"


class CreativeEditIn(BaseModel):
    prompt: str
    source_material_ids: list[int] = Field(min_length=1, max_length=4)
    negative_prompt: str = ""
    size: str = "1K"
    n: int = 1
    prompt_extend: bool = True
    watermark: bool = False
    seed: int | None = None
    client_request_id: str = Field(min_length=8, max_length=64)
    entry_point: str = "IMAGE_EDIT_PAGE"


class CreativeResultOut(BaseModel):
    output_index: int
    material_id: int
    name: str | None = None
    mime_type: str | None = None
    width: int | None = None
    height: int | None = None
    file_available: bool | None = None


class CreativeInputOut(BaseModel):
    input_index: int
    material_id: int
    input_role: str
    name: str | None = None
    checksum: str | None = None
    file_available: bool | None = None


class CreativeTaskOut(BaseModel):
    id: int
    task_type: str
    entry_point: str
    provider: str
    model: str
    prompt: str
    negative_prompt: str
    parameters: dict[str, Any]
    status: str
    client_request_id: str
    trace_id: str | None
    provider_request_id: str | None = None
    error_code: str | None
    error_message: str | None
    usage: dict[str, Any]
    duration_ms: int | None
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None
    results: list[CreativeResultOut] = Field(default_factory=list)
    inputs: list[CreativeInputOut] = Field(default_factory=list)
    expected_count: int = 1


class CreativeListOut(BaseModel):
    items: list[CreativeTaskOut]
    total: int
    page: int
    page_size: int


class CreativeCapabilitiesOut(BaseModel):
    provider: str
    model: str
    api_key_configured: bool
    sizes: list[dict[str, str]]
    n_min: int
    n_max: int
    prompt_max: int
    negative_prompt_max: int
    prompt_extend_default: bool
    watermark_default: bool
    async_mode: bool = True
    progress: bool = False
    note: str
    edit_model: str | None = None
    edit_sizes: list[dict[str, str]] = Field(default_factory=list)
    edit_n_min: int = 1
    edit_n_max: int = 4
    edit_input_min: int = 1
    edit_input_max: int = 4
    edit_max_input_bytes: int = 10 * 1024 * 1024
    edit_prompt_max: int = 2000
    edit_note: str = ""


class CreativeLineageNodeOut(BaseModel):
    material_id: int
    task_id: int | None = None
    prompt: str | None = None
    status: str | None = None
    created_at: datetime | None = None
    input_role: str | None = None


class CreativeLineageOut(BaseModel):
    material_id: int
    ancestors: list[CreativeLineageNodeOut] = Field(default_factory=list)
    derivatives: list[CreativeLineageNodeOut] = Field(default_factory=list)
